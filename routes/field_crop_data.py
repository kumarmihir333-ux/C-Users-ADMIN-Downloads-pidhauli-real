"""Queue field-specific Sentinel-2 L2A data extraction for crop analysis."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from datetime import date, timedelta, timezone

from flask import jsonify, request

from app import app, get_db_connection, limiter
from routes.satellite_services import compute_field_l2a_band_statistics, find_field_l2a_items

logger = logging.getLogger("pidhauli.field_crop_data")
MAX_SCENES = 120
MAX_RANGE_DAYS = 740
_worker_guard = threading.Lock()
_worker_thread = None


def _canonical_geometry(geometry):
    return json.dumps(geometry, sort_keys=True, separators=(",", ":"))


def _boundary_hash(geometry_json):
    return hashlib.sha256(geometry_json.encode("utf-8")).hexdigest()


def _get_saved_field(sample_id):
    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT boundary_json FROM custom_research_fields WHERE sample_id = ?",
            (sample_id,),
        ).fetchone()
        if not row:
            return None
        geometry = json.loads(row["boundary_json"])
        geometry_json = _canonical_geometry(geometry)
        return geometry, geometry_json, _boundary_hash(geometry_json)
    finally:
        connection.close()


def _job_payload(row):
    return {
        "job_id": row["job_id"],
        "sample_id": row["sample_id"],
        "status": row["status"],
        "start_date": row["start_date"],
        "end_date": row["end_date"],
        "scenes_found": row["scenes_found"],
        "scenes_processed": row["scenes_processed"],
        "scenes_saved": row["scenes_saved"],
        "scenes_skipped": row["scenes_skipped"],
        "message": row["message"],
        "updated_at": row["updated_at"],
    }


@app.route("/api/satellite/field-crop-data/<sample_id>", methods=["GET"])
@limiter.limit("30 per minute")
def api_field_crop_data(sample_id):
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 60:
        return jsonify({"error": "Choose one saved field."}), 400
    field = _get_saved_field(sample_id)
    if not field:
        return jsonify({"error": "Saved field not found. Save the field boundary first."}), 404
    _geometry, _geometry_json, boundary_hash = field
    connection = get_db_connection()
    try:
        count = connection.execute(
            "SELECT COUNT(*) AS count, MIN(acquired_at) AS first_date, MAX(acquired_at) AS last_date "
            "FROM satellite_field_crop_observations WHERE sample_id = ? AND boundary_hash = ?",
            (sample_id, boundary_hash),
        ).fetchone()
        rows = connection.execute(
            "SELECT item_id, acquired_at, cloud_cover_pct, valid_pixels, field_pixels, "
            "coverage_pct, quality, band_statistics_json "
            "FROM satellite_field_crop_observations WHERE sample_id = ? AND boundary_hash = ? "
            "ORDER BY acquired_at DESC LIMIT 120",
            (sample_id, boundary_hash),
        ).fetchall()
        latest_job = connection.execute(
            "SELECT * FROM satellite_field_crop_data_jobs WHERE sample_id = ? "
            "AND boundary_hash = ? ORDER BY requested_at DESC LIMIT 1",
            (sample_id, boundary_hash),
        ).fetchone()
    finally:
        connection.close()
    return jsonify({
        "sample_id": sample_id,
        "observation_count": count["count"],
        "first_date": count["first_date"],
        "last_date": count["last_date"],
        "observations": [
            {
                "item_id": row["item_id"],
                "acquired_at": row["acquired_at"],
                "cloud_cover_pct": row["cloud_cover_pct"],
                "valid_pixels": row["valid_pixels"],
                "field_pixels": row["field_pixels"],
                "coverage_pct": row["coverage_pct"],
                "quality": row["quality"],
                "band_statistics": json.loads(row["band_statistics_json"]),
            }
            for row in rows
        ],
        "latest_job": _job_payload(latest_job) if latest_job else None,
    })


@app.route("/api/satellite/field-crop-data/fetch", methods=["POST"])
@limiter.limit("3 per hour")
def api_fetch_field_crop_data():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Choose a saved field before fetching imagery."}), 400
    sample_id = payload.get("sample_id")
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 60:
        return jsonify({"error": "Choose a saved field before fetching imagery."}), 400
    field = _get_saved_field(sample_id)
    if not field:
        return jsonify({"error": "Saved field not found. Save the field boundary first."}), 404
    _geometry, geometry_json, boundary_hash = field

    try:
        end_date = date.fromisoformat(payload["end_date"]) if payload.get("end_date") else date.today()
        start_date = (
            date.fromisoformat(payload["start_date"])
            if payload.get("start_date") else end_date - timedelta(days=730)
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Use valid YYYY-MM-DD start and end dates."}), 400
    if end_date > date.today() or start_date > end_date:
        return jsonify({"error": "Choose a date range ending today or earlier."}), 400
    if (end_date - start_date).days > MAX_RANGE_DAYS:
        return jsonify({"error": "One fetch can cover at most two years of satellite history."}), 400

    connection = get_db_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        active = connection.execute(
            "SELECT * FROM satellite_field_crop_data_jobs WHERE sample_id = ? AND boundary_hash = ? "
            "AND status IN ('queued', 'processing') ORDER BY requested_at DESC LIMIT 1",
            (sample_id, boundary_hash),
        ).fetchone()
        if active:
            connection.commit()
            return jsonify(_job_payload(active)), 202
        completed = connection.execute(
            "SELECT * FROM satellite_field_crop_data_jobs WHERE sample_id = ? AND boundary_hash = ? "
            "AND start_date = ? AND end_date = ? AND status = 'ready' "
            "ORDER BY requested_at DESC LIMIT 1",
            (sample_id, boundary_hash, start_date.isoformat(), end_date.isoformat()),
        ).fetchone()
        if completed:
            connection.commit()
            return jsonify({**_job_payload(completed), "cached": True}), 200
        job_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO satellite_field_crop_data_jobs "
            "(job_id, sample_id, boundary_hash, boundary_json, start_date, end_date, status, message) "
            "VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
            (
                job_id, sample_id, boundary_hash, geometry_json,
                start_date.isoformat(), end_date.isoformat(),
                "Queued. Searching for clear Sentinel-2 Level-2A dates over this field.",
            ),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        app.logger.exception("Could not queue field L2A crop-data fetch")
        return jsonify({"error": "Could not queue satellite data for this field. Please retry."}), 503
    finally:
        connection.close()
    _ensure_worker_running()
    return jsonify({
        "job_id": job_id,
        "sample_id": sample_id,
        "status": "queued",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "scenes_found": 0,
        "scenes_processed": 0,
        "scenes_saved": 0,
        "scenes_skipped": 0,
        "message": "Queued. Searching for clear Sentinel-2 Level-2A dates over this field.",
    }), 202


@app.route("/api/satellite/field-crop-data/jobs/<job_id>", methods=["GET"])
@limiter.limit("60 per minute")
def api_field_crop_data_job_status(job_id):
    try:
        job_id = str(uuid.UUID(job_id))
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": "Crop data job was not found."}), 404
    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT * FROM satellite_field_crop_data_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
    finally:
        connection.close()
    if not row:
        return jsonify({"error": "Crop data job was not found."}), 404
    return jsonify(_job_payload(row))


def _claim_job():
    connection = get_db_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM satellite_field_crop_data_jobs WHERE status = 'queued' "
            "ORDER BY requested_at LIMIT 1"
        ).fetchone()
        if not row:
            connection.commit()
            return None
        connection.execute(
            "UPDATE satellite_field_crop_data_jobs SET status = 'processing', "
            "message = 'Searching Sentinel-2 Level-2A and extracting field pixels...', "
            "updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
            (row["job_id"],),
        )
        connection.commit()
        return dict(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _update_job(job_id, **values):
    allowed = {
        "status", "scenes_found", "scenes_processed", "scenes_saved",
        "scenes_skipped", "message",
    }
    updates = {key: value for key, value in values.items() if key in allowed}
    if not updates:
        return
    assignments = ", ".join(f"{key} = ?" for key in updates)
    connection = get_db_connection()
    try:
        connection.execute(
            f"UPDATE satellite_field_crop_data_jobs SET {assignments}, "
            "updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
            [*updates.values(), job_id],
        )
        connection.commit()
    finally:
        connection.close()


def _process_job(job):
    geometry = json.loads(job["boundary_json"])
    items = find_field_l2a_items(
        geometry, job["start_date"], job["end_date"], limit=MAX_SCENES
    )
    _update_job(
        job["job_id"], scenes_found=len(items),
        message=f"Found {len(items)} candidate dates. Masking clouds and saving field bands...",
    )
    saved = 0
    skipped = 0
    processed = 0
    for item in items:
        acquired_at = item.datetime.isoformat() if item.datetime else None
        if not acquired_at:
            processed += 1
            skipped += 1
            continue
        connection = get_db_connection()
        try:
            exists = connection.execute(
                "SELECT 1 FROM satellite_field_crop_observations "
                "WHERE sample_id = ? AND boundary_hash = ? AND item_id = ?",
                (job["sample_id"], job["boundary_hash"], item.id),
            ).fetchone()
        finally:
            connection.close()
        if exists:
            processed += 1
            skipped += 1
            _update_job(
                job["job_id"], scenes_processed=processed, scenes_saved=saved,
                scenes_skipped=skipped,
            )
            continue
        try:
            statistics = None
            for attempt in range(2):
                try:
                    statistics = compute_field_l2a_band_statistics(item, geometry)
                    break
                except Exception:
                    if attempt == 1:
                        raise
                    time.sleep(1)
            connection = get_db_connection()
            try:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO satellite_field_crop_observations "
                    "(sample_id, boundary_hash, collection, item_id, acquired_at, cloud_cover_pct, "
                    "valid_pixels, field_pixels, coverage_pct, quality, band_statistics_json) "
                    "VALUES (?, ?, 'sentinel-2-l2a', ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        job["sample_id"], job["boundary_hash"], item.id, acquired_at,
                        item.properties.get("eo:cloud_cover"), statistics["valid_pixels"],
                        statistics["field_pixels"], statistics["coverage_pct"],
                        statistics["quality"], json.dumps(statistics, separators=(",", ":")),
                    ),
                )
                connection.commit()
                saved += cursor.rowcount
            finally:
                connection.close()
        except Exception as error:
            skipped += 1
            # Do not log exception text: raster clients may include signed asset URLs.
            logger.warning(
                "Skipped L2A field scene sample_id=%s scene_id=%s error_type=%s",
                job["sample_id"], item.id, type(error).__name__,
            )
        processed += 1
        _update_job(
            job["job_id"], scenes_processed=processed, scenes_saved=saved,
            scenes_skipped=skipped,
            message=f"Processed {processed} of {len(items)} candidate dates; saved {saved} clear field observations.",
        )
    if not items:
        message = "No Sentinel-2 Level-2A scenes intersected this field in the selected date range."
    elif not saved:
        message = f"Finished checking {len(items)} scenes; none added new usable field observations."
    else:
        message = f"Saved {saved} field-specific Sentinel-2 Level-2A observations. These are ready for crop-model analysis."
    _update_job(
        job["job_id"], status="ready", scenes_processed=processed,
        scenes_saved=saved, scenes_skipped=skipped, message=message,
    )


def _worker_loop():
    while True:
        job = None
        try:
            job = _claim_job()
            if not job:
                time.sleep(2)
                continue
            _process_job(job)
        except Exception as error:
            if job:
                _update_job(
                    job["job_id"], status="failed",
                    message="Satellite data fetch could not finish. Please retry this field.",
                )
            # Keep logs free of cloud asset URLs and request credentials.
            logger.error(
                "Field L2A worker failed sample_id=%s error_type=%s",
                job["sample_id"] if job else "unknown", type(error).__name__,
            )
            time.sleep(1)


def _ensure_worker_running():
    global _worker_thread
    with _worker_guard:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(
                target=_worker_loop, name="field-l2a-crop-data-worker", daemon=True
            )
            _worker_thread.start()
