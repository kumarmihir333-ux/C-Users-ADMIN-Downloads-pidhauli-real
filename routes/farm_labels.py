"""User-labelled land references and satellite-pattern similarity search."""

import csv
import json
import math
from pathlib import Path

from flask import jsonify, request

from app import app, get_db_connection, limiter
from routes.satellite_services import parse_satellite_geometry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LANDCOVER_PATH = PROJECT_ROOT / "database" / "satellite_sample_landcover_esa_worldcover_2021.csv"
GRID_PATH = PROJECT_ROOT / "database" / "satellite_sample_cells.geojson"


def _ring(payload):
    """Return the validated polygon's first ring as (lon, lat) pairs."""
    return payload["coordinates"][0]


def _inside(lon, lat, ring):
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous
        x2, y2 = current
        if ((y1 > lat) != (y2 > lat)) and lon < (x2 - x1) * (lat - y1) / ((y2 - y1) or 1e-15) + x1:
            inside = not inside
        previous = current
    return inside


def _grid_cells():
    if not GRID_PATH.exists() or not LANDCOVER_PATH.exists():
        return []
    with GRID_PATH.open(encoding="utf-8") as source:
        features = json.load(source).get("features", [])
    landcover = {}
    with LANDCOVER_PATH.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            landcover[row["sample_id"]] = row
    cells = []
    for feature in features:
        props = feature.get("properties", {})
        geometry = feature.get("geometry", {})
        if geometry.get("type") != "Polygon" or not geometry.get("coordinates"):
            continue
        ring = geometry["coordinates"][0]
        if len(ring) < 4:
            continue
        cells.append({
            "sample_id": props.get("sample_id"),
            "district": props.get("district"),
            "ring": ring,
            "center": [sum(point[0] for point in ring[:-1]) / (len(ring) - 1),
                       sum(point[1] for point in ring[:-1]) / (len(ring) - 1)],
            "landcover": landcover.get(props.get("sample_id"), {}),
        })
    return cells


def _profiles(connection, cells):
    rows = connection.execute(
        "SELECT sample_id, CAST(strftime('%m', acquired_at) AS INTEGER) AS month, "
        "AVG(mean_ndvi) AS mean_ndvi, COUNT(*) AS observations "
        "FROM satellite_sample_observations WHERE quality IN ('good', 'partial') "
        "GROUP BY sample_id, month"
    ).fetchall()
    profiles = {}
    for row in rows:
        profiles.setdefault(row["sample_id"], {})[int(row["month"])] = float(row["mean_ndvi"])
    result = {}
    for cell in cells:
        cover = cell["landcover"]
        ndvi = profiles.get(cell["sample_id"], {})
        # Missing months are excluded when comparing temporal shape.
        result[cell["sample_id"]] = {
            "ndvi": ndvi,
            "cropland": float(cover.get("cropland_pct", 0) or 0) / 100,
            "built_up": float(cover.get("built_up_pct", 0) or 0) / 100,
            "water": float(cover.get("water_pct", 0) or 0) / 100,
            "tree_cover": float(cover.get("tree_cover_pct", 0) or 0) / 100,
            "cell": cell,
        }
    return result


def _average_profile(reference_ids, profiles):
    references = [profiles[key] for key in reference_ids if key in profiles]
    if not references:
        return None
    return {
        "land": {key: sum(profile[key] for profile in references) / len(references)
                 for key in ("cropland", "built_up", "water", "tree_cover")},
        "ndvi": {month: sum(profile["ndvi"][month] for profile in references if month in profile["ndvi"])
                 / sum(1 for profile in references if month in profile["ndvi"])
                 for month in range(1, 13)
                 if any(month in profile["ndvi"] for profile in references)},
    }


def _similarity(profile, reference):
    land_distance = sum(abs(profile[key] - reference["land"][key])
                        for key in reference["land"]) / len(reference["land"])
    shared_months = [month for month in reference["ndvi"] if month in profile["ndvi"]]
    land_score = max(0.0, 1.0 - land_distance)
    if not shared_months:
        return land_score, 0
    temporal_distance = sum(abs(profile["ndvi"][month] - reference["ndvi"][month])
                            for month in shared_months) / len(shared_months)
    temporal_score = max(0.0, 1.0 - temporal_distance / 0.5)
    return 0.6 * temporal_score + 0.4 * land_score, len(shared_months)


