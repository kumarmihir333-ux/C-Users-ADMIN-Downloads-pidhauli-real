"""Small, bounded orchestration for field-aware Gemini replies."""

from __future__ import annotations

import json
import re

from app import get_db_connection


def _intent_for(question: str) -> str:
    text = question.casefold()
    if re.search(r"export|shipment|quality|traceab|market access|procure", text):
        return "export_readiness"
    if re.search(r"sell|selling|buyer|price|market|bech|बिक|मंडी", text):
        return "market_decision"
    if re.search(r"sow|sowing|plant|irrigat|fertili|manure|बीज|बुआई|सिंच|खाद", text):
        return "season_planning"
    if re.search(r"inspect|watch|next|action|what should|check", text):
        return "next_steps"
    if re.search(r"why|explain|signal|change|unusual|weather|compare", text):
        return "interpretation"
    return "field_question"


def _latest_analysis(connection, sample_id):
    row = connection.execute(
        "SELECT created_at, result_json FROM satellite_analysis_history "
        "WHERE sample_id = ? ORDER BY id DESC LIMIT 1", (sample_id,),
    ).fetchone()
    if not row:
        return None
    try:
        raw = json.loads(row["result_json"])
    except (TypeError, ValueError):
        return {"created_at": row["created_at"], "available": False}
    if not isinstance(raw, dict):
        raw = {}
    observations = raw.get("observations") if isinstance(raw, dict) else []
    return {
        "created_at": row["created_at"],
        "available": bool(raw.get("available")),
        "message": raw.get("message", ""),
        "season_summaries": [
            {
                "label": item.get("label"),
                "mean_ndvi": item.get("mean_ndvi"),
                "samples": item.get("samples"),
                "coverage_pct": item.get("coverage_pct"),
            }
            for item in raw.get("season_summaries", [])[:12]
            if isinstance(item, dict)
        ],
        "comparisons": [
            {key: item.get(key) for key in (
                "season", "previous_label", "current_label", "previous_mean_ndvi",
                "current_mean_ndvi", "change",
            )}
            for item in raw.get("comparisons", [])[:12]
            if isinstance(item, dict)
        ],
        "clear_scene_count": len(observations) if isinstance(observations, list) else 0,
        "weather_context": raw.get("weather_context"),
        "weather_error": raw.get("weather_error"),
    }


def _regional_activity_patterns(connection, sample_id):
    """Return coarse, privacy-thresholded timing counts from overlapping field records."""
    patterns = connection.execute(
        "WITH related_cells(grid_sample_id) AS ("
        "SELECT grid_sample_id FROM custom_field_grid_cells WHERE field_id = ? "
        "UNION SELECT ? WHERE EXISTS ("
        "SELECT 1 FROM satellite_sample_fields WHERE sample_id = ?)"
        "), cohort(sample_id) AS ("
        "SELECT ? UNION SELECT grid_sample_id FROM related_cells "
        "UNION SELECT field_id FROM custom_field_grid_cells "
        "WHERE grid_sample_id IN (SELECT grid_sample_id FROM related_cells)"
        ") "
        "SELECT event_type, COALESCE(crop_type, 'unspecified') AS crop_type, "
        "CAST(strftime('%m', event_date) AS INTEGER) AS month, "
        "COUNT(DISTINCT sample_id) AS field_record_count, "
        "COUNT(DISTINCT substr(event_date, 1, 4)) AS reported_year_count "
        "FROM field_activity_log WHERE sample_id IN (SELECT sample_id FROM cohort) "
        "GROUP BY event_type, COALESCE(crop_type, 'unspecified'), month "
        "HAVING COUNT(DISTINCT sample_id) >= 5 "
        "ORDER BY field_record_count DESC, event_type LIMIT 20",
        (sample_id, sample_id, sample_id, sample_id),
    ).fetchall()
    return [dict(row) for row in patterns]


def _confidence_audit(analysis, crop_reports):
    if not analysis or not analysis.get("available"):
        return {
            "label": "No saved satellite analysis",
            "reason": "There is no completed seasonal analysis for this field yet.",
        }
    coverages = [
        item.get("coverage_pct") for item in analysis.get("season_summaries", [])
        if isinstance(item.get("coverage_pct"), (int, float))
    ]
    scenes = analysis.get("clear_scene_count", 0)
    if scenes < 3 or not coverages:
        label = "Limited evidence"
        reason = "Few clear observations or no usable coverage summary is available."
    elif sum(coverages) / len(coverages) < 40:
        label = "Limited evidence"
        reason = "Average usable satellite-pixel coverage is below 40%."
    else:
        label = "Historical signal available"
        reason = "This is an evidence label, not a probability or crop diagnosis."
    return {
        "label": label,
        "reason": reason,
        "clear_scene_count": scenes,
        "average_usable_coverage_pct": round(sum(coverages) / len(coverages), 1) if coverages else None,
        "user_report_count": len(crop_reports),
    }


