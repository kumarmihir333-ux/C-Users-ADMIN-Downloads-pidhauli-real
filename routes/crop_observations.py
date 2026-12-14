"""Small community crop-season reports attached to selected research grid cells."""

import math
import json
import re
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import jsonify, request

from app import app, get_db_connection, limiter
from routes.environmental_anomalies import _load_mismatch_collection
from routes.satellite_services import parse_satellite_geometry

CROP_TYPES = {"wheat", "maize", "rice", "potato", "lentil", "mustard", "other"}
CROP_SEASONS = {"rabi", "kharif", "summer", "unknown"}
IRRIGATION_TYPES = {"yes", "no", "unknown"}
EVIDENCE_TYPES = {"farmer_report", "field_visit", "official_record", "other"}
FIELD_ACTIVITY_TYPES = {"sowing", "irrigation", "fertilizer", "manure", "harvest", "sale", "other"}
FIELD_ACTIVITY_UNITS = {"kg", "kg_per_acre", "litre", "litre_per_acre", "quintal", "mm", "bag", "other"}
FIELD_SALE_CHANNELS = {"village_buyer", "mandi", "fpo", "processor", "other"}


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


def _link_field_to_existing_grids(connection, field_id, geometry):
    """Persist links to intersecting cells; historical observation rows stay untouched."""
    from shapely.geometry import shape

    field_shape = shape(geometry)
    # Degrees are sufficient for the overlap percentage because both shapes
    # are in the same small Bihar region; convert the reported area to m².
    latitude_scale = 111_320.0
    longitude_scale = latitude_scale * max(
        0.01, math.cos(math.radians(field_shape.centroid.y))
    )
    scale_area = latitude_scale * longitude_scale
    rows = connection.execute(
        "SELECT sample_id, boundary_json FROM satellite_sample_fields"
    ).fetchall()
    for row in rows:
        try:
            grid_shape = shape(json.loads(row["boundary_json"]))
            intersection_area = field_shape.intersection(grid_shape).area
        except (TypeError, ValueError):
            continue
        if intersection_area <= 0:
            continue
        overlap_pct = min(100.0, intersection_area / field_shape.area * 100.0)
        connection.execute(
            "INSERT OR IGNORE INTO custom_field_grid_cells "
            "(field_id, grid_sample_id, overlap_area_sqm, field_overlap_pct) "
            "VALUES (?, ?, ?, ?)",
            (field_id, row["sample_id"], intersection_area * scale_area, overlap_pct),
        )


def _field_observation_counts(connection, field_id):
    row = connection.execute(
        "SELECT COUNT(DISTINCT links.grid_sample_id) AS grid_count, "
        "COUNT(observations.id) AS observation_count "
        "FROM custom_field_grid_cells links "
        "LEFT JOIN satellite_sample_observations observations "
        "ON observations.sample_id = links.grid_sample_id "
        "WHERE links.field_id = ?",
        (field_id,),
    ).fetchone()
    return {"linked_grid_count": row["grid_count"], "linked_observation_count": row["observation_count"]}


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
        field_counts = {
            row["sample_id"]: _field_observation_counts(connection, row["sample_id"])
            for row in rows
        }
        for row in rows:
            if field_counts[row["sample_id"]]["linked_grid_count"]:
                continue
            try:
                geometry = json.loads(row["boundary_json"])
                _link_field_to_existing_grids(connection, row["sample_id"], geometry)
                field_counts[row["sample_id"]] = _field_observation_counts(connection, row["sample_id"])
            except (TypeError, ValueError):
                continue
        connection.commit()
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
            **field_counts[row["sample_id"]],
        }})
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/satellite/research-fields", methods=["POST"])
@limiter.limit("10 per hour")
def api_save_research_field():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A field boundary is required."}), 400
    try:
        geometry = parse_satellite_geometry(payload)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    boundary_json = json.dumps(geometry, separators=(",", ":"), sort_keys=True)
    connection = get_db_connection()
    try:
        existing = connection.execute(
            "SELECT sample_id FROM custom_research_fields WHERE boundary_json = ? LIMIT 1",
            (boundary_json,),
        ).fetchone()
        if existing:
            field_id = existing["sample_id"]
            # Backfill links if this boundary was saved before link tracking existed.
            _link_field_to_existing_grids(connection, field_id, geometry)
            created = False
        else:
            field_id = "CUSTOM-" + uuid.uuid4().hex[:16].upper()
            connection.execute(
                "INSERT INTO custom_research_fields (sample_id, boundary_json) VALUES (?, ?)",
                (field_id, boundary_json),
            )
            _link_field_to_existing_grids(connection, field_id, geometry)
            created = True
        counts = _field_observation_counts(connection, field_id)
        connection.commit()
    except Exception:
        connection.rollback()
        app.logger.exception("Could not save farmer field and grid links")
        return jsonify({"error": "Could not save this field right now. Please try again."}), 500
    finally:
        connection.close()
    return jsonify({
        "sample_id": field_id, "created": created, **counts,
        "message": "Field saved and connected to existing satellite history.",
    }), 201 if created else 200


