from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv

from routes.satellite_services import (
    compute_ndvi_statistics,
    find_sentinel_items,
    parse_satellite_geometry,
)

logger = logging.getLogger("pidhauli.satellite_samples")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")
SAMPLE_SCHEMA_PATH = PROJECT_ROOT / "database" / "satellite_samples.sql"
ALLOWED_DISTRICTS = {"begusarai": "Begusarai", "patna": "Patna"}
ALLOWED_CROPS = {"maize", "potato", "other", "unknown"}
SAMPLE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
MAX_SAMPLE_FIELDS = 50
MAX_SCENES_PER_FIELD = 6


def load_sample_fields(path: str | Path) -> list[dict]:
    with Path(path).open("r", encoding="utf-8") as sample_file:
        payload = json.load(sample_file)
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("Sample input must be a GeoJSON FeatureCollection")
    features = payload.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= MAX_SAMPLE_FIELDS:
        raise ValueError(f"GeoJSON must contain between 1 and {MAX_SAMPLE_FIELDS} field samples")

    samples = []
    seen_ids = set()
    for index, feature in enumerate(features, start=1):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError(f"Feature {index} is not a GeoJSON Feature")
        properties = feature.get("properties")
        geometry = feature.get("geometry")
        if not isinstance(properties, dict) or not isinstance(geometry, dict):
            raise ValueError(f"Feature {index} must include properties and geometry")
        sample_id = properties.get("sample_id")
        if not isinstance(sample_id, str) or not SAMPLE_ID_PATTERN.fullmatch(sample_id):
            raise ValueError(f"Feature {index} has an invalid sample_id")
        if sample_id.casefold() in seen_ids:
            raise ValueError(f"Duplicate sample_id: {sample_id}")
        seen_ids.add(sample_id.casefold())

        district_value = properties.get("district")
        crop_value = properties.get("crop_label")
        if not isinstance(district_value, str) or district_value.casefold() not in ALLOWED_DISTRICTS:
            raise ValueError(f"Feature {index} district must be Begusarai or Patna")
        district = ALLOWED_DISTRICTS[district_value.casefold()]
        if not isinstance(crop_value, str) or crop_value.casefold() not in ALLOWED_CROPS:
            raise ValueError(f"Feature {index} crop_label must be maize, potato, other, or unknown")
        crop_label = crop_value.casefold()

        coordinates = geometry.get("coordinates")
        if (
            geometry.get("type") != "Polygon"
            or not isinstance(coordinates, list)
            or len(coordinates) != 1
            or not isinstance(coordinates[0], list)
        ):
            raise ValueError(f"Feature {index} must be a single-ring GeoJSON Polygon")
        normalized_geometry = parse_satellite_geometry({"boundary": coordinates[0]})
        samples.append({
            "sample_id": sample_id,
            "district": district,
            "crop_label": crop_label,
            "geometry": normalized_geometry,
        })
    return samples


def _database_path(path: str | Path | None) -> Path:
    if path is not None:
        return Path(path)
    configured_data_dir = os.environ.get("DATA_DIR")
    data_dir = Path(configured_data_dir) if configured_data_dir else PROJECT_ROOT / "database"
    return data_dir / "pidhauli.db"


