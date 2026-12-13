"""Historical same-season weather analogs with divergent vegetation responses."""

import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from flask import jsonify

from app import app, get_db_connection, limiter

LOW_NDVI_DIVERGENCE = -0.15
HIGH_NDVI_DIVERGENCE = 0.15
MAX_ANALOG_WEATHER_DISTANCE = 1.25
ANALOGS_PER_MONTH = 8
ANALYSIS_CACHE_PATH = Path(__file__).resolve().parents[1] / "database" / "environmental_weather_mismatch_2016_2025.json"


def _mean(values):
    return sum(values) / len(values) if values else None


def _std(values):
    if len(values) < 2:
        return 0.0
    center = _mean(values)
    return math.sqrt(sum((value - center) ** 2 for value in values) / len(values))


def _weather_point(cell):
    lat, lon = cell["center"]
    return round(lat * 4) / 4, round(lon * 4) / 4


@lru_cache(maxsize=1)
def _build_mismatch_collection():
    connection = get_db_connection()
    try:
        field_rows = connection.execute(
            "SELECT sample_id, district, boundary_json FROM satellite_sample_fields "
            "WHERE sample_id LIKE '%-AUTO-%'"
        ).fetchall()
        cells = {}
        for row in field_rows:
            geometry = json.loads(row["boundary_json"])
            ring = geometry.get("coordinates", [[]])[0]
            if len(ring) < 4:
                continue
            center_lon = sum(point[0] for point in ring[:-1]) / (len(ring) - 1)
            center_lat = sum(point[1] for point in ring[:-1]) / (len(ring) - 1)
            cells[row["sample_id"]] = {
                "sample_id": row["sample_id"],
                "district": row["district"],
                "geometry": geometry,
                "center": (center_lat, center_lon),
            }

        weather_rows = connection.execute(
            "SELECT sample_id, year, month, precipitation_total_mm, temperature_mean_c "
            "FROM satellite_sample_weather_monthly"
        ).fetchall()
        # Collapse duplicate samples onto distinct ERA5 point/month observations.
        weather_values = {}
        for row in weather_rows:
            cell = cells.get(row["sample_id"])
            if not cell:
                continue
            point = _weather_point(cell)
            key = (point, int(row["year"]), int(row["month"]))
            weather_values.setdefault(key, (
                float(row["precipitation_total_mm"]),
                float(row["temperature_mean_c"]),
            ))

        weather_climatology = defaultdict(list)
        for (point, _year, month), values in weather_values.items():
            weather_climatology[(point, month)].append(values)
        weather_z = {}
        for key, values in weather_values.items():
            point, _year, month = key
            climate = weather_climatology[(point, month)]
            rain_values = [item[0] for item in climate]
            temp_values = [item[1] for item in climate]
            rain_sd, temp_sd = _std(rain_values), _std(temp_values)
            weather_z[key] = (
                (values[0] - _mean(rain_values)) / rain_sd if rain_sd else 0.0,
                (values[1] - _mean(temp_values)) / temp_sd if temp_sd else 0.0,
            )

        observation_rows = connection.execute(
            "SELECT sample_id, CAST(strftime('%Y', acquired_at) AS INTEGER) AS year, "
            "CAST(strftime('%m', acquired_at) AS INTEGER) AS month, AVG(mean_ndvi) AS ndvi, "
            "COUNT(*) AS scenes "
            "FROM satellite_sample_observations "
            "WHERE quality IN ('good', 'partial') "
            "GROUP BY sample_id, year, month"
        ).fetchall()
    finally:
        connection.close()

    observations = []
    ndvi_baseline = defaultdict(list)
    for row in observation_rows:
        cell = cells.get(row["sample_id"])
        if not cell:
            continue
        year, month = int(row["year"]), int(row["month"])
        point = _weather_point(cell)
        weather_key = (point, year, month)
        if weather_key not in weather_z:
            continue
        value = float(row["ndvi"])
        key = (row["sample_id"], month)
        ndvi_baseline[key].append(value)
        observations.append({
            "sample_id": row["sample_id"], "district": cell["district"],
            "year": year, "month": month, "point": point,
            "ndvi": value, "scenes": int(row["scenes"]),
            "rain_z": weather_z[weather_key][0], "temp_z": weather_z[weather_key][1],
        })
    if not observations:
        return {"type": "FeatureCollection", "features": [], "summary": {"cells": 0}}

    baseline_mean = {key: _mean(values) for key, values in ndvi_baseline.items()}
    point_month_greenness = defaultdict(list)
    for row in observations:
        row["ndvi_anomaly"] = row["ndvi"] - baseline_mean[(row["sample_id"], row["month"])]
        point_month_greenness[(row["point"], row["year"], row["month"])].append(row["ndvi_anomaly"])
    analog_groups = {
        key: _mean(values)
        for key, values in point_month_greenness.items()
    }

    analogs_by_month = defaultdict(list)
    for (point, year, month), mean_anomaly in analog_groups.items():
        z = weather_z[(point, year, month)]
        analogs_by_month[month].append({
            "point": point, "year": year, "ndvi_anomaly": mean_anomaly,
            "rain_z": z[0], "temp_z": z[1],
        })

    events_by_cell = defaultdict(list)
    comparisons_by_cell = defaultdict(list)
    for row in observations:
        available = []
        for analog in analogs_by_month[row["month"]]:
            # Exclude the current location and year from the reference pool.
            if analog["point"] == row["point"] or analog["year"] == row["year"]:
                continue
            distance = math.hypot(
                analog["rain_z"] - row["rain_z"],
                analog["temp_z"] - row["temp_z"],
            )
            if distance <= MAX_ANALOG_WEATHER_DISTANCE:
                available.append((distance, analog))
        available.sort(key=lambda item: item[0])
        selected = available[:ANALOGS_PER_MONTH]
        if len(selected) < 4:
            continue
        expected = _mean([item[1]["ndvi_anomaly"] for item in selected])
        difference = row["ndvi_anomaly"] - expected
        event = {
            "year": row["year"], "month": row["month"],
            "observed_ndvi": round(row["ndvi"], 3),
            "observed_anomaly": round(row["ndvi_anomaly"], 3),
            "analog_ndvi_anomaly": round(expected, 3),
            "difference": round(difference, 3),
            "rain_z": round(row["rain_z"], 2),
            "temp_z": round(row["temp_z"], 2),
            "analog_count": len(selected),
            "mean_weather_distance": round(_mean([item[0] for item in selected]), 2),
            "analogs": [{
                "year": item[1]["year"],
                "rain_z": round(item[1]["rain_z"], 2),
                "temp_z": round(item[1]["temp_z"], 2),
                "ndvi_anomaly": round(item[1]["ndvi_anomaly"], 3),
            } for item in selected[:3]],
        }
        comparisons_by_cell[row["sample_id"]].append(event)
        if difference <= LOW_NDVI_DIVERGENCE or difference >= HIGH_NDVI_DIVERGENCE:
            events_by_cell[row["sample_id"]].append(event)

    features = []
    low_rates = []
    for sample_id, cell in cells.items():
        comparisons = comparisons_by_cell.get(sample_id, [])
        events = events_by_cell.get(sample_id, [])
        low_events = [event for event in events if event["difference"] <= LOW_NDVI_DIVERGENCE]
        high_events = [event for event in events if event["difference"] >= HIGH_NDVI_DIVERGENCE]
        low_rate = len(low_events) / len(comparisons) if comparisons else 0.0
        if comparisons:
            low_rates.append(low_rate)
        selected_events = sorted(events, key=lambda item: abs(item["difference"]), reverse=True)[:8]
        features.append({
            "type": "Feature", "geometry": cell["geometry"],
            "properties": {
                "sample_id": sample_id, "district": cell["district"],
                "matched_months": len(comparisons),
                "low_greenness_events": len(low_events),
                "high_greenness_events": len(high_events),
                "low_greenness_rate": round(low_rate, 3),
                "mean_anomaly_difference": round(_mean([e["difference"] for e in comparisons]) or 0, 3),
                "events": selected_events,
            },
        })
    features.sort(key=lambda feature: (
        feature["properties"]["low_greenness_rate"],
        feature["properties"]["low_greenness_events"],
    ), reverse=True)
    return {
        "type": "FeatureCollection", "features": features,
        "summary": {
            "cells": len(features),
            "cells_with_analogs": sum(bool(comparisons_by_cell.get(sid)) for sid in cells),
            "matched_cell_months": sum(len(value) for value in comparisons_by_cell.values()),
            "low_threshold": LOW_NDVI_DIVERGENCE,
            "high_threshold": HIGH_NDVI_DIVERGENCE,
            "analog_weather_distance_max": MAX_ANALOG_WEATHER_DISTANCE,
            "analogs_per_month": ANALOGS_PER_MONTH,
            "mean_low_rate": round(_mean(low_rates) or 0, 3),
            "years": [2016, 2025],
        },
    }


@app.route("/api/satellite/weather-mismatch")
@limiter.limit("20 per minute")
def api_satellite_weather_mismatch():
    try:
        collection = _load_mismatch_collection()
        return jsonify(collection)
    except Exception:
        app.logger.exception("Historical weather/greenness analog analysis failed")
        return jsonify({"error": "Weather and greenness comparison is temporarily unavailable."}), 503


@lru_cache(maxsize=1)
def _load_mismatch_collection():
    """Use the portable precomputed archive on hosting; compute from SQLite locally otherwise."""
    if ANALYSIS_CACHE_PATH.exists():
        with ANALYSIS_CACHE_PATH.open(encoding="utf-8") as source:
            return json.load(source)
    return _build_mismatch_collection()
