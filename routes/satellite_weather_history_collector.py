"""Collect monthly rainfall and temperature for the saved satellite grid."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sqlite3
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from routes.satellite_sample_collector import (
    MAX_AUTO_GRID_SAMPLES,
    SAMPLE_SCHEMA_PATH,
    _database_path,
    load_sample_fields,
)
from routes.satellite_sample_history_collector import _insert_sample

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")
logger = logging.getLogger("pidhauli.satellite_weather_history")

ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"
WEATHER_SOURCE = "Open-Meteo Historical Weather API"
# ERA5 provides both precipitation and near-surface temperature consistently.
# ERA5-Land is finer, but its archive does not provide precipitation directly.
WEATHER_MODEL = "ERA5 (0.25 degree)"
FIRST_YEAR = 2016
LAST_YEAR = 2025
REQUEST_TIMEOUT_SECONDS = 60
MAX_REQUEST_ATTEMPTS = 5
RETRY_DELAY_SECONDS = 15
MAX_LOCATIONS_PER_REQUEST = 10

CSV_COLUMNS = [
    "sample_id", "district", "year", "month", "window_start",
    "window_end_exclusive", "precipitation_total_mm", "temperature_mean_c",
    "temperature_min_c", "temperature_max_c", "observed_days", "source",
    "model", "collected_at_utc",
]


def month_windows(start_year: int, end_year: int) -> list[dict]:
    if start_year < 1940:
        raise ValueError("start_year must be 1940 or later")
    if end_year < start_year:
        raise ValueError("end_year must be greater than or equal to start_year")
    windows = []
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            start = date(year, month, 1)
            end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
            windows.append({"year": year, "month": month, "start": start, "end": end})
    return windows


def aggregate_daily_weather(payload: dict, *, sample: dict, year: int, month: int) -> dict:
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        raise ValueError("Weather response is missing daily data")
    days = daily.get("time", [])
    rain = daily.get("precipitation_sum", [])
    means = daily.get("temperature_2m_mean", [])
    minimums = daily.get("temperature_2m_min", [])
    maximums = daily.get("temperature_2m_max", [])
    buckets: dict[tuple[int, int], list[tuple]] = defaultdict(list)
    for day, precipitation, mean_temp, min_temp, max_temp in zip(
        days, rain, means, minimums, maximums,
    ):
        parsed = date.fromisoformat(day)
        if precipitation is None and mean_temp is None and min_temp is None and max_temp is None:
            continue
        buckets[(parsed.year, parsed.month)].append(
            (precipitation, mean_temp, min_temp, max_temp)
        )

    observations = buckets.get((year, month), [])
    precipitation_values = [row[0] for row in observations if row[0] is not None]
    mean_values = [row[1] for row in observations if row[1] is not None]
    min_values = [row[2] for row in observations if row[2] is not None]
    max_values = [row[3] for row in observations if row[3] is not None]
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return {
        "sample_id": sample["sample_id"],
        "district": sample["district"],
        "year": year,
        "month": month,
        "window_start": start.isoformat(),
        "window_end_exclusive": end.isoformat(),
        "precipitation_total_mm": round(sum(precipitation_values), 2) if precipitation_values else None,
        "temperature_mean_c": round(sum(mean_values) / len(mean_values), 2) if mean_values else None,
        "temperature_min_c": round(min(min_values), 2) if min_values else None,
        "temperature_max_c": round(max(max_values), 2) if max_values else None,
        "observed_days": len(set(
            date.fromisoformat(day).isoformat()
            for day in daily.get("time", [])
            if date.fromisoformat(day).year == year and date.fromisoformat(day).month == month
        )),
        "source": WEATHER_SOURCE,
        "model": WEATHER_MODEL,
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _request_daily_weather(
    session: requests.Session,
    locations: list[tuple[float, float]],
    start_year: int,
    end_year: int,
) -> dict[tuple[float, float], dict]:
    if not locations:
        return {}
    params = {
        "latitude": ",".join(str(point[0]) for point in locations),
        "longitude": ",".join(str(point[1]) for point in locations),
        "start_date": f"{start_year}-01-01",
        "end_date": f"{end_year}-12-31",
        "daily": "precipitation_sum,temperature_2m_mean,temperature_2m_min,temperature_2m_max",
        "timezone": "Asia/Kolkata",
        "models": "era5",
        "cell_selection": "nearest",
    }
    for attempt in range(MAX_REQUEST_ATTEMPTS):
        try:
            response = session.get(ARCHIVE_API_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < MAX_REQUEST_ATTEMPTS:
                    retry_after = getattr(response, "headers", {}).get("Retry-After")
                    try:
                        delay = max(float(retry_after), RETRY_DELAY_SECONDS * (2 ** attempt))
                    except (TypeError, ValueError):
                        delay = RETRY_DELAY_SECONDS * (2 ** attempt)
                    time.sleep(min(delay, 120))
                    continue
            if response.status_code != 200:
                raise RuntimeError(f"Weather archive returned HTTP {response.status_code}")
            payload = response.json()
            if isinstance(payload, dict) and len(locations) == 1:
                payloads = [payload]
            elif isinstance(payload, list) and len(payload) == len(locations):
                payloads = payload
            else:
                raise RuntimeError("Weather archive returned an invalid response")
            return {point: item for point, item in zip(locations, payloads)}
        except requests.RequestException as exc:
            if attempt + 1 >= MAX_REQUEST_ATTEMPTS:
                raise RuntimeError(f"Weather archive request failed ({type(exc).__name__})") from None
            time.sleep(min(RETRY_DELAY_SECONDS * (2 ** attempt), 120))
    raise RuntimeError("Weather archive request failed after retries")


def collect_weather_history(
    samples: list[dict],
    *,
    start_year: int = FIRST_YEAR,
    end_year: int = LAST_YEAR,
    database_path: str | Path | None = None,
    history_csv_path: str | Path | None = None,
    session: requests.Session | None = None,
) -> dict:
    windows = month_windows(start_year, end_year)
    if not samples:
        raise ValueError("At least one sample field is required")
    db_path = _database_path(database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path = Path(history_csv_path) if history_csv_path else db_path.parent / (
        f"satellite_sample_weather_history_{start_year}_{end_year}.csv"
    )
    connection = sqlite3.connect(db_path, timeout=60)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 60000")
    connection.execute("PRAGMA foreign_keys = ON")
    with SAMPLE_SCHEMA_PATH.open("r", encoding="utf-8") as schema_file:
        connection.executescript(schema_file.read())
    connection.execute("""
        CREATE TABLE IF NOT EXISTS satellite_sample_weather_monthly (
            sample_id TEXT NOT NULL,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
            precipitation_total_mm REAL,
            temperature_mean_c REAL,
            temperature_min_c REAL,
            temperature_max_c REAL,
            observed_days INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL,
            model TEXT NOT NULL,
            collected_at_utc TEXT NOT NULL,
            PRIMARY KEY (sample_id, year, month),
            FOREIGN KEY (sample_id) REFERENCES satellite_sample_fields(sample_id)
        )
    """)
    connection.commit()

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_exists = csv_path.exists() and csv_path.stat().st_size > 0
    csv_encoding = "utf-8" if csv_exists else "utf-8-sig"
    csv_file = csv_path.open("a", newline="", encoding=csv_encoding)
    writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
    if not csv_exists:
        writer.writeheader()
        csv_file.flush()

    client = session or requests.Session()
    weather_cache: dict[tuple[float, float], dict] = {}
    summary = {
        "fields": len(samples),
        "months_per_field": len(windows),
        "target_windows": len(samples) * len(windows),
        "already_saved_months": 0,
        "new_months": 0,
        "new_observations": 0,
        "database": str(db_path),
        "history_csv": str(csv_path),
        "source": WEATHER_SOURCE,
        "model": WEATHER_MODEL,
    }
    try:
        sample_grid_points: dict[str, tuple[float, float]] = {}
        missing_sample_ids: set[str] = set()
        for sample in samples:
            _insert_sample(connection, sample)
            points = sample["geometry"]["coordinates"][0][:-1]
            latitude = sum(point[1] for point in points) / len(points)
            longitude = sum(point[0] for point in points) / len(points)
            sample_grid_points[sample["sample_id"]] = (
                round(latitude * 4) / 4,
                round(longitude * 4) / 4,
            )
            saved_months = {
                (row["year"], row["month"])
                for row in connection.execute(
                    "SELECT year, month FROM satellite_sample_weather_monthly WHERE sample_id = ? ",
                    (sample["sample_id"],),
                )
            }
            summary["already_saved_months"] += len(saved_months)
            if len(saved_months) < len(windows):
                missing_sample_ids.add(sample["sample_id"])

        needed_grid_points = sorted({
            sample_grid_points[sample_id] for sample_id in missing_sample_ids
        })
        for offset in range(0, len(needed_grid_points), MAX_LOCATIONS_PER_REQUEST):
            batch = needed_grid_points[offset:offset + MAX_LOCATIONS_PER_REQUEST]
            weather_cache.update(
                _request_daily_weather(client, batch, start_year, end_year)
            )
            logger.info(
                "Fetched ERA5 weather grid batch %s/%s",
                offset // MAX_LOCATIONS_PER_REQUEST + 1,
                (len(needed_grid_points) + MAX_LOCATIONS_PER_REQUEST - 1)
                // MAX_LOCATIONS_PER_REQUEST,
            )

        for field_index, sample in enumerate(samples, start=1):
            saved_months = {
                (row["year"], row["month"])
                for row in connection.execute(
                    "SELECT year, month FROM satellite_sample_weather_monthly WHERE sample_id = ? ",
                    (sample["sample_id"],),
                )
            }
            missing_windows = [
                window for window in windows
                if (window["year"], window["month"]) not in saved_months
            ]
            if not missing_windows:
                logger.info("Skipping completed weather sample %s/%s", field_index, len(samples))
                continue
            grid_point = sample_grid_points[sample["sample_id"]]
            payload = weather_cache[grid_point]
            for window in missing_windows:
                row = aggregate_daily_weather(
                    payload,
                    sample=sample,
                    year=window["year"],
                    month=window["month"],
                )
                connection.execute(
                    "INSERT OR IGNORE INTO satellite_sample_weather_monthly "
                    "(sample_id, year, month, precipitation_total_mm, temperature_mean_c, "
                    "temperature_min_c, temperature_max_c, observed_days, source, model, "
                    "collected_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    tuple(row[key] for key in (
                        "sample_id", "year", "month", "precipitation_total_mm",
                        "temperature_mean_c", "temperature_min_c", "temperature_max_c",
                        "observed_days", "source", "model", "collected_at_utc",
                    )),
                )
                connection.commit()
                writer.writerow(row)
                csv_file.flush()
                summary["new_months"] += 1
                summary["new_observations"] += int(row["precipitation_total_mm"] is not None or row["temperature_mean_c"] is not None)
            logger.info("Finished weather sample %s/%s", field_index, len(samples))
    finally:
        connection.close()
        csv_file.close()
        if session is None:
            client.close()
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Collect monthly ERA5-Land rainfall and temperature for satellite grid cells."
    )
    parser.add_argument("--samples", default=str(PROJECT_ROOT / "database" / "satellite_sample_cells.geojson"))
    parser.add_argument("--start-year", type=int, default=FIRST_YEAR)
    parser.add_argument("--end-year", type=int, default=LAST_YEAR)
    parser.add_argument("--database", help="SQLite database path")
    parser.add_argument("--history-csv", help="Monthly weather CSV output path")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    samples = load_sample_fields(args.samples, max_samples=MAX_AUTO_GRID_SAMPLES)
    summary = collect_weather_history(
        samples,
        start_year=args.start_year,
        end_year=args.end_year,
        database_path=args.database,
        history_csv_path=args.history_csv,
    )
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
