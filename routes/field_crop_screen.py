"""A single-field, evidence-led crop-season screen using saved NDVI history."""

import json
import math
import statistics

from flask import jsonify, request
from shapely.geometry import shape

from app import app, get_db_connection, limiter

SCREEN_MONTHS = (11, 12, 1, 2, 3, 4, 5)
MIN_MONTH_OBSERVATIONS = 5
MIN_NDVI_SEPARATION = 0.10
MIN_MONTH_FIELD_COVERAGE_PCT = 75.0


def _field_geometry(connection, payload):
    sample_id = payload.get("sample_id")
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 60:
        raise ValueError("Save or select this field first so the crop screen is attached to it.")

    row = connection.execute(
        "SELECT boundary_json FROM custom_research_fields WHERE sample_id = ?", (sample_id,)
    ).fetchone()
    if row is None:
        row = connection.execute(
            "SELECT boundary_json FROM satellite_sample_fields WHERE sample_id = ?", (sample_id,)
        ).fetchone()
    if row is None:
        raise LookupError("That saved field was not found. Select or draw the field again.")
    try:
        return json.loads(row["boundary_json"]), sample_id
    except (TypeError, ValueError):
        raise ValueError("The saved field boundary could not be read.") from None


def _overlapping_grids(connection, field_geometry):
    target = shape(field_geometry)
    if target.is_empty or not target.is_valid or target.area <= 0:
        raise ValueError("Draw a valid field boundary before screening.")
    rows = connection.execute(
        "SELECT sample_id, boundary_json FROM satellite_sample_fields"
    ).fetchall()
    overlaps = []
    for row in rows:
        try:
            grid = shape(json.loads(row["boundary_json"]))
            intersection_area = target.intersection(grid).area
        except (TypeError, ValueError):
            continue
        if intersection_area > 0:
            overlaps.append((row["sample_id"], intersection_area))
    covered_area = sum(area for _sample_id, area in overlaps)
    coverage_pct = min(100.0, covered_area / target.area * 100.0) if target.area else 0.0
    return overlaps, coverage_pct