def prepare_field_intelligence(sample_id: str, question: str) -> dict:
    """Retrieve only saved field data and return a bounded agent plan plus evidence."""
    if not isinstance(sample_id, str) or not 1 <= len(sample_id) <= 80:
        raise ValueError("Select a saved grid or field first.")

    connection = get_db_connection()
    try:
        custom = connection.execute(
            "SELECT sample_id FROM custom_research_fields WHERE sample_id = ?", (sample_id,)
        ).fetchone()
        sampled = connection.execute(
            "SELECT sample_id, district FROM satellite_sample_fields WHERE sample_id = ?",
            (sample_id,),
        ).fetchone()
        if not custom and not sampled:
            raise LookupError("That field is not in the saved research map.")

        analysis = _latest_analysis(connection, sample_id)
        reports = connection.execute(
            "SELECT crop_type, crop_year, sowing_month, harvest_month, "
            "yield_quintal_per_hectare, irrigation, evidence_type "
            "FROM crop_observations WHERE sample_id = ? ORDER BY id DESC LIMIT 10",
            (sample_id,),
        ).fetchall()
        activities = connection.execute(
            "SELECT event_type, event_date, crop_type, item_name, quantity, unit, "
            "sale_channel, note "
            "FROM field_activity_log WHERE sample_id = ? "
            "ORDER BY event_date DESC, id DESC LIMIT 30",
            (sample_id,),
        ).fetchall()
        regional_patterns = _regional_activity_patterns(connection, sample_id)
    finally:
        connection.close()

    crop_reports = [dict(row) for row in reports]
    field_activity = [dict(row) for row in activities]
    mismatch = None
    if "-AUTO-" in sample_id:
        try:
            from routes.environmental_anomalies import _load_mismatch_collection

            feature = next((item for item in _load_mismatch_collection().get("features", [])
                            if item.get("properties", {}).get("sample_id") == sample_id), None)
            if feature:
                properties = feature.get("properties", {})
                mismatch = {
                    "matched_months": properties.get("matched_months"),
                    "low_greenness_events": properties.get("low_greenness_events"),
                    "high_greenness_events": properties.get("high_greenness_events"),
                    "low_greenness_rate": properties.get("low_greenness_rate"),
                    "events": [
                        {key: event.get(key) for key in (
                            "year", "month", "observed_ndvi", "analog_ndvi_anomaly",
                            "difference", "rain_z", "temp_z", "analog_count",
                        )}
                        for event in properties.get("events", [])[:6]
                    ],
                }
        except Exception:
            mismatch = {"available": False}

    intent = _intent_for(question)
    evidence = {
        "field_id": sample_id,
        "district": sampled["district"] if sampled else "user-drawn field",
        "latest_satellite_analysis": analysis,
        "weather_adjusted_grid_comparison": mismatch,
        "crop_reports": crop_reports,
        "farmer_reported_activity_timeline": field_activity,
        "nearby_reported_timing_patterns": regional_patterns,
        "evidence_audit": _confidence_audit(analysis, crop_reports),
    }
    return {
        "intent": intent,
        "tools_used": ["saved_field_history", "crop_reports", "evidence_quality_audit"]
        + (["farmer_activity_diary"] if field_activity else [])
        + (["nearby_field_activity_patterns"] if regional_patterns else [])
        + (["weather_analog_comparison"] if mismatch else []),
        "evidence": evidence,
    }


def field_agent_instruction(plan: dict) -> str:
    intent_guidance = {
        "export_readiness": (
            "Give an export-readiness checklist. Separate observed data from user reports. "
            "List missing verification such as actual crop identity, harvest quantity, grade, "
            "residue/food-safety evidence, aggregation, and buyer requirements. Never infer these from NDVI."
        ),
        "season_planning": (
            "Use saved sowing, irrigation, manure and fertilizer dates as farmer-reported history. "
            "If nearby timing patterns are present, describe them only as counts from distinct field IDs "
            "(not distinct farmers), never as the best or optimal window. "
            "Do not call a date perfect or infer causal yield effects from this record. Explain what this "
            "field's history shows, state evidence limits, and direct the farmer to a current local "
            "Krishi Vigyan Kendra or Agriculture Department advisory for a crop-specific action."
        ),
        "market_decision": (
            "Use farmer-reported sale dates, quantities and channels as local context only. Do not claim to "
            "know live mandi prices, current buyer demand, or a best time to sell. Nearby timing counts "
            "are not verified outcomes. Never promise a buyer "
            "or a higher price. Explain what information is missing and suggest checking current quotes, "
            "storage and transport costs, and buyer terms before deciding."
        ),
        "next_steps": (
            "Give a short, practical field-check plan. Suggest what a person should verify on the ground "
            "and what to watch in the next satellite update."
        ),
        "interpretation": (
            "Explain the saved field and weather comparison in plain language. Describe differences "
            "as signals, not causes or diagnoses."
        ),
        "field_question": "Answer the user's question using the saved field evidence where relevant.",
    }
    return (
        "You are Pidhauli Field Intelligence, a careful agricultural evidence assistant for Patna and "
        "Begusarai, Bihar. You are the synthesis agent in a bounded workflow: a field-history retriever "
        "and evidence-quality auditor have already run. Do not claim access to live imagery, markets, "
        "export buyers, or user identity. NDVI is greenness only; it does not confirm crop type, health, "
        "yield, harvest volume, or export quality. Crop reports and activity dates are farmer-reported "
        "and may be unverified. "
        "State when evidence is missing or limited. Use simple Hindi by default for farmers in Bihar, "
        "avoid technical terms, and give short everyday explanations. Match the user's language when "
        "they use another language. Never ask for passwords, API keys, or personal contact details. "
        f"Task: {intent_guidance.get(plan['intent'], intent_guidance['field_question'])}"
    )
