import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from routes.satellite_weather_history_collector import (
    aggregate_daily_weather,
    collect_weather_history,
    month_windows,
)


def sample_field():
    return {
        "sample_id": "BEG-AUTO-WEATHER-1",
        "district": "Begusarai",
        "crop_label": "unknown",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [85.9, 25.5], [85.905, 25.5], [85.905, 25.505],
                [85.9, 25.505], [85.9, 25.5],
            ]],
        },
    }


class FakeResponse:
    status_code = 200

    def json(self):
        return {
            "daily": {
                "time": ["2020-01-01", "2020-01-02", "2020-02-01"],
                "precipitation_sum": [2.0, 3.0, 1.0],
                "temperature_2m_mean": [10.0, 12.0, 14.0],
                "temperature_2m_min": [5.0, 6.0, 8.0],
                "temperature_2m_max": [15.0, 18.0, 20.0],
            }
        }


class FakeSession:
    def __init__(self):
        self.calls = 0

    def get(self, *_args, **_kwargs):
        self.calls += 1
        return FakeResponse()


class SatelliteWeatherHistoryCollectorTests(unittest.TestCase):
    def test_month_windows_cover_each_calendar_month(self):
        windows = month_windows(2020, 2020)
        self.assertEqual(len(windows), 12)
        self.assertEqual(windows[0]["start"].isoformat(), "2020-01-01")
        self.assertEqual(windows[-1]["end"].isoformat(), "2021-01-01")

    def test_aggregates_daily_rain_and_temperature_by_month(self):
        january = aggregate_daily_weather(
            FakeResponse().json(), sample=sample_field(), year=2020, month=1,
        )
        self.assertEqual(january["precipitation_total_mm"], 5.0)
        self.assertEqual(january["temperature_mean_c"], 11.0)
        self.assertEqual(january["temperature_min_c"], 5.0)
        self.assertEqual(january["temperature_max_c"], 18.0)
        self.assertEqual(january["observed_days"], 2)

    def test_collection_persists_months_and_skips_saved_months_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "weather.db"
            history_csv = Path(directory) / "weather.csv"
            first_session = FakeSession()
            summary = collect_weather_history(
                [sample_field()], start_year=2020, end_year=2020,
                database_path=database, history_csv_path=history_csv,
                session=first_session,
            )
            with history_csv.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            connection = sqlite3.connect(database)
            try:
                saved = connection.execute(
                    "SELECT COUNT(*) FROM satellite_sample_weather_monthly"
                ).fetchone()[0]
            finally:
                connection.close()

            second_session = FakeSession()
            resumed = collect_weather_history(
                [sample_field()], start_year=2020, end_year=2020,
                database_path=database, history_csv_path=history_csv,
                session=second_session,
            )

        self.assertEqual(summary["new_months"], 12)
        self.assertEqual(len(rows), 12)
        self.assertEqual(saved, 12)
        self.assertEqual(first_session.calls, 1)
        self.assertEqual(resumed["already_saved_months"], 12)
        self.assertEqual(second_session.calls, 0)


if __name__ == "__main__":
    unittest.main()