def collect_satellite_samples(
    input_path: str | Path,
    *,
    database_path: str | Path | None = None,
    max_items: int = 2,
) -> dict:
    if not 1 <= max_items <= MAX_SCENES_PER_FIELD:
        raise ValueError(f"max_items must be between 1 and {MAX_SCENES_PER_FIELD}")
    samples = load_sample_fields(input_path)
    db_path = _database_path(database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    summary = {
        "fields": len(samples),
        "fields_without_scenes": 0,
        "scenes_checked": 0,
        "new_observations": 0,
        "duplicates": 0,
        "rejected_scenes": 0,
        "database": str(db_path),
    }
    try:
        with SAMPLE_SCHEMA_PATH.open("r", encoding="utf-8") as schema_file:
            connection.executescript(schema_file.read())
        for sample in samples:
            boundary_json = json.dumps(
                sample["geometry"], sort_keys=True, separators=(",", ":"),
            )
            existing = connection.execute(
                "SELECT district, crop_label, boundary_json "
                "FROM satellite_sample_fields WHERE sample_id = ?",
                (sample["sample_id"],),
            ).fetchone()
            if existing and (
                existing["district"] != sample["district"]
                or existing["crop_label"] != sample["crop_label"]
                or existing["boundary_json"] != boundary_json
            ):
                raise ValueError(
                    f"Sample {sample['sample_id']} changed; use a new sample_id "
                    "to preserve its observation history"
                )
            connection.execute(
                "INSERT OR IGNORE INTO satellite_sample_fields "
                "(sample_id, district, crop_label, boundary_json) VALUES (?, ?, ?, ?)",
                (
                    sample["sample_id"],
                    sample["district"],
                    sample["crop_label"],
                    boundary_json,
                ),
            )
            connection.commit()

            items = find_sentinel_items(sample["geometry"], limit=max_items)
            if not items:
                summary["fields_without_scenes"] += 1
                continue
            for item in items:
                summary["scenes_checked"] += 1
                if not item.id or not item.datetime:
                    summary["rejected_scenes"] += 1
                    logger.warning(
                        "Skipping Sentinel-2 item without ID or acquisition time for sample %s",
                        sample["sample_id"],
                    )
                    continue
                try:
                    statistics = compute_ndvi_statistics(item, sample["geometry"])
                except ValueError as exc:
                    summary["rejected_scenes"] += 1
                    logger.warning(
                        "Skipping unusable scene %s for sample %s: %s",
                        item.id,
                        sample["sample_id"],
                        exc,
                    )
                    continue
                acquired_at = item.datetime
                if acquired_at.tzinfo is None:
                    acquired_at = acquired_at.replace(tzinfo=timezone.utc)
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO satellite_sample_observations "
                    "(sample_id, collection, item_id, acquired_at, cloud_cover_pct, "
                    "mean_ndvi, median_ndvi, green_pixels_pct, valid_pixels, field_pixels, "
                    "coverage_pct, quality) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        sample["sample_id"],
                        "sentinel-2-l2a",
                        item.id,
                        acquired_at.astimezone(timezone.utc).isoformat(),
                        item.properties.get("eo:cloud_cover"),
                        statistics["mean_ndvi"],
                        statistics["median_ndvi"],
                        statistics["green_pixels_pct"],
                        statistics["valid_pixels"],
                        statistics["field_pixels"],
                        statistics["coverage_pct"],
                        statistics["quality"],
                    ),
                )
                if cursor.rowcount:
                    summary["new_observations"] += 1
                else:
                    summary["duplicates"] += 1
            connection.commit()
    finally:
        connection.close()
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Collect and store Sentinel-2 NDVI observations for mapped field samples.",
    )
    parser.add_argument("--input", required=True, help="GeoJSON sample pack exported from the field map")
    parser.add_argument("--database", help="SQLite database path (defaults to DATA_DIR/pidhauli.db)")
    parser.add_argument(
        "--max-items",
        type=int,
        default=2,
        help=f"Latest clear scenes to inspect per field (1-{MAX_SCENES_PER_FIELD}; default: 2)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Run immediately, then repeat at the configured interval.",
    )
    parser.add_argument(
        "--interval-hours",
        type=int,
        default=24,
        help="Repeat interval when --watch is set (default: 24 hours)",
    )
    arguments = parser.parse_args(argv)
    if arguments.interval_hours < 1:
        parser.error("--interval-hours must be at least 1")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def run_collection() -> None:
        summary = collect_satellite_samples(
            arguments.input,
            database_path=arguments.database,
            max_items=arguments.max_items,
        )
        print(json.dumps(summary, indent=2), flush=True)

    if not arguments.watch:
        run_collection()
        return
    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(
        run_collection,
        "interval",
        hours=arguments.interval_hours,
        id="satellite-sample-collection",
        max_instances=1,
        coalesce=True,
    )
    run_collection()
    scheduler.start()


if __name__ == "__main__":
    main()
