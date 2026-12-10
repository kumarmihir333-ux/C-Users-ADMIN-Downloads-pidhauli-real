from __future__ import annotations

from datetime import timezone

from sqlalchemy.orm import Session

from ..models import ArbitrageOpportunity, MarketSignal

_SIGNAL_FIELDS = (
    "signal_type", "domain", "commodity", "location", "region",
    "price_inr_per_tonne", "quantity_tonnes", "source_trust_score",
    "observed_at", "raw_excerpt", "extra_data",
)
_MATERIAL_FIELDS = (
    "signal_type", "domain", "commodity", "location", "region",
    "price_inr_per_tonne", "quantity_tonnes",
)


def _same_value(field: str, current, incoming) -> bool:
    if field != "observed_at" or current is None or incoming is None:
        return current == incoming
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if incoming.tzinfo is None:
        incoming = incoming.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc) == incoming.astimezone(timezone.utc)


def store_harvested_signals(session: Session, records: list[dict]) -> dict[str, int]:
    """Insert new source records and refresh matching cached records."""
    counts = {"new_signals": 0, "updated_signals": 0, "unchanged_signals": 0}
    seen: dict[tuple[str, str, str | None], MarketSignal] = {}
    open_opportunities: list[ArbitrageOpportunity] | None = None

    for record in records:
        key = (
            record["title"],
            record["source_name"],
            record.get("source_url"),
        )
        signal = seen.get(key)
        if signal is None:
            signal = session.query(MarketSignal).filter_by(
                title=key[0], source_name=key[1], source_url=key[2],
            ).first()
        if signal is None:
            signal = MarketSignal(**record)
            session.add(signal)
            seen[key] = signal
            counts["new_signals"] += 1
            continue

        seen[key] = signal
        materially_changed = any(
            not _same_value(field, getattr(signal, field), record.get(field))
            for field in _MATERIAL_FIELDS
        )
        changed = materially_changed or any(
            not _same_value(field, getattr(signal, field), record.get(field))
            for field in _SIGNAL_FIELDS
        )
        if not changed:
            counts["unchanged_signals"] += 1
            continue

        for field in _SIGNAL_FIELDS:
            setattr(signal, field, record.get(field))
        if materially_changed and signal.verified:
            signal.verified = False
            metadata = dict(signal.extra_data or {})
            metadata.pop("manually_verified_at", None)
            metadata.pop("verification_note", None)
            metadata["needs_review"] = True
            signal.extra_data = metadata
        if materially_changed:
            if open_opportunities is None:
                open_opportunities = session.query(ArbitrageOpportunity).filter_by(
                    status="open",
                ).all()
            for opportunity in open_opportunities:
                if signal.id in (opportunity.signal_ids or []):
                    opportunity.status = "expired"
        counts["updated_signals"] += 1

    return counts
