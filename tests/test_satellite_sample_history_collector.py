import csv
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from rasterio.errors import RasterioIOError, WarpOperationError

from routes.satellite_sample_history_collector import (
    build_month_windows,
    collect_historical_satellite_samples,
)


def test_sample():
    return {
        "sample_id": "BEG-AUTO-HISTORY-1",
        "district": "Begusarai",
        "crop_label": "unknown",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [85.9, 25.5],
                [85.905, 25.5],
                [85.905, 25.505],
                [85.9, 25.505],
                [85.9, 25.5],
            ]],
        },
    }


class SatelliteSampleHistoryCollectorTests(unittest.TestCase):
    def test_builds_one_month_window_per_month(self):
        windows = build_month_windows(2016, 2017)

        self.assertEqual(len(windows), 24)
        self.assertEqual(windows[0]["start"].isoformat(), "2016-01-01")
        self.assertEqual(windows[3]["month"], 4)
        self.assertEqual(windows[11]["end"].isoformat(), "2017-01-01")
        self.assertEqual(windows[23]["target"].isoformat(), "2017-12-15")

    def test_historical_collection_saves_observations_and_explicit_gaps(self):
        items = [
            SimpleNamespace(
                id="zaid-scene",
                datetime=datetime(2020, 4, 10, tzinfo=timezone.utc),
                properties={"eo:cloud_cover": 8.0},
            ),
            SimpleNamespace(
                id="rabi-scene",
                datetime=datetime(2020, 12, 20, tzinfo=timezone.utc),
                properties={"eo:cloud_cover": 12.0},
            ),
        ]
        statistics = {
            "mean_ndvi": 0.4,
            "median_ndvi": 0.41,
            "green_pixels_pct": 80.0,
            "valid_pixels": 90,
            "field_pixels": 100,
            "coverage_pct": 90.0,
            "quality": "good",
        }

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "samples.db"
            history_csv = Path(directory) / "history.csv"
            search = SimpleNamespace(items=lambda: iter(items))
            catalog = SimpleNamespace(search=lambda **_kwargs: search)
            with (
                patch(
                    "routes.satellite_sample_history_collector.Client.open",
                    return_value=catalog,
                ),
                patch(
                    "routes.satellite_sample_history_collector.compute_ndvi_statistics",
                    side_effect=[
                        WarpOperationError("temporary warp failure"), statistics,
                        RasterioIOError("temporary read failure"), statistics,
                    ],
                ) as compute,
                patch("routes.satellite_sample_history_collector.time.sleep"),
            ):
                summary = collect_historical_satellite_samples(
                    [test_sample()],
                    start_year=2020,
                    end_year=2020,
                    database_path=database,
                    history_csv_path=history_csv,
                )

            connection = sqlite3.connect(database)
            try:
                stored = connection.execute(
                    "SELECT COUNT(*) FROM satellite_sample_observations"
                ).fetchone()[0]
            finally:
                connection.close()
            with history_csv.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))

        self.assertEqual(summary["windows"], 12)
        self.assertEqual(summary["new_observations"], 2)
        self.assertEqual(summary["windows_without_usable_scene"], 10)
        self.assertEqual(stored, 2)
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[3]["status"], "observed")
        self.assertEqual(rows[11]["status"], "observed")
        self.assertEqual(sum(row["status"] == "no_clear_scene" for row in rows), 10)
        self.assertEqual(compute.call_count, 4)
        self.assertEqual(summary["raster_read_retries"], 2)

    def test_resumes_after_existing_history_windows_without_rewriting_them(self):
        item = SimpleNamespace(
            id="late-scene",
            datetime=datetime(2020, 12, 20, tzinfo=timezone.utc),
            properties={"eo:cloud_cover": 12.0},
        )
        statistics = {
            "mean_ndvi": 0.4,
            "median_ndvi": 0.41,
            "green_pixels_pct": 80.0,
            "valid_pixels": 90,
            "field_pixels": 100,
            "coverage_pct": 90.0,
            "quality": "good",
        }

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "samples.db"
            history_csv = Path(directory) / "history.csv"
            with history_csv.open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.DictWriter(stream, fieldnames=[
                    "sample_id", "district", "year", "month", "window_start",
                    "window_end_exclusive", "target_date", "status", "item_id",
                    "acquired_at", "cloud_cover_pct", "mean_ndvi", "median_ndvi",
                    "green_pixels_pct", "valid_pixels", "field_pixels", "coverage_pct",
                    "quality", "error",
                ])
                writer.writeheader()
                for month in range(1, 5):
                    writer.writerow({
                        "sample_id": test_sample()["sample_id"],
                        "district": "Begusarai", "year": 2020, "month": month,
                        "status": "no_clear_scene", "item_id": "", "error": "",
                    })

            search = SimpleNamespace(items=lambda: iter([item]))
            catalog = SimpleNamespace(search=lambda **_kwargs: search)
            with (
                patch(
                    "routes.satellite_sample_history_collector.Client.open",
                    return_value=catalog,
                ),
                patch(
                    "routes.satellite_sample_history_collector.compute_ndvi_statistics",
                    return_value=statistics,
                ) as compute,
            ):
                summary = collect_historical_satellite_samples(
                    [test_sample()],
                    start_year=2020,
                    end_year=2020,
                    database_path=database,
                    history_csv_path=history_csv,
                )

            with history_csv.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))

        self.assertEqual(len(rows), 12)
        self.assertEqual([int(row["month"]) for row in rows], list(range(1, 13)))
        self.assertEqual(summary["new_observations"], 1)
        self.assertEqual(compute.call_count, 1)


if __name__ == "__main__":
    unittest.main()
