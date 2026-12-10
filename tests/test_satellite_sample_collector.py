import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from routes.satellite_sample_collector import (
    collect_satellite_samples,
    load_sample_fields,
)


def sample_feature(sample_id="BEG-MAI-TEST-1", district="Begusarai", crop_label="maize"):
    return {
        "type": "Feature",
        "id": sample_id,
        "properties": {
            "sample_id": sample_id,
            "district": district,
            "crop_label": crop_label,
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [85.9000, 25.5000],
                [85.9020, 25.5000],
                [85.9020, 25.5020],
                [85.9000, 25.5020],
                [85.9000, 25.5000],
            ]],
        },
    }


class SatelliteSampleCollectorTests(unittest.TestCase):
    def write_sample_pack(self, path, features):
        path.write_text(
            json.dumps({"type": "FeatureCollection", "features": features}),
            encoding="utf-8",
        )

    def test_geojson_validation_limits_samples_to_supported_districts_and_polygons(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.geojson"
            self.write_sample_pack(path, [sample_feature(district="Other district")])

            with self.assertRaisesRegex(ValueError, "district must be Begusarai or Patna"):
                load_sample_fields(path)

            self.write_sample_pack(path, [sample_feature()])
            samples = load_sample_fields(path)

        self.assertEqual(samples[0]["district"], "Begusarai")
        self.assertEqual(samples[0]["crop_label"], "maize")
        self.assertEqual(samples[0]["geometry"]["type"], "Polygon")

    def test_repeat_collection_deduplicates_scene_observations(self):
        scene = SimpleNamespace(
            id="sentinel-scene-1",
            datetime=datetime(2026, 12, 9, 10, tzinfo=timezone.utc),
            properties={"eo:cloud_cover": 8.5},
        )
        statistics = {
            "mean_ndvi": 0.41,
            "median_ndvi": 0.42,
            "green_pixels_pct": 75.0,
            "valid_pixels": 90,
            "field_pixels": 100,
            "coverage_pct": 90.0,
            "quality": "good",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.geojson"
            database = Path(directory) / "pidhauli.db"
            self.write_sample_pack(path, [sample_feature()])
            with (
                patch(
                    "routes.satellite_sample_collector.find_sentinel_items",
                    return_value=[scene],
                ) as find_items,
                patch(
                    "routes.satellite_sample_collector.compute_ndvi_statistics",
                    return_value=statistics,
                ),
            ):
                first = collect_satellite_samples(path, database_path=database)
                second = collect_satellite_samples(path, database_path=database)

            connection = sqlite3.connect(database)
            try:
                field_count = connection.execute(
                    "SELECT COUNT(*) FROM satellite_sample_fields"
                ).fetchone()[0]
                observation = connection.execute(
                    "SELECT item_id, mean_ndvi, quality "
                    "FROM satellite_sample_observations"
                ).fetchone()
            finally:
                connection.close()

        self.assertEqual(find_items.call_count, 2)
        self.assertEqual(first["new_observations"], 1)
        self.assertEqual(second["new_observations"], 0)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(field_count, 1)
        self.assertEqual(observation, ("sentinel-scene-1", 0.41, "good"))

    def test_changed_geometry_requires_a_new_sample_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.geojson"
            database = Path(directory) / "pidhauli.db"
            original = sample_feature()
            self.write_sample_pack(path, [original])
            with (
                patch("routes.satellite_sample_collector.find_sentinel_items", return_value=[]),
                patch("routes.satellite_sample_collector.compute_ndvi_statistics"),
            ):
                collect_satellite_samples(path, database_path=database)
                changed = sample_feature()
                changed["geometry"]["coordinates"][0][1][0] += 0.0001
                self.write_sample_pack(path, [changed])
                with self.assertRaisesRegex(ValueError, "use a new sample_id"):
                    collect_satellite_samples(path, database_path=database)


if __name__ == "__main__":
    unittest.main()
