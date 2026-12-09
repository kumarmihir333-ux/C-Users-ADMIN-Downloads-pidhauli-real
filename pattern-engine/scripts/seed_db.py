from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path


ENGINE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE_DIR))

from app.config import get_settings  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.models import HistoricalEvent  # noqa: E402
from app.schemas import HistoricalEventCreate  # noqa: E402
from app.services.abstraction import embed_fingerprint  # noqa: E402
from app.services.timeseries import build_signature  # noqa: E402


logger = logging.getLogger("pattern_engine.seed")


def seed_database(*, update_existing: bool = False) -> tuple[int, int]:
    source_path = ENGINE_DIR / "seed_data" / "global_events.json"
    records = json.loads(source_path.read_text(encoding="utf-8"))
    settings = get_settings()
    init_db()
    inserted = 0
    skipped = 0

    with SessionLocal() as session:
        for raw_record in records:
            record = dict(raw_record)
            provenance_note = record.pop("time_series_note", None)
            payload = HistoricalEventCreate.model_validate(record)
            existing = (
                session.query(HistoricalEvent)
                .filter_by(title=payload.title, year=payload.year, region=payload.region)
                .one_or_none()
            )
            if existing is not None and not update_existing:
                skipped += 1
                continue

            fingerprint = payload.structural_fingerprint
            if fingerprint is None:
                raise ValueError(f"Seed event {payload.title!r} lacks a fingerprint")
            signature = build_signature(
                payload.time_series_values or [],
                source="illustrative_proxy",
            )
            if provenance_note:
                signature["provenance_note"] = provenance_note
            embedding = embed_fingerprint(fingerprint, query=False)
            values = {
                "title": payload.title,
                "region": payload.region,
                "year": payload.year,
                "domain": payload.domain,
                "description": payload.description,
                "structural_summary": fingerprint.structural_narrative,
                "structural_fingerprint": fingerprint.model_dump(mode="json"),
                "time_series_signature": signature,
                "outcome_timeline": payload.outcome_timeline.model_dump(mode="json"),
                "embedding": embedding,
                "source_url": str(payload.source_url) if payload.source_url else None,
            }
            if existing is not None:
                for key, value in values.items():
                    setattr(existing, key, value)
            else:
                session.add(HistoricalEvent(**values))
                inserted += 1
            session.commit()
            logger.info("Indexed %s (%s)", payload.title, settings.gemini_embedding_model)

    return inserted, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description="Embed and load the historical seed events.")
    parser.add_argument(
        "--update-existing",
        action="store_true",
        help="Re-abstract embeddings and replace records already present in the database.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level.upper())
    inserted, skipped = seed_database(update_existing=args.update_existing)
    print(f"Seed complete: {inserted} inserted, {skipped} already present.")


if __name__ == "__main__":
    main()