@app.route("/api/satellite/research-fields/<sample_id>/observations", methods=["GET"])
@limiter.limit("30 per minute")
def api_research_field_observations(sample_id):
    if len(sample_id) > 60:
        return jsonify({"error": "Choose a saved field."}), 400
    connection = get_db_connection()
    try:
        if not _known_custom_field(connection, sample_id):
            return jsonify({"error": "Saved field not found."}), 404
        counts = _field_observation_counts(connection, sample_id)
        rows = connection.execute(
            "SELECT substr(observations.acquired_at, 1, 10) AS observation_date, "
            "AVG(observations.mean_ndvi) AS mean_ndvi, "
            "AVG(observations.median_ndvi) AS median_ndvi, "
            "AVG(observations.green_pixels_pct) AS green_pixels_pct, "
            "AVG(observations.coverage_pct) AS coverage_pct, "
            "COUNT(DISTINCT links.grid_sample_id) AS grid_count, "
            "COUNT(observations.id) AS record_count "
            "FROM custom_field_grid_cells links "
            "JOIN satellite_sample_observations observations "
            "ON observations.sample_id = links.grid_sample_id "
            "WHERE links.field_id = ? "
            "GROUP BY substr(observations.acquired_at, 1, 10) "
            "ORDER BY observation_date DESC LIMIT 120",
            (sample_id,),
        ).fetchall()
        cells = connection.execute(
            "SELECT grid_sample_id, overlap_area_sqm, field_overlap_pct "
            "FROM custom_field_grid_cells WHERE field_id = ? ORDER BY field_overlap_pct DESC",
            (sample_id,),
        ).fetchall()
    finally:
        connection.close()
    return jsonify({
        "sample_id": sample_id, **counts,
        "linked_cells": [dict(row) for row in cells],
        "observations": [dict(row) for row in rows],
        "observations_truncated": counts["linked_observation_count"] > len(rows),
        "note": "Observations are from intersecting research cells; values are not copied or field-level measurements.",
    })


