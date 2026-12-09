from __future__ import annotations

from datetime import datetime, timezone

from ..database import get_calibration
from ..models import ArbitrageOpportunity, DealOutcomeLog

EMA_ALPHA = 0.18


def top_lessons(session, limit: int = 5) -> list[dict]:
    rows = session.query(DealOutcomeLog).order_by(DealOutcomeLog.created_at.desc()).limit(limit).all()
    return [{"outcome": row.outcome, "source": row.source_name, "note": row.note,
             "actual_freight_inr_per_tonne": row.actual_freight_inr_per_tonne,
             "actual_sale_price_inr_per_tonne": row.actual_sale_price_inr_per_tonne} for row in rows]


def calibration_stats(session) -> dict:
    row = get_calibration(session)
    accuracy = row.favorable_count / row.outcomes_count if row.outcomes_count else None
    sources = row.source_trust_scores or {}
    haircuts = row.portal_price_haircut_pct or {}
    return {"predicted_count": row.predicted_count, "outcomes_count": row.outcomes_count,
            "closed_count": row.closed_count,
            "favorable_count": row.favorable_count,
            "favorable_close_rate": round(accuracy, 4) if accuracy is not None else None,
            "mean_absolute_price_error_pct": round(row.mean_absolute_price_error_pct, 2),
            "freight_multipliers": row.freight_multipliers,
            "portal_price_haircut_pct": {f"source_{i+1}": value for i, value in enumerate(haircuts.values())},
            "source_trust_scores": {f"source_{i+1}": value for i, value in enumerate(sources.values())},
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "sample_size_note": "Calibration is directional and needs observed outcomes; small samples are not predictive."}


def record_outcome(session, payload: dict) -> dict:
    opportunity = session.get(ArbitrageOpportunity, payload.get("opportunity_id")) if payload.get("opportunity_id") else None
    log = DealOutcomeLog(
        opportunity_id=opportunity.id if opportunity else None,
        signal_id=payload.get("signal_id"), outcome=payload["outcome"],
        actual_sale_price_inr_per_tonne=payload.get("actual_sale_price_inr_per_tonne"),
        actual_freight_inr_per_tonne=payload.get("actual_freight_inr_per_tonne"),
        source_name=payload.get("source_name"), note=payload.get("note"),
    )
    session.add(log)
    weights = get_calibration(session)
    weights.outcomes_count += 1
    outcome = payload["outcome"]
    favorable = outcome == "closed"
    if outcome == "closed":
        weights.closed_count += 1
        weights.favorable_count += 1

    if opportunity and payload.get("actual_freight_inr_per_tonne") is not None:
        pred = max(opportunity.calculation.get("freight_inr_per_tonne", 0), 1)
        observed_ratio = max(0.5, min(3.0, payload["actual_freight_inr_per_tonne"] / pred))
        route = f"{opportunity.origin.casefold()}->{opportunity.destination.casefold()}"
        prior = float(weights.freight_multipliers.get(route, weights.freight_multipliers.get("default", 1.0)))
        weights.freight_multipliers[route] = round((1-EMA_ALPHA)*prior + EMA_ALPHA*observed_ratio, 4)

    if payload.get("source_name"):
        source = payload["source_name"]
        scores = dict(weights.source_trust_scores)
        prior = float(scores.get(source, 0.5))
        observation = 1.0 if favorable else (0.0 if outcome == "fake_price" else 0.4)
        scores[source] = round((1-EMA_ALPHA)*prior + EMA_ALPHA*observation, 4)
        weights.source_trust_scores = scores

        if outcome == "fake_price":
            haircuts = dict(weights.portal_price_haircut_pct)
            old = float(haircuts.get(source, haircuts.get("default", 0.0)))
            haircuts[source] = round(min(80.0, (1-EMA_ALPHA)*old + EMA_ALPHA*10.0), 3)
            weights.portal_price_haircut_pct = haircuts

    actual_sale = payload.get("actual_sale_price_inr_per_tonne")
    if opportunity and actual_sale is not None:
        predicted = opportunity.calculation.get("sale_price_inr_per_tonne")
        if predicted:
            error = abs(actual_sale-predicted)/max(predicted, 1)*100
            weights.mean_absolute_price_error_pct = (1-EMA_ALPHA)*weights.mean_absolute_price_error_pct + EMA_ALPHA*error
            if outcome == "fake_price":
                haircuts = dict(weights.portal_price_haircut_pct)
                src = payload.get("source_name") or "default"
                old = float(haircuts.get(src, haircuts.get("default", 0.0)))
                haircuts[src] = round(min(80.0, max(old, error)), 3)
                weights.portal_price_haircut_pct = haircuts

    if opportunity and outcome in {"fake_price", "rejected"}:
        opportunity.status = outcome
    weights.updated_at = datetime.now(timezone.utc)
    session.commit()
    return calibration_stats(session)