def _rank_similarity(reference_ids, non_farm_ids, profiles):
    farm_reference = _average_profile(reference_ids, profiles)
    if not farm_reference:
        return []
    non_farm_reference = _average_profile(non_farm_ids, profiles)
    labelled_ids = set(reference_ids) | set(non_farm_ids)
    ranked = []
    for sample_id, profile in profiles.items():
        if sample_id in labelled_ids:
            continue
        score, compared_months = _similarity(profile, farm_reference)
        negative_score = None
        if non_farm_reference:
            negative_score, _ = _similarity(profile, non_farm_reference)
            # With positive and negative examples, rank by which label signature
            # the cell is closer to. This is a relative score, not a probability.
            score = max(0.0, min(1.0, 0.5 + (score - negative_score) / 2))
        cell = profile["cell"]
        ranked.append({
            "sample_id": sample_id,
            "district": cell["district"],
            "center": cell["center"],
            "similarity_pct": round(score * 100, 1),
            "cropland_pct": round(profile["cropland"] * 100, 1),
            "built_up_pct": round(profile["built_up"] * 100, 1),
            "ndvi_months_compared": compared_months,
            "non_farm_similarity_pct": round(negative_score * 100, 1) if negative_score is not None else None,
        })
    return sorted(ranked, key=lambda item: item["similarity_pct"], reverse=True)[:12]


@app.route("/api/farm-labels", methods=["GET", "POST"])
@limiter.limit("30 per minute", methods=["GET"])
@limiter.limit("10 per minute", methods=["POST"])
def api_farm_labels():
    if request.method == "GET":
        connection = get_db_connection()
        rows = connection.execute(
            "SELECT id, label, boundary_json, area_hectares, notes, created_at "
            "FROM farm_land_labels ORDER BY id DESC LIMIT 500"
        ).fetchall()
        connection.close()
        return jsonify({"labels": [{**dict(row), "boundary": json.loads(row["boundary_json"])} for row in rows]})

    payload = request.get_json(silent=True) or {}
    label = payload.get("label")
    if label not in ("farm", "not_farm"):
        return jsonify({"error": "Choose farm or not farm for this mapped area."}), 400
    try:
        geometry = parse_satellite_geometry(payload)
        area_hectares = float(payload.get("area_hectares", 0))
        if not math.isfinite(area_hectares) or area_hectares < 0 or area_hectares > 200:
            raise ValueError("Area must be between 0 and 200 hectares.")
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400
    ring = _ring(geometry)
    cells = _grid_cells()
    reference_ids = [cell["sample_id"] for cell in cells if _inside(*cell["center"], ring)]
    connection = get_db_connection()
    cursor = connection.execute(
        "INSERT INTO farm_land_labels (label, boundary_json, area_hectares, notes) VALUES (?, ?, ?, ?)",
        (label, json.dumps(geometry["coordinates"][0], separators=(",", ":")), area_hectares,
         str(payload.get("notes", ""))[:500]),
    )
    connection.commit()
    label_id = cursor.lastrowid
    matches = []
    if label == "farm":
        saved_labels = connection.execute(
            "SELECT label, boundary_json FROM farm_land_labels"
        ).fetchall()
        farm_reference_ids, non_farm_reference_ids = set(), set()
        for saved in saved_labels:
            saved_ring = json.loads(saved["boundary_json"])
            target_ids = farm_reference_ids if saved["label"] == "farm" else non_farm_reference_ids
            target_ids.update(cell["sample_id"] for cell in cells if _inside(*cell["center"], saved_ring))
        matches = _rank_similarity(farm_reference_ids, non_farm_reference_ids, _profiles(connection, cells))
    connection.close()
    return jsonify({
        "id": label_id,
        "label": label,
        "reference_cells": reference_ids,
        "matches": matches,
        "message": (
            "Farm reference saved. Similarity ranks existing grid cells using monthly NDVI shape and 2021 land-cover fractions; it is a screening aid, not a crop confirmation."
            if label == "farm" else "Non-farm reference saved."
        ),
    }), 201