@app.route("/api/satellite/field-diary", methods=["GET", "POST"])
@limiter.limit("30 per minute", methods=["GET"])
@limiter.limit("10 per hour", methods=["POST"])
def api_field_diary():
    if request.method == "GET":
        sample_id = (request.args.get("sample_id") or "").strip()
        if not sample_id or len(sample_id) > 60:
            return jsonify({"error": "Choose a saved field first."}), 400
        connection = get_db_connection()
        try:
            if not (_known_custom_field(connection, sample_id) or _known_grid_cell(sample_id)):
                return jsonify({"error": "Saved field not found."}), 404
            rows = connection.execute(
                "SELECT id, event_type, event_date, crop_type, item_name, quantity, unit, "
                "sale_channel, note, submitted_at "
                "FROM field_activity_log WHERE sample_id = ? "
                "ORDER BY event_date DESC, id DESC LIMIT 100",
                (sample_id,),
            ).fetchall()
        finally:
            connection.close()
        return jsonify({"sample_id": sample_id, "activities": [dict(row) for row in rows]})

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Activity details are required."}), 400
    sample_id = payload.get("sample_id")
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 60:
        return jsonify({"error": "Save or select a field before adding an activity."}), 400
    event_type = payload.get("event_type")
    if not isinstance(event_type, str) or event_type not in FIELD_ACTIVITY_TYPES:
        return jsonify({"error": "Choose a valid field activity."}), 400
    try:
        event_date = datetime.strptime(payload.get("event_date", ""), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return jsonify({"error": "Choose the date this activity happened."}), 400
    today_in_bihar = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if not date(2000, 1, 1) <= event_date <= today_in_bihar:
        return jsonify({"error": "Activity date must be between 2000 and today."}), 400

    crop_type = payload.get("crop_type", "") or ""
    if crop_type and (not isinstance(crop_type, str) or crop_type not in CROP_TYPES):
        return jsonify({"error": "Choose a crop from the list."}), 400
    item_name = payload.get("item_name", "")
    note = payload.get("note", "")
    unit = payload.get("unit", "")
    sale_channel = payload.get("sale_channel", "")
    if not isinstance(item_name, str) or len(item_name.strip()) > 100:
        return jsonify({"error": "Item or variety must be 100 characters or fewer."}), 400
    if not isinstance(note, str) or len(note.strip()) > 300:
        return jsonify({"error": "The note must be 300 characters or fewer."}), 400
    if unit and (not isinstance(unit, str) or unit not in FIELD_ACTIVITY_UNITS):
        return jsonify({"error": "Choose a valid quantity unit."}), 400
    if sale_channel and (not isinstance(sale_channel, str) or sale_channel not in FIELD_SALE_CHANNELS):
        return jsonify({"error": "Choose a valid selling channel."}), 400

    def optional_amount(key, label, maximum):
        raw = payload.get(key)
        if raw in (None, ""):
            return None
        if isinstance(raw, bool):
            raise ValueError(f"{label} must be a number.")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{label} must be a number.") from None
        if not math.isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f"{label} must be between 0 and {maximum:g}.")
        return value

    try:
        quantity = optional_amount("quantity", "Quantity", 100_000_000)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if (quantity is None) != (not unit):
        return jsonify({"error": "Choose a unit when you enter a quantity."}), 400
    if sale_channel and event_type != "sale":
        return jsonify({"error": "Selling place can only be added to a sale activity."}), 400
    if payload.get("consent_to_research") is not True:
        return jsonify({"error": "Please review and agree to how field records are used."}), 400

    connection = get_db_connection()
    try:
        known = _known_custom_field(connection, sample_id) or _known_grid_cell(sample_id)
        if not known:
            return jsonify({"error": "Saved field not found."}), 404
        cursor = connection.execute(
            "INSERT INTO field_activity_log "
            "(sample_id, event_type, event_date, crop_type, item_name, quantity, unit, "
            "sale_channel, note, consent_to_research) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (sample_id, event_type, event_date.isoformat(), crop_type or None,
             item_name.strip(), quantity, unit, sale_channel,
             note.strip()),
        )
        connection.commit()
        activity_id = cursor.lastrowid
    finally:
        connection.close()
    return jsonify({
        "id": activity_id, "sample_id": sample_id,
        "message": "Field activity saved as a farmer-reported record for local learning.",
    }), 201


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
                "SELECT crop_type, crop_season, crop_year, sowing_month, harvest_month, sowing_date, harvest_date, "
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
    crop_season = payload.get("crop_season", "unknown")
    if not isinstance(crop_season, str) or crop_season not in CROP_SEASONS:
        return jsonify({"error": "Choose a valid crop season, or select not sure."}), 400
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

    def optional_date(key):
        raw = payload.get(key)
        if raw in (None, ""):
            return None
        try:
            parsed = datetime.strptime(raw, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a valid date.") from None
        today_in_bihar = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if not date(2000, 1, 1) <= parsed <= today_in_bihar:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be between 2000 and today.")
        return parsed.isoformat()

    try:
        sowing_date = optional_date("sowing_date")
        harvest_date = optional_date("harvest_date")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if sowing_date and harvest_date and harvest_date < sowing_date:
        return jsonify({"error": "Harvest date cannot be before sowing date."}), 400
    if sowing_date:
        sowing_month = int(sowing_date[5:7])
    if harvest_date:
        harvest_month = int(harvest_date[5:7])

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
    sale_payload = payload.get("sale_report")
    sale_report = None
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

    if sale_payload is not None:
        if not isinstance(sale_payload, dict):
            return jsonify({"error": "Sale details must be sent as an object."}), 400
        try:
            sale_date = datetime.strptime(sale_payload.get("sale_date"), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return jsonify({"error": "Enter the date you sold this crop."}), 400
        today_in_bihar = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if sale_date < date(2016, 1, 1) or sale_date > today_in_bihar:
            return jsonify({"error": "Sale date must be between 2016 and today."}), 400

        def sale_number(key, label, minimum, maximum, required=False):
            raw = sale_payload.get(key)
            if raw in (None, ""):
                if required:
                    raise ValueError(f"Enter {label} to save this sale record.")
                return None
            if isinstance(raw, bool):
                raise ValueError(f"{label.capitalize()} must be a number.")
            try:
                value = float(raw)
            except (TypeError, ValueError):
                raise ValueError(f"{label.capitalize()} must be a number.") from None
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"{label.capitalize()} must be between {minimum:g} and {maximum:g}.")
            return value

        try:
            quantity_quintal = sale_number("quantity_quintal", "quantity in quintals", 0.01, 100000, True)
            price_per_kg = sale_number("price_per_kg", "sale price per kilogram", 0, 1000, True)
            storage_cost = sale_number("storage_cost_per_quintal", "storage cost per quintal", 0, 100000)
            transport_cost = sale_number("transport_cost_per_quintal", "transport cost per quintal", 0, 100000)
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        sale_channel = sale_payload.get("sale_channel")
        if not isinstance(sale_channel, str) or sale_channel not in {"village_buyer", "mandi", "fpo", "processor", "other"}:
            return jsonify({"error": "Choose where you sold this crop."}), 400
        stored_before_sale = sale_payload.get("stored_before_sale")
        if not isinstance(stored_before_sale, str) or stored_before_sale not in {"yes", "no", "unknown"}:
            return jsonify({"error": "Choose whether the crop was stored before sale."}), 400
        market_name = sale_payload.get("market_name", "")
        if not isinstance(market_name, str) or len(market_name.strip()) > 100:
            return jsonify({"error": "Market or buyer name must be 100 characters or fewer."}), 400
        sale_report = {
            "sale_date": sale_date.isoformat(), "crop_season": crop_season,
            "quantity_quintal": quantity_quintal,
            "price_per_kg": price_per_kg, "sale_channel": sale_channel,
            "market_name": market_name.strip(), "stored_before_sale": stored_before_sale,
            "storage_cost_per_quintal": storage_cost, "transport_cost_per_quintal": transport_cost,
        }

    connection = get_db_connection()
    try:
        if geometry is None and not (_known_grid_cell(sample_id) or _known_custom_field(connection, sample_id)):
            return jsonify({"error": "That grid or saved field is not in the research map."}), 400
        if geometry is not None:
            connection.execute(
                "INSERT INTO custom_research_fields (sample_id, boundary_json) VALUES (?, ?)",
                (sample_id, json.dumps(geometry, separators=(",", ":"), sort_keys=True)),
            )
            _link_field_to_existing_grids(connection, sample_id, geometry)
        cursor = connection.execute(
            "INSERT INTO crop_observations "
            "(sample_id, crop_type, crop_season, crop_year, sowing_month, harvest_month, sowing_date, harvest_date, "
            "yield_quintal_per_hectare, irrigation, evidence_type, note, contact_phone) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sample_id, crop_type, crop_season, year, sowing_month, harvest_month, sowing_date, harvest_date, yield_value,
             irrigation, evidence_type, note.strip(), contact_phone or None),
        )
        if sale_report:
            connection.execute(
                "INSERT INTO farmer_sale_reports "
                "(sample_id, crop_type, crop_season, crop_year, sale_date, quantity_quintal, price_per_kg, "
                "sale_channel, market_name, stored_before_sale, storage_cost_per_quintal, "
                "transport_cost_per_quintal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ",
                (sample_id, crop_type, crop_season, year, sale_report["sale_date"],
                 sale_report["quantity_quintal"], sale_report["price_per_kg"],
                 sale_report["sale_channel"], sale_report["market_name"],
                 sale_report["stored_before_sale"], sale_report["storage_cost_per_quintal"],
                 sale_report["transport_cost_per_quintal"]),
            )
        connection.commit()
        observation_id = cursor.lastrowid
    finally:
        connection.close()
    return jsonify({
        "id": observation_id,
        "sample_id": sample_id,
        "status": "user_reported_unverified",
        "sale_report_saved": bool(sale_report),
        "message": (
            "Crop and sale record saved. The sale price will not appear on the public map."
            if sale_report else
            "Field details saved. Your phone number is not shown publicly."
        ),
    }), 201