@app.route("/api/satellite/field-crop-screen", methods=["POST"])
@limiter.limit("5 per hour")
def api_field_crop_screen():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Choose or draw one field before screening."}), 400

    connection = get_db_connection()
    try:
        geometry, sample_id = _field_geometry(connection, payload)
        overlaps, field_coverage_pct = _overlapping_grids(connection, geometry)
    except LookupError as error:
        connection.close()
        return jsonify({"error": str(error)}), 404
    except ValueError as error:
        connection.close()
        return jsonify({"error": str(error)}), 400
    except Exception:
        connection.close()
        app.logger.exception("Could not resolve field crop screen boundary")
        return jsonify({"error": "Could not load this field boundary right now."}), 500

    if not overlaps:
        connection.close()
        return jsonify({
            "error": "No historical research grid overlaps this field yet. The field can still be saved and checked after data coverage is added.",
            "field_coverage_pct": 0,
        }), 404

    try:
        placeholders = ",".join("?" for _sample_id, _area in overlaps)
        params = [sample_id for sample_id, _area in overlaps]
        observation_rows = connection.execute(
            "SELECT sample_id, CAST(strftime('%Y', acquired_at) AS INTEGER) AS year, "
            "CAST(strftime('%m', acquired_at) AS INTEGER) AS month, AVG(mean_ndvi) AS mean_ndvi, "
            "COUNT(*) AS scene_count "
            "FROM satellite_sample_observations "
            f"WHERE sample_id IN ({placeholders}) AND quality IN ('good', 'partial') "
            "AND acquired_at >= '2016-01-01' AND acquired_at < '2026-01-01' "
            "GROUP BY sample_id, year, month ORDER BY year, month",
            params,
        ).fetchall()
    except Exception:
        connection.close()
        app.logger.exception("Could not load stored satellite history for field crop screen")
        return jsonify({"error": "Could not read satellite history for this field right now."}), 500
    connection.close()

    weights = dict(overlaps)
    by_year_month = {}
    for row in observation_rows:
        if row["year"] is None or row["month"] is None:
            continue
        year, month = int(row["year"]), int(row["month"])
        if month not in SCREEN_MONTHS or row["mean_ndvi"] is None:
            continue
        key = (year, month)
        by_year_month.setdefault(key, []).append((float(row["mean_ndvi"]), weights[row["sample_id"]]))

    field_series = {}
    field_month_coverage = {}
    total_overlap_area = sum(weights.values())
    for key, values in by_year_month.items():
        total_weight = sum(weight for _value, weight in values)
        if total_weight <= 0:
            continue
        field_series[key] = sum(value * weight for value, weight in values) / total_weight
        field_month_coverage[key] = min(100.0, total_weight / total_overlap_area * 100.0) if total_overlap_area else 0.0

    monthly_climatology = {}
    monthly_counts = {}
    monthly_spatial_coverage = {}
    for month in SCREEN_MONTHS:
        accepted = [
            (value, field_month_coverage[(year, observed_month)])
            for (year, observed_month), value in field_series.items()
            if observed_month == month
            and field_month_coverage[(year, observed_month)] >= MIN_MONTH_FIELD_COVERAGE_PCT
        ]
        values = [value for value, _coverage in accepted]
        monthly_counts[month] = len(values)
        monthly_climatology[month] = statistics.fmean(values) if values else None
        monthly_spatial_coverage[month] = (
            round(statistics.fmean(coverage for _value, coverage in accepted), 1) if accepted else 0.0
        )

    enough_data = all(monthly_counts[month] >= MIN_MONTH_OBSERVATIONS for month in SCREEN_MONTHS)
    result = {
        "sample_id": sample_id,
        "field_coverage_pct": round(field_coverage_pct, 1),
        "overlapping_grid_count": len(overlaps),
        "field_month_observation_count": len(field_series),
        "years": "2016–2025",
        "quality_filter": "Stored Sentinel-2 observations marked good or partial",
        "monthly_observation_counts": {str(month): monthly_counts[month] for month in SCREEN_MONTHS},
        "monthly_spatial_coverage_pct": {str(month): monthly_spatial_coverage[month] for month in SCREEN_MONTHS},
        "monthly_ndvi": {
            str(month): round(value, 3) if value is not None else None
            for month, value in monthly_climatology.items()
        },
        "status": "insufficient_data",
        "candidate_group": None,
        "candidate_crops": [],
        "winter_peak_month": None,
        "winter_rise_ndvi": None,
        "spring_decline_ndvi": None,
        "interpretation": "Not enough quality-filtered monthly observations to screen this field yet.",
        "limits": [
            "This is a pattern screen from grid observations overlapping the field, not a crop-classification model.",
            "The satellite grid values are area-weighted context; they are not measurements made only inside the drawn boundary.",
            "NDVI cannot distinguish crop species or verify what was planted. A farmer report or field visit is needed.",
        ],
    }

    if enough_data:
        peak_month = max((1, 2, 3), key=lambda month: monthly_climatology[month])
        peak = monthly_climatology[peak_month]
        winter_baseline = statistics.fmean((monthly_climatology[11], monthly_climatology[12]))
        spring_baseline = statistics.fmean((monthly_climatology[4], monthly_climatology[5]))
        rise = peak - winter_baseline
        decline = peak - spring_baseline
        rabi_like = rise >= MIN_NDVI_SEPARATION and decline >= MIN_NDVI_SEPARATION
        result.update({
            "status": "candidate_pattern" if rabi_like else "no_clear_rabi_pattern",
            "candidate_group": "rabi_season_vegetation" if rabi_like else None,
            "candidate_crops": (
                ["wheat", "maize", "mustard", "lentil", "potato", "other rabi crops"] if rabi_like else []
            ),
            "winter_peak_month": peak_month,
            "winter_rise_ndvi": round(rise, 3),
            "spring_decline_ndvi": round(decline, 3),
            "interpretation": (
                "The field’s overlapping satellite history has a Rabi-like winter green-up and spring decline. "
                "This is consistent with several winter crops; it cannot choose among them."
                if rabi_like else
                "The available field history does not show the selected Rabi-like green-up and spring-decline pattern. "
                "That does not rule out any specific crop."
            ),
        })

    result["message"] = (
        f"Crop screen completed for {sample_id}. "
        + ("A Rabi-like pattern is a candidate only; confirm the crop with a farmer." if result["status"] == "candidate_pattern" else result["interpretation"])
    )
    result["analysis_type"] = "field_crop_screen"
    result["method"] = {
        "rule": (
            "At least five quality-filtered field-month observations in each of November, December, "
            "January, February, March, April and May; the Jan–Mar NDVI peak must be at least 0.10 "
            "above both the Nov–Dec mean and the Apr–May mean."
        ),
        "quality_filter": result["quality_filter"],
        "minimum_field_spatial_coverage_pct": MIN_MONTH_FIELD_COVERAGE_PCT,
        "grid_ids_used": [grid_id for grid_id, _weight in overlaps],
        "grid_observation_note": "Each date first averages available scenes per grid; grid means are then weighted by field-overlap area.",
    }
    save_connection = get_db_connection()
    try:
        cursor = save_connection.execute(
            "INSERT INTO satellite_analysis_history (sample_id, result_json) VALUES (?, ?)",
            (sample_id, json.dumps(result, separators=(",", ":"), sort_keys=True)),
        )
        save_connection.commit()
        analysis_id = cursor.lastrowid
    except Exception:
        save_connection.rollback()
        app.logger.exception("Could not save field crop screen result")
        return jsonify({"error": "The crop screen ran, but its result could not be saved to this field."}), 500
    finally:
        save_connection.close()
    return jsonify({**result, "analysis_id": analysis_id})
