from __future__ import annotations

import argparse
import csv
import json
import logging
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pystac_client import Client
from rasterio.errors import RasterioError

from routes.satellite_sample_collector import (
    MAX_AUTO_GRID_SAMPLES,
    SAMPLE_SCHEMA_PATH,
    _database_path,
    export_satellite_observations_csv,
    export_satellite_samples_geojson,
    load_sample_fields,
)
from routes.satellite_services import (
    PLANETARY_COMPUTER_STAC_URL,
    compute_ndvi_statistics,
)

logger = logging.getLogger("pidhauli.satellite_sample_history")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

FIRST_YEAR = 2016
MAX_SCENES_PER_SEARCH = 1500
SCENE_CLOUD_LIMIT_PCT = 40
MAX_CANDIDATES_PER_WINDOW = 3
MAX_RASTER_READ_ATTEMPTS = 2
RASTER_READ_RETRY_DELAY_SECONDS = 1
HISTORY_CSV_COLUMNS = [
    "sample_id", "district", "year", "month", "window_start",
    "window_end_exclusive", "target_date", "status", "item_id", "acquired_at",
    "cloud_cover_pct", "mean_ndvi", "median_ndvi", "green_pixels_pct",
    "valid_pixels", "field_pixels", "coverage_pct", "quality", "error",
]


def build_month_windows(start_year: int, end_year: int) -> list[dict]:
    if start_year < 2015:
        raise ValueError("Sentinel-2 historical collection starts in 2015")
    if end_year < start_year:
        raise ValueError("end_year must be greater than or equal to start_year")
    if end_year > datetime.now(timezone.utc).year:
        raise ValueError("end_year cannot be in the future")

    windows = []
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            start = date(year, month, 1)
            end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
            windows.append({
                "year": year,
                "month": month,
                "start": start,
                "end": end,
                "target": date(year, month, 15),
            })
    return windows


def _scene_candidates(items: list, window: dict) -> list:
    candidates = [
        item for item in items
        if item.datetime is not None
        and window["start"] <= item.datetime.date() < window["end"]
    ]
    return sorted(
        candidates,
        key=lambda item: (
            abs((item.datetime.date() - window["target"]).days),
            (
                item.properties.get("eo:cloud_cover")
                if item.properties.get("eo:cloud_cover") is not None
                else 100
            ),
        ),
    )


def _insert_sample(connection: sqlite3.Connection, sample: dict) -> None:
    geometry_json = json.dumps(sample["geometry"], sort_keys=True, separators=(",", ":"))
    existing = connection.execute(
        "SELECT district, crop_label, boundary_json "
        "FROM satellite_sample_fields WHERE sample_id = ?",
        (sample["sample_id"],),
    ).fetchone()
    if existing and (
        existing["district"] != sample["district"]
        or existing["crop_label"] != sample["crop_label"]
        or existing["boundary_json"] != geometry_json
    ):
        raise ValueError(
            f"Sample {sample['sample_id']} changed; use a new sample_id "
            "to preserve its observation history"
        )
    connection.execute(
        "INSERT OR IGNORE INTO satellite_sample_fields "
        "(sample_id, district, crop_label, boundary_json) VALUES (?, ?, ?, ?)",
        (sample["sample_id"], sample["district"], sample["crop_label"], geometry_json),
    )
    connection.commit()


def _existing_observation(connection: sqlite3.Connection, sample_id: str, item_id: str):
    return connection.execute(
        "SELECT mean_ndvi, median_ndvi, green_pixels_pct, valid_pixels, field_pixels, "
        "coverage_pct, quality FROM satellite_sample_observations "
        "WHERE sample_id = ? AND item_id = ?",
        (sample_id, item_id),
    ).fetchone()


