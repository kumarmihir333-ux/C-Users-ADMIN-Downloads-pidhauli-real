"""Collect Sentinel-2 L2A crop features directly for the saved reference field.

This one-field research utility queries Microsoft Planetary Computer directly;
it does not use Pidhauli's web job queue or database.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from routes.satellite_services import compute_field_l2a_band_statistics, find_field_l2a_items

OUTPUT = ROOT / "database" / "selected_field_l2a_observations.json"
LOG = ROOT / "database" / "selected_field_l2a_collection.log"
SAMPLE_ID = "CUSTOM-9854B23F4E974486"
GEOMETRY = {
    "type": "Polygon",
    "coordinates": [[
        [85.92251121997835, 25.5277799630852],
        [85.92247366905214, 25.527402385982622],
        [85.9230101108551, 25.527082896736964],
        [85.92326223850252, 25.527353978575846],
        [85.92251121997835, 25.5277799630852],
    ]],
}
MAX_SCENES = 120


def write_json(payload: dict) -> None:
    temporary = OUTPUT.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(OUTPUT)


def main() -> None:
    logging.basicConfig(
        filename=LOG,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    end_date = date.today()
    start_date = end_date - timedelta(days=730)
    existing = {}
    if OUTPUT.exists():
        try:
            prior = json.loads(OUTPUT.read_text(encoding="utf-8"))
            existing = {
                row["item_id"]: row
                for row in prior.get("observations", [])
                if row.get("item_id")
            }
        except (OSError, json.JSONDecodeError):
            logging.exception("Could not read prior output; refusing to overwrite it")
            raise

    payload = {
        "sample_id": SAMPLE_ID,
        "geometry": GEOMETRY,
        "source": "Microsoft Planetary Computer Sentinel-2 L2A",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "max_candidate_scenes": MAX_SCENES,
        "observations": list(existing.values()),
        "collection_status": "querying",
    }
    write_json(payload)
    logging.info("Searching field footprint for candidate L2A dates")
    items = find_field_l2a_items(
        GEOMETRY, start_date.isoformat(), end_date.isoformat(), limit=MAX_SCENES
    )
    payload["candidate_count"] = len(items)
    payload["collection_status"] = "processing"
    write_json(payload)
    logging.info("Catalog returned %d candidate scenes", len(items))

    already_available = sum(1 for item in items if item.id in existing)
    candidates = [item for item in items if item.id not in existing]
    processed = already_available
    skipped = 0

    def extract(item):
        acquired_at = item.datetime.isoformat() if item.datetime else None
        if not acquired_at:
            return item.id, None, "MissingAcquisitionTime"
        try:
            result = None
            for attempt in range(2):
                try:
                    result = compute_field_l2a_band_statistics(item, GEOMETRY)
                    break
                except Exception:
                    if attempt:
                        raise
                    time.sleep(1)
            observation = {
                "item_id": item.id,
                "acquired_at": acquired_at,
                "cloud_cover_pct": item.properties.get("eo:cloud_cover"),
                "collection": "sentinel-2-l2a",
                "band_statistics": result,
            }
            return item.id, observation, None
        except Exception as error:
            return item.id, None, type(error).__name__

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="field-l2a") as executor:
        futures = [executor.submit(extract, item) for item in candidates]
        for future in as_completed(futures):
            item_id, observation, error_type = future.result()
            processed += 1
            if observation:
                existing[item_id] = observation
            else:
                skipped += 1
                logging.warning(
                    "Skipped scene %s; sanitized error type=%s", item_id, error_type
                )
            payload["observations"] = sorted(
                existing.values(), key=lambda row: row["acquired_at"]
            )
            payload["scenes_processed"] = processed
            payload["scenes_saved"] = len(existing)
            payload["scenes_skipped"] = skipped
            payload["collection_status"] = "processing"
            write_json(payload)
            if processed % 5 == 0 or processed == len(items):
                logging.info(
                    "Progress: %d/%d candidates; %d unique field observations available",
                    processed, len(items), len(existing),
                )

    payload["observations"] = sorted(existing.values(), key=lambda row: row["acquired_at"])
    payload["scenes_processed"] = processed
    payload["scenes_saved"] = len(existing)
    payload["scenes_skipped"] = skipped
    payload["collection_status"] = "complete"
    write_json(payload)
    logging.info(
        "Collection complete: %d candidates, %d unique observations, %d skipped",
        processed, len(existing), skipped,
    )
    print(
        f"Complete: {processed}/{len(items)} candidates processed; "
        f"{len(existing)} unique observations saved; {skipped} scenes skipped."
    )


if __name__ == "__main__":
    main()
