"""Small community crop-season reports attached to selected research grid cells."""

import math
import json
import re
import uuid

from flask import jsonify, request

from app import app, get_db_connection, limiter
from routes.environmental_anomalies import _load_mismatch_collection
from routes.satellite_services import parse_satellite_geometry

CROP_TYPES = {"wheat", "maize", "rice", "potato", "lentil", "mustard", "other"}
IRRIGATION_TYPES = {"yes", "no", "unknown"}
EVIDENCE_TYPES = {"farmer_report", "field_visit", "official_record", "other"}


def _known_grid_cell(sample_id):
    collection = _load_mismatch_collection()
    return any(
        feature.get("properties", {}).get("sample_id") == sample_id
        for feature in collection.get("features", [])
    )


def _known_custom_field(connection, sample_id):
    return connection.execute(
        "SELECT 1 FROM custom_research_fields WHERE sample_id = ?", (sample_id,)
    ).fetchone() is not None


@app.route("/api/satellite/research-fields", methods=["GET"])
@limiter.limit("30 per minute")
def api_research_fields():
    connection = get_db_connection()
    try:
        rows = connection.execute(
            "SELECT f.sample_id, f.boundary_json, f.created_at, "
            "(SELECT COUNT(*) FROM crop_observations o WHERE o.sample_id = f.sample_id) AS report_count, "
            "(SELECT COUNT(*) FROM satellite_analysis_history h WHERE h.sample_id = f.sample_id) AS analysis_count "
            "FROM custom_research_fields f ORDER BY f.created_at DESC LIMIT 500"
        ).fetchall()
    finally:
        connection.close()
    features = []
    for row in rows:
        try:
            geometry = json.loads(row["boundary_json"])
        except (TypeError, ValueError):
            continue
        features.append({"type": "Feature", "geometry": geometry, "properties": {
            "sample_id": row["sample_id"], "created_at": row["created_at"],
            "report_count": row["report_count"], "analysis_count": row["analysis_count"],
        }})
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/satellite/crop-observations", methods=["GET", "POST"])
@limiter.limit("30 per minute", methods=["GET"])
@limiter.limit("5 per hour", methods=["POST"])
def api_crop_observations():
    if request.method == "GET":
        sample_id = (request.args.get("sample_id") or "").strip()
        if not sample_id or len(sample_id) > 60:
            return jsonify({"error": "Choose a grid cell first."}), 400
        connection = get_db_connection()
        try:
            known = _known_grid_cell(sample_id) or _known_custom_field(connection, sample_id)
        finally:
            connection.close()
        if not known:
            return jsonify({"error": "That grid cell is not in the research map."}), 404
        connection = get_db_connection()
        try:
            total = connection.execute(
                "SELECT COUNT(*) FROM crop_observations WHERE sample_id = ?", (sample_id,)
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT crop_type, crop_year, sowing_month, harvest_month, "
                "yield_quintal_per_hectare, irrigation, evidence_type, note, submitted_at "
                "FROM crop_observations WHERE sample_id = ? "
                "ORDER BY submitted_at DESC, id DESC LIMIT 20",
                (sample_id,),
            ).fetchall()
        finally:
            connection.close()
        return jsonify({"sample_id": sample_id, "report_count": total, "reports": [dict(row) for row in rows]})

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON crop observation is required."}), 400
    sample_id = payload.get("sample_id")
    boundary = payload.get("boundary")
    geometry = None
    if boundary is not None:
        try:
            geometry = parse_satellite_geometry({"boundary": boundary})
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        sample_id = "CUSTOM-" + uuid.uuid4().hex[:16].upper()
    elif not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 60:
        return jsonify({"error": "Select a research grid or draw your field boundary."}), 400
    crop_type = payload.get("crop_type")
    if not isinstance(crop_type, str) or crop_type not in CROP_TYPES:
        return jsonify({"error": "Choose a crop from the list."}), 400
    year = payload.get("crop_year")
    if isinstance(year, bool) or not isinstance(year, int) or not 2016 <= year <= 2026:
        return jsonify({"error": "Crop year must be between 2016 and 2026."}), 400

    def optional_month(key):
        value = payload.get(key)
        if value in (None, ""):
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 12:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a month from 1 to 12.")
        return value

    try:
        sowing_month = optional_month("sowing_month")
        harvest_month = optional_month("harvest_month")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    yield_value = payload.get("yield_quintal_per_hectare")
    if yield_value in (None, ""):
        yield_value = None
    else:
        try:
            yield_value = float(yield_value)
        except (TypeError, ValueError):
            return jsonify({"error": "Yield must be a number in quintals per hectare."}), 400
        if not math.isfinite(yield_value) or not 0 <= yield_value <= 200:
            return jsonify({"error": "Yield must be between 0 and 200 quintals per hectare."}), 400

    irrigation = payload.get("irrigation", "unknown")
    evidence_type = payload.get("evidence_type")
    note = payload.get("note", "")
    contact_phone = payload.get("contact_phone", "")
    contact_consent = payload.get("contact_consent") is True
    if not isinstance(irrigation, str) or irrigation not in IRRIGATION_TYPES:
        return jsonify({"error": "Choose a valid irrigation response."}), 400
    if not isinstance(evidence_type, str) or evidence_type not in EVIDENCE_TYPES:
        return jsonify({"error": "Choose how this crop observation was verified."}), 400
    if not isinstance(note, str) or len(note) > 300:
        return jsonify({"error": "The note must be 300 characters or fewer."}), 400
    if not isinstance(contact_phone, str) or len(contact_phone) > 16:
        return jsonify({"error": "Enter a valid Indian mobile number."}), 400
    if contact_phone and not re.fullmatch(r"[+0-9() .-]+", contact_phone):
        return jsonify({"error": "Enter a valid Indian mobile number."}), 400
    phone_digits = ''.join(character for character in contact_phone if character.isdigit())
    if contact_phone and not (
        (len(phone_digits) == 10 and phone_digits[0] in "6789")
        or (len(phone_digits) == 12 and phone_digits.startswith("91") and phone_digits[2] in "6789")
    ):
        return jsonify({"error": "Enter a 10-digit mobile number, with or without +91."}), 400
    if contact_phone and not contact_consent:
        return jsonify({"error": "Please agree before we save this phone number."}), 400
    if contact_phone:
        contact_phone = "+91" + phone_digits[-10:]

    connection = get_db_connection()
    try:
        if geometry is None and not (_known_grid_cell(sample_id) or _known_custom_field(connection, sample_id)):
            return jsonify({"error": "That grid or saved field is not in the research map."}), 400
        if geometry is not None:
            connection.execute(
                "INSERT INTO custom_research_fields (sample_id, boundary_json) VALUES (?, ?)",
                (sample_id, json.dumps(geometry, separators=(",", ":"), sort_keys=True)),
            )
        cursor = connection.execute(
            "INSERT INTO crop_observations "
            "(sample_id, crop_type, crop_year, sowing_month, harvest_month, "
            "yield_quintal_per_hectare, irrigation, evidence_type, note, contact_phone) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sample_id, crop_type, year, sowing_month, harvest_month, yield_value,
             irrigation, evidence_type, note.strip(), contact_phone or None),
        )
        connection.commit()
        observation_id = cursor.lastrowid
    finally:
        connection.close()
    return jsonify({
        "id": observation_id,
        "sample_id": sample_id,
        "status": "user_reported_unverified",
        "message": "\u0906\u092a\u0915\u0947 \u0916\u0947\u0924 \u0915\u0940 \u091c\u093e\u0928\u0915\u093e\u0930\u0940 \u0938\u0941\u0930\u0915\u094d\u0937\u093f\u0924 \u0939\u094b \u0917\u0908\u0964 \u0906\u092a\u0915\u093e \u0928\u0902\u092c\u0930 \u0938\u093e\u0930\u094d\u0935\u091c\u0928\u093f\u0915 \u0928\u0939\u0940\u0902 \u0926\u093f\u0916\u0947\u0917\u093e\u0964 · Field details saved. Your number is not shown publicly.",
    }), 201