def collect_historical_satellite_samples(
    samples: list[dict],
    *,
    start_year: int = FIRST_YEAR,
    end_year: int = 2025,
    database_path: str | Path | None = None,
    history_csv_path: str | Path | None = None,
) -> dict:
    windows = build_month_windows(start_year, end_year)
    if not samples:
        raise ValueError("At least one sample field is required")

    db_path = _database_path(database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    summary = {
        "fields": len(samples),
        "months_per_field": len(windows),
        "windows": len(samples) * len(windows),
        "new_observations": 0,
        "already_saved_observations": 0,
        "unusable_candidates": 0,
        "raster_read_retries": 0,
        "windows_without_usable_scene": 0,
        "period_start": windows[0]["start"].isoformat(),
        "period_end_exclusive": windows[-1]["end"].isoformat(),
        "database": str(db_path),
    }

    history_output = Path(history_csv_path) if history_csv_path is not None else None
    history_file = None
    history_writer = None
    completed_windows: set[tuple[str, int, int]] = set()
    try:
        with SAMPLE_SCHEMA_PATH.open("r", encoding="utf-8") as schema_file:
            connection.executescript(schema_file.read())
        if history_output is not None:
            history_output.parent.mkdir(parents=True, exist_ok=True)
            if history_output.exists() and history_output.stat().st_size:
                with history_output.open("r", newline="", encoding="utf-8-sig") as existing_file:
                    for row in csv.DictReader(existing_file):
                        try:
                            completed_windows.add((
                                row["sample_id"], int(row["year"]), int(row["month"]),
                            ))
                        except (KeyError, TypeError, ValueError):
                            continue
            history_file = history_output.open("a", newline="", encoding="utf-8-sig")
            history_writer = csv.DictWriter(history_file, fieldnames=HISTORY_CSV_COLUMNS)
            if history_file.tell() == 0:
                history_writer.writeheader()

        catalog = Client.open(PLANETARY_COMPUTER_STAC_URL, timeout=30)
        query_start = windows[0]["start"]
        query_end = windows[-1]["end"]
        for field_index, sample in enumerate(samples, start=1):
            sample_windows = {
                (sample["sample_id"], window["year"], window["month"])
                for window in windows
            }
            if sample_windows.issubset(completed_windows):
                logger.info(
                    "Skipping completed historical sample %s/%s (%s)",
                    field_index,
                    len(samples),
                    sample["sample_id"],
                )
                continue
            _insert_sample(connection, sample)
            search = catalog.search(
                collections=["sentinel-2-l2a"],
                intersects=sample["geometry"],
                datetime=(
                    f"{query_start.isoformat()}T00:00:00Z/"
                    f"{query_end.isoformat()}T00:00:00Z"
                ),
                query={"eo:cloud_cover": {"lt": SCENE_CLOUD_LIMIT_PCT}},
                max_items=MAX_SCENES_PER_SEARCH,
            )
            items = list(search.items())
            logger.info(
                "Historical search %s/%s %s: %s clear-scene candidates",
                field_index,
                len(samples),
                sample["sample_id"],
                len(items),
            )

            for window in windows:
                window_key = (sample["sample_id"], window["year"], window["month"])
                if window_key in completed_windows:
                    continue
                candidates = _scene_candidates(items, window)
                observation = None
                attempted_errors = []
                for item in candidates[:MAX_CANDIDATES_PER_WINDOW]:
                    saved = _existing_observation(connection, sample["sample_id"], item.id)
                    if saved:
                        statistics = dict(saved)
                        summary["already_saved_observations"] += 1
                    else:
                        statistics = None
                        for attempt in range(MAX_RASTER_READ_ATTEMPTS):
                            try:
                                statistics = compute_ndvi_statistics(item, sample["geometry"])
                                break
                            except RasterioError:
                                if attempt + 1 < MAX_RASTER_READ_ATTEMPTS:
                                    summary["raster_read_retries"] += 1
                                    logger.warning(
                                        "Raster read/warp failed for scene %s, sample %s; retrying",
                                        item.id,
                                        sample["sample_id"],
                                    )
                                    time.sleep(RASTER_READ_RETRY_DELAY_SECONDS)
                                else:
                                    summary["unusable_candidates"] += 1
                                    attempted_errors.append("raster_read_failed_after_retry")
                            except ValueError as exc:
                                summary["unusable_candidates"] += 1
                                attempted_errors.append(str(exc))
                                break
                        if statistics is None:
                            continue

                        acquired_at = item.datetime
                        if acquired_at.tzinfo is None:
                            acquired_at = acquired_at.replace(tzinfo=timezone.utc)
                        connection.execute(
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
                        connection.commit()
                        summary["new_observations"] += 1

                    observation = {
                        "sample_id": sample["sample_id"],
                        "district": sample["district"],
                        "year": window["year"],
                        "month": window["month"],
                        "window_start": window["start"].isoformat(),
                        "window_end_exclusive": window["end"].isoformat(),
                        "target_date": window["target"].isoformat(),
                        "status": "observed",
                        "item_id": item.id,
                        "acquired_at": item.datetime.isoformat(),
                        "cloud_cover_pct": item.properties.get("eo:cloud_cover"),
                        **statistics,
                        "error": "",
                    }
                    break

                if observation is None:
                    summary["windows_without_usable_scene"] += 1
                    observation = {
                        "sample_id": sample["sample_id"],
                        "district": sample["district"],
                        "year": window["year"],
                        "month": window["month"],
                        "window_start": window["start"].isoformat(),
                        "window_end_exclusive": window["end"].isoformat(),
                        "target_date": window["target"].isoformat(),
                        "status": "no_clear_scene" if not candidates else "no_usable_scene",
                        "item_id": "",
                        "acquired_at": "",
                        "cloud_cover_pct": "",
                        "mean_ndvi": "",
                        "median_ndvi": "",
                        "green_pixels_pct": "",
                        "valid_pixels": "",
                        "field_pixels": "",
                        "coverage_pct": "",
                        "quality": "",
                        "error": " | ".join(attempted_errors),
                    }
                if history_writer is not None:
                    history_writer.writerow(observation)
                    completed_windows.add(window_key)
            if history_file is not None:
                history_file.flush()
            logger.info(
                "Finished historical sample %s/%s (%s)",
                field_index,
                len(samples),
                sample["sample_id"],
            )
        connection.commit()
    finally:
        connection.close()
        if history_file is not None:
            history_file.close()
    if history_output is not None:
        summary["history_csv"] = str(history_output)

    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Collect historical monthly Sentinel-2 NDVI for saved district grid cells.",
    )
    parser.add_argument(
        "--samples",
        default=str(PROJECT_ROOT / "database" / "satellite_sample_cells.geojson"),
        help="GeoJSON sample pack; defaults to the saved Begusarai–Patna grid",
    )
    parser.add_argument("--start-year", type=int, default=FIRST_YEAR)
    parser.add_argument("--end-year", type=int, default=2025)
    parser.add_argument("--database", help="SQLite database path (defaults to DATA_DIR/pidhauli.db)")
    parser.add_argument("--history-csv", help="CSV path for every season window, including gaps")
    parser.add_argument("--csv-output", help="Observation CSV export path")
    parser.add_argument("--geojson-output", help="Sample-cell GeoJSON export path")
    arguments = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    samples = load_sample_fields(
        arguments.samples,
        max_samples=MAX_AUTO_GRID_SAMPLES,
    )
    database_path = _database_path(arguments.database)
    history_csv = arguments.history_csv or (
        database_path.parent
        / f"satellite_sample_history_{arguments.start_year}_{arguments.end_year}.csv"
    )
    summary = collect_historical_satellite_samples(
        samples,
        start_year=arguments.start_year,
        end_year=arguments.end_year,
        database_path=database_path,
        history_csv_path=history_csv,
    )
    csv_output = arguments.csv_output or (
        database_path.parent / "satellite_sample_observations.csv"
    )
    geojson_output = arguments.geojson_output or (
        database_path.parent / "satellite_sample_cells.geojson"
    )
    summary["csv_export"] = str(export_satellite_observations_csv(
        csv_output,
        database_path=database_path,
    ))
    summary["geojson_export"] = str(export_satellite_samples_geojson(
        geojson_output,
        database_path=database_path,
    ))
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
