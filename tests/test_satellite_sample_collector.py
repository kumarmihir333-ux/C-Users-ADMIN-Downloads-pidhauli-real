import csv
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from routes.satellite_sample_collector import (
    collect_auto_district_samples,
    collect_satellite_samples,
    export_satellite_observations_csv,
    export_satellite_samples_geojson,
    generate_district_grid_samples,
    load_district_boundaries,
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


def district_boundary(min_longitude, min_latitude, width=0.1):
    return {
        "type": "Polygon",
        "coordinates": [[
            [min_longitude, min_latitude],
            [min_longitude + width, min_latitude],
            [min_longitude + width, min_latitude + width],
            [min_longitude, min_latitude + width],
            [min_longitude, min_latitude],
        ]],
    }


def osm_boundary_feature(name, osm_id, geometry):
    return {
        "type": "Feature",
        "properties": {
            "name": name,
            "osm_type": "relation",
            "osm_id": osm_id,
            "addresstype": "state_district",
            "address": {"state": "Bihar"},
            "extratags": {"admin_level": "5"},
        },
        "geometry": geometry,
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

    def test_auto_grid_generation_is_stable_and_uses_unknown_crop_labels(self):
        boundaries = {
            "Begusarai": district_boundary(85.7, 25.2),
            "Patna": district_boundary(85.9, 25.3),
        }

        first = generate_district_grid_samples(boundaries, samples_per_district=3)
        second = generate_district_grid_samples(boundaries, samples_per_district=3)

        self.assertEqual(
            [sample["sample_id"] for sample in first],
            [sample["sample_id"] for sample in second],
        )
        self.assertEqual(len(first), 6)
        self.assertTrue(all(sample["crop_label"] == "unknown" for sample in first))
        for sample in first:
            ring = sample["geometry"]["coordinates"][0]
            district_ring = boundaries[sample["district"]]["coordinates"][0]
            min_longitude = min(point[0] for point in district_ring)
            max_longitude = max(point[0] for point in district_ring)
            min_latitude = min(point[1] for point in district_ring)
            max_latitude = max(point[1] for point in district_ring)
            self.assertTrue(all(
                min_longitude <= corner[0] <= max_longitude
                and min_latitude <= corner[1] <= max_latitude
                for corner in ring
            ))
            self.assertAlmostEqual(ring[1][0] - ring[0][0], 0.005, places=6)
            self.assertAlmostEqual(ring[2][1] - ring[1][1], 0.005, places=6)
        with self.assertRaisesRegex(ValueError, "no wider than"):
            generate_district_grid_samples(boundaries, cell_width_degrees=0.02)

    def test_auto_grid_supports_100_deterministic_cells_per_district(self):
        boundaries = {
            "Begusarai": district_boundary(85.7, 25.2),
            "Patna": district_boundary(85.9, 25.3),
        }

        samples = generate_district_grid_samples(boundaries, samples_per_district=100)

        self.assertEqual(len(samples), 200)
        self.assertEqual(
            {district: sum(sample["district"] == district for sample in samples)
             for district in boundaries},
            {"Begusarai": 100, "Patna": 100},
        )
        self.assertEqual(
            [sample["sample_id"] for sample in samples],
            [
                sample["sample_id"]
                for sample in generate_district_grid_samples(
                    boundaries,
                    samples_per_district=100,
                )
            ],
        )

    def test_osm_boundaries_are_cached_and_reused(self):
        payload = {
            "type": "FeatureCollection",
            "features": [
                osm_boundary_feature(
                    "Begusarai", 1963174, district_boundary(85.7, 25.2),
                ),
                osm_boundary_feature(
                    "Patna", 1960296, district_boundary(85.9, 25.3),
                ),
            ],
        }
        response = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: payload,
        )
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "districts.geojson"
            with patch(
                "routes.satellite_sample_collector.requests.get",
                return_value=response,
            ) as get_boundaries:
                first = load_district_boundaries(cache_path=cache)
            with patch(
                "routes.satellite_sample_collector.requests.get",
                side_effect=AssertionError("cache should avoid a second lookup"),
            ):
                second = load_district_boundaries(cache_path=cache)

        self.assertEqual(set(first), {"Begusarai", "Patna"})
        self.assertEqual(first, second)
        self.assertEqual(get_boundaries.call_count, 1)

    def test_osm_boundary_lookup_rejects_an_unexpected_relation(self):
        payload = {
            "type": "FeatureCollection",
            "features": [
                osm_boundary_feature(
                    "Begusarai", 999999, district_boundary(85.7, 25.2),
                ),
                osm_boundary_feature(
                    "Patna", 1960296, district_boundary(85.9, 25.3),
                ),
            ],
        }
        response = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: payload,
        )
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "routes.satellite_sample_collector.requests.get",
                return_value=response,
            ):
                with self.assertRaisesRegex(ValueError, "not the expected Bihar district boundary"):
                    load_district_boundaries(
                        cache_path=Path(directory) / "districts.geojson",
                    )

    def test_auto_collection_exports_satellite_rows_with_unknown_crop_status(self):
        scene = SimpleNamespace(
            id="auto-grid-scene",
            datetime=datetime(2026, 12, 9, 10, tzinfo=timezone.utc),
            properties={"eo:cloud_cover": 8.5},
        )
        statistics = {
            "mean_ndvi": 0.31,
            "median_ndvi": 0.32,
            "green_pixels_pct": 62.0,
            "valid_pixels": 90,
            "field_pixels": 100,
            "coverage_pct": 90.0,
            "quality": "good",
        }
        boundaries = {
            "Begusarai": district_boundary(85.7, 25.2),
            "Patna": district_boundary(85.9, 25.3),
        }
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "pidhauli.db"
            csv_path = Path(directory) / "observations.csv"
            geojson_path = Path(directory) / "samples.geojson"
            with (
                patch(
                    "routes.satellite_sample_collector.load_district_boundaries",
                    return_value=boundaries,
                ),
                patch(
                    "routes.satellite_sample_collector.find_sentinel_items",
                    side_effect=[[scene], []],
                ),
                patch(
                    "routes.satellite_sample_collector.compute_ndvi_statistics",
                    return_value=statistics,
                ),
            ):
                summary = collect_auto_district_samples(
                    samples_per_district=1,
                    database_path=database,
                )
            export_satellite_observations_csv(csv_path, database_path=database)
            export_satellite_samples_geojson(geojson_path, database_path=database)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
                rows = list(csv.DictReader(csv_file))
            geojson = json.loads(geojson_path.read_text(encoding="utf-8"))

        self.assertEqual(summary["fields"], 2)
        self.assertEqual(summary["new_observations"], 1)
        self.assertEqual(summary["fields_without_scenes"], 1)
        self.assertEqual(summary["sample_method"], "district_grid_cells")
        self.assertEqual(len(rows), 2)
        observed_rows = [row for row in rows if row["observation_status"] == "observed"]
        missing_rows = [row for row in rows if row["observation_status"] == "no_accepted_observation"]
        self.assertEqual(len(observed_rows), 1)
        self.assertEqual(len(missing_rows), 1)
        self.assertTrue(all(row["crop_label"] == "unknown" for row in rows))
        self.assertTrue(all(row["crop_label_status"] == "unverified" for row in rows))
        self.assertTrue(all(row["sample_method"] == "district_grid_cell" for row in rows))
        self.assertTrue(all("OpenStreetMap" in row["boundary_source"] for row in rows))
        self.assertTrue(all(row["sample_center_longitude"] for row in rows))
        self.assertEqual(geojson["type"], "FeatureCollection")
        self.assertEqual(len(geojson["features"]), 2)
        self.assertEqual(
            sum(feature["properties"]["observation_count"] == 0 for feature in geojson["features"]),
            1,
        )
        self.assertTrue(all(
            len(feature["geometry"]["coordinates"][0]) == 5
            for feature in geojson["features"]
        ))


if __name__ == "__main__":
    unittest.main()
