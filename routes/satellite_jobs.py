"""Durable, demand-driven satellite analysis queue for requested map areas."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from functools import lru_cache
import threading
import time
import uuid
from pathlib import Path

from flask import jsonify, request

from app import BASE_DIR, app, get_db_connection, limiter
from routes.satellite_sample_collector import (
    _cell_is_inside_geometry,
    _point_in_geometry,
    load_district_boundaries,
)
from routes.satellite_services import parse_satellite_geometry

logger = logging.getLogger("pidhauli.satellite_jobs")
GRID_WIDTH_DEGREES = 0.005
MAX_JOBS_PER_HOUR = "10 per hour"
CACHE_DAYS = 30
_worker_guard = threading.Lock()
_worker_thread = None


@lru_cache(maxsize=1)
def _district_boundaries():
    cache_path = Path(BASE_DIR) / "database" / "osm_bihar_district_boundaries.geojson"
    return load_district_boundaries(cache_path=cache_path)


def _canonical_geometry(geometry):
    return json.dumps(geometry, sort_keys=True, separators=(",", ":"))


def _geometry_digest(geometry_json):
    return hashlib.sha256(geometry_json.encode("utf-8")).hexdigest()[:20]


def _district_for_geometry(geometry):
    boundaries = _district_boundaries()
    ring = geometry["coordinates"][0]
    longitude = sum(point[0] for point in ring[:-1]) / max(1, len(ring) - 1)
    latitude = sum(point[1] for point in ring[:-1]) / max(1, len(ring) - 1)
    for district, polygon in boundaries.items():
        if _point_in_geometry(longitude, latitude, polygon) and all(
            _point_in_geometry(point[0], point[1], polygon) for point in ring[:-1]
        ):
            return district
    return None


def _grid_for_location(location):
    if not isinstance(location, dict):
        raise ValueError("Choose a point inside Patna or Begusarai.")
    try:
        longitude = float(location.get("longitude"))
        latitude = float(location.get("latitude"))
    except (TypeError, ValueError):
        raise ValueError("Choose a valid point inside Patna or Begusarai.")
    if not (-180 < longitude < 180 and -90 < latitude < 90):
        raise ValueError("Choose a valid point inside Patna or Begusarai.")

    width = GRID_WIDTH_DEGREES
    center_lon = round(round(longitude / width) * width, 6)
    center_lat = round(round(latitude / width) * width, 6)
    geometry = _grid_geometry(center_lon, center_lat)
    boundaries = _district_boundaries()
    for district, polygon in boundaries.items():
        polygons = polygon["coordinates"] if polygon["type"] == "MultiPolygon" else [polygon["coordinates"]]
        rings = [ring for item in polygons for ring in item]
        if _cell_is_inside_geometry(center_lon, center_lat, width / 2, polygon, rings):
            return district, geometry
    raise ValueError("That map point is outside the Patna and Begusarai research area.")


def _grid_geometry(center_lon, center_lat):
    half = GRID_WIDTH_DEGREES / 2
    boundary = [
        [round(center_lon - half, 6), round(center_lat - half, 6)],
        [round(center_lon + half, 6), round(center_lat - half, 6)],
        [round(center_lon + half, 6), round(center_lat + half, 6)],
        [round(center_lon - half, 6), round(center_lat + half, 6)],
    ]
    return parse_satellite_geometry({"boundary": boundary})


def _grid_sample_id(district, geometry):
    prefix = "PAT" if district == "Patna" else "BEG"
    return f"{prefix}-GRID-{_geometry_digest(_canonical_geometry(geometry))}"


def _resolve_requested_area(payload):
    if "location" in payload:
        district, geometry = _grid_for_location(payload["location"])
        return None, district, geometry

    if "boundary" in payload:
        geometry = parse_satellite_geometry({"boundary": payload["boundary"]})
        district = _district_for_geometry(geometry)
        if district is None:
            raise ValueError("Draw a field boundary inside Patna or Begusarai.")
        return None, district, geometry

    sample_id = payload.get("sample_id")
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 80:
        raise ValueError("Choose a research grid or draw a field first.")

    from routes.environmental_anomalies import _load_mismatch_collection

    for feature in _load_mismatch_collection().get("features", []):
        properties = feature.get("properties", {})
        if properties.get("sample_id") == sample_id:
            district = properties.get("district")
            geometry = parse_satellite_geometry({"boundary": feature["geometry"]["coordinates"][0][:-1]})
            return sample_id, district, geometry

    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT boundary_json FROM custom_research_fields WHERE sample_id = ?",
            (sample_id,),
        ).fetchone()
    finally:
        connection.close()
    if row:
        geometry = json.loads(row["boundary_json"])
        district = _district_for_geometry(geometry)
        if district:
            return sample_id, district, geometry
    raise ValueError("That grid is not available in the research map.")


def _ensure_field(connection, requested_id, district, geometry):
    geometry_json = _canonical_geometry(geometry)
    existing = connection.execute(
        "SELECT sample_id FROM custom_research_fields WHERE boundary_json = ? LIMIT 1",
        (geometry_json,),
    ).fetchone()
    if existing:
        return existing["sample_id"], geometry_json
    if requested_id:
        sample_id = requested_id
    else:
        prefix = "PAT" if district == "Patna" else "BEG"
        sample_id = f"{prefix}-GRID-{_geometry_digest(geometry_json)}"
    connection.execute(
        "INSERT OR IGNORE INTO custom_research_fields (sample_id, boundary_json) VALUES (?, ?)",
        (sample_id, geometry_json),
    )
    return sample_id, geometry_json


def _job_response(job_id, sample_id, status, geometry, *, cached=False, result=None):
    response = {
        "job_id": job_id,
        "sample_id": sample_id,
        "status": status,
        "cached": cached,
        "status_url": f"/api/satellite/analysis-jobs/{job_id}" if job_id else None,
        "geometry": geometry,
    }
    if result is not None:
        response["result"] = result
    return response


def _claim_job():
    connection = get_db_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE satellite_analysis_jobs SET status = 'queued', started_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP WHERE status = 'processing' "
            "AND updated_at < datetime('now', '-60 minutes')"
        )
        row = connection.execute(
            "SELECT job_id, sample_id, boundary_json FROM satellite_analysis_jobs "
            "WHERE status = 'queued' ORDER BY requested_at LIMIT 1"
        ).fetchone()
        if row:
            connection.execute(
                "UPDATE satellite_analysis_jobs SET status = 'processing', started_at = CURRENT_TIMESTAMP, "
                "updated_at = CURRENT_TIMESTAMP WHERE job_id = ? AND status = 'queued'",
                (row["job_id"],),
            )
        connection.commit()
        return dict(row) if row else None
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _run_job(job):
    geometry = json.loads(job["boundary_json"])
    boundary = geometry["coordinates"][0][:-1]
    from routes.satellite import api_satellite_seasonal

    handler = getattr(api_satellite_seasonal, "__wrapped__", api_satellite_seasonal)
    with app.test_request_context(
        "/api/satellite/seasonal", method="POST", json={"boundary": boundary}
    ):
        response = handler()
    result = response.get_json()
    if response.status_code != 200:
        raise RuntimeError(result.get("error", "Satellite analysis failed."))
    _persist_scene_observations(job["sample_id"], geometry, result)
    return result


def _persist_scene_observations(sample_id, geometry, result):
    district = _district_for_geometry(geometry)
    if district not in {"Patna", "Begusarai"}:
        raise ValueError("Analysis boundary is outside the supported districts.")
    geometry_json = _canonical_geometry(geometry)
    connection = get_db_connection()
    try:
        connection.execute(
            "INSERT OR IGNORE INTO satellite_sample_fields "
            "(sample_id, district, crop_label, boundary_json) VALUES (?, ?, 'unknown', ?)",
            (sample_id, district, geometry_json),
        )
        field = connection.execute(
            "SELECT boundary_json FROM satellite_sample_fields WHERE sample_id = ?",
            (sample_id,),
        ).fetchone()
        if not field or field["boundary_json"] != geometry_json:
            raise ValueError("The saved field identifier is already linked to another boundary.")
        saved_count = 0
        for observation in result.get("observations", []):
            if not observation.get("item_id") or not observation.get("acquired_at"):
                continue
            cursor = connection.execute(
                "INSERT OR IGNORE INTO satellite_sample_observations "
                "(sample_id, collection, item_id, acquired_at, cloud_cover_pct, mean_ndvi, "
                "median_ndvi, green_pixels_pct, valid_pixels, field_pixels, coverage_pct, quality) "
                "VALUES (?, 'sentinel-2-l2a', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sample_id, observation["item_id"], observation["acquired_at"],
                    observation.get("cloud_cover_pct"), observation["mean_ndvi"],
                    observation["median_ndvi"], observation["green_pixels_pct"],
                    observation["valid_pixels"], observation["field_pixels"],
                    observation["coverage_pct"], observation["quality"],
                ),
            )
            saved_count += cursor.rowcount
        connection.commit()
        result["stored_scene_observations"] = saved_count
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _worker_loop():
    while True:
        job = None
        try:
            job = _claim_job()
            if not job:
                time.sleep(2)
                continue
            result = _run_job(job)
            connection = get_db_connection()
            try:
                connection.execute(
                    "UPDATE satellite_analysis_jobs SET status = 'ready', result_json = ?, "
                    "error_message = NULL, updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
                    (json.dumps(result, separators=(",", ":")), job["job_id"]),
                )
                connection.commit()
            finally:
                connection.close()
        except Exception:
            logger.exception("Queued satellite analysis failed")
            if job:
                connection = get_db_connection()
                try:
                    connection.execute(
                        "UPDATE satellite_analysis_jobs SET status = 'failed', "
                        "error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
                        ("Analysis could not finish. Please retry this area.", job["job_id"]),
                    )
                    connection.commit()
                finally:
                    connection.close()
            time.sleep(1)


def _ensure_worker_running():
    global _worker_thread
    with _worker_guard:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(
                target=_worker_loop, name="satellite-analysis-worker", daemon=True
            )
            _worker_thread.start()


@app.route("/api/satellite/analysis-jobs", methods=["POST"])
@limiter.limit(MAX_JOBS_PER_HOUR)
def api_create_satellite_analysis_job():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Choose a research grid or draw a field first."}), 400
    try:
        requested_id, district, geometry = _resolve_requested_area(payload)
    except (ValueError, TypeError, KeyError) as error:
        return jsonify({"error": str(error)}), 400
    except Exception:
        logger.exception("Could not verify the requested research area")
        return jsonify({"error": "Could not verify that map area right now. Please retry."}), 503

    geometry_json = _canonical_geometry(geometry)
    area_key = _geometry_digest(geometry_json)
    connection = get_db_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM satellite_analysis_jobs WHERE requested_at < datetime('now', '-30 days') "
            "AND status IN ('ready', 'failed')"
        )
        sample_id, geometry_json = _ensure_field(connection, requested_id, district, geometry)
        cached = connection.execute(
            "SELECT result_json FROM satellite_analysis_history WHERE sample_id = ? "
            "AND created_at >= datetime('now', ?) ORDER BY id DESC LIMIT 1",
            (sample_id, f"-{CACHE_DAYS} days"),
        ).fetchone()
        if cached:
            result = json.loads(cached["result_json"])
            result["field_id"] = sample_id
            connection.commit()
            return jsonify(_job_response(None, sample_id, "ready", geometry, cached=True, result=result))

        active = connection.execute(
            "SELECT job_id, status, result_json FROM satellite_analysis_jobs "
            "WHERE area_key = ? AND (status IN ('queued', 'processing') "
            "OR (status = 'ready' AND updated_at >= datetime('now', '-30 days'))) "
            "ORDER BY requested_at DESC LIMIT 1", (area_key,),
        ).fetchone()
        if active and active["status"] == "ready" and active["result_json"]:
            result = json.loads(active["result_json"])
            result["field_id"] = sample_id
            connection.commit()
            return jsonify(_job_response(active["job_id"], sample_id, "ready", geometry, cached=True, result=result))
        if active:
            response = _job_response(active["job_id"], sample_id, active["status"], geometry)
            connection.commit()
            _ensure_worker_running()
            return jsonify(response), 202

        job_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO satellite_analysis_jobs (job_id, area_key, sample_id, boundary_json, status) "
            "VALUES (?, ?, ?, ?, 'queued')",
            (job_id, area_key, sample_id, geometry_json),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        logger.exception("Could not enqueue satellite analysis")
        return jsonify({"error": "Could not queue this analysis. Please retry."}), 503
    finally:
        connection.close()
    _ensure_worker_running()
    return jsonify(_job_response(job_id, sample_id, "queued", geometry)), 202


@app.route("/api/satellite/analysis-jobs/<job_id>", methods=["GET"])
@limiter.limit("60 per minute")
def api_satellite_analysis_job_status(job_id):
    try:
        job_id = str(uuid.UUID(job_id))
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": "Analysis job was not found."}), 404
    _ensure_worker_running()
    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT job_id, sample_id, boundary_json, status, result_json, error_message, requested_at, updated_at "
            "FROM satellite_analysis_jobs WHERE job_id = ?", (job_id,),
        ).fetchone()
    finally:
        connection.close()
    if not row:
        return jsonify({"error": "Analysis job was not found."}), 404
    response = dict(row)
    response["geometry"] = json.loads(response.pop("boundary_json"))
    result_json = response.pop("result_json")
    response["result"] = json.loads(result_json) if result_json else None
    return jsonify(response)


@app.route("/api/satellite/research-grids", methods=["GET"])
@limiter.limit("30 per minute")
def api_satellite_research_grids():
    try:
        bbox_values = [float(value) for value in (request.args.get("bbox") or "").split(",")]
        if len(bbox_values) != 4:
            raise ValueError
        west, south, east, north = bbox_values
        if not all(map(math.isfinite, bbox_values)) or west >= east or south >= north:
            raise ValueError
        if east - west > 0.2 or north - south > 0.2:
            return jsonify({"error": "Zoom in to see the approximately 500 m research grid cells."}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "A valid, zoomed-in map view is required."}), 400

    try:
        boundaries = _district_boundaries()
    except Exception:
        logger.exception("Could not load official district boundaries for grid display")
        return jsonify({"error": "Research grid boundaries are temporarily unavailable."}), 503

    width = GRID_WIDTH_DEGREES
    half = width / 2
    first_column = math.ceil((west - half) / width)
    last_column = math.floor((east + half) / width)
    first_row = math.ceil((south - half) / width)
    last_row = math.floor((north + half) / width)
    features = []
    for district, polygon in boundaries.items():
        polygons = polygon["coordinates"] if polygon["type"] == "MultiPolygon" else [polygon["coordinates"]]
        boundary_rings = [ring for item in polygons for ring in item]
        ring_bounds = [
            (ring, min(point[0] for point in ring), min(point[1] for point in ring),
             max(point[0] for point in ring), max(point[1] for point in ring))
            for ring in boundary_rings
        ]
        for row in range(first_row, last_row + 1):
            center_lat = round(row * width, 6)
            for column in range(first_column, last_column + 1):
                center_lon = round(column * width, 6)
                if not (west - half <= center_lon <= east + half and south - half <= center_lat <= north + half):
                    continue
                if not _point_in_geometry(center_lon, center_lat, polygon):
                    continue
                min_lon, max_lon = center_lon - half, center_lon + half
                min_lat, max_lat = center_lat - half, center_lat + half
                nearby_rings = [
                    ring for ring, ring_min_lon, ring_min_lat, ring_max_lon, ring_max_lat in ring_bounds
                    if ring_min_lon <= max_lon and ring_max_lon >= min_lon
                    and ring_min_lat <= max_lat and ring_max_lat >= min_lat
                ]
                if not _cell_is_inside_geometry(
                    center_lon, center_lat, half, polygon, nearby_rings
                ):
                    continue
                geometry = _grid_geometry(center_lon, center_lat)
                features.append({
                    "type": "Feature",
                    "geometry": geometry,
                    "properties": {
                        "sample_id": _grid_sample_id(district, geometry),
                        "district": district,
                        "center_longitude": center_lon,
                        "center_latitude": center_lat,
                    },
                })
                if len(features) > 2500:
                    return jsonify({"error": "Zoom in further to load the research grid cells."}), 400
    return jsonify({
        "type": "FeatureCollection",
        "features": features,
        "grid_cell_width_degrees": width,
        "summary": {"visible_cells": len(features)},
    })
