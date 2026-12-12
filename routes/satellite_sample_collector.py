from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from datetime import timezone
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
import requests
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
DISTRICT_BOUNDARY_RELATIONS = {"Begusarai": 1963174, "Patna": 1960296}
DISTRICT_BOUNDARY_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"
DISTRICT_BOUNDARY_USER_AGENT = "Pidhauli data collection (https://pidhauli.in/)"
SAMPLE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
MAX_SAMPLE_FIELDS = 50
MAX_AUTO_SAMPLES_PER_DISTRICT = 100
MAX_AUTO_GRID_SAMPLES = MAX_AUTO_SAMPLES_PER_DISTRICT * 2
MAX_SCENES_PER_FIELD = 6
DEFAULT_SAMPLES_PER_DISTRICT = 10
AUTO_CELL_WIDTH_DEGREES = 0.005
MAX_AUTO_CELL_WIDTH_DEGREES = 0.01


def load_sample_fields(
    path: str | Path,
    *,
    max_samples: int = MAX_SAMPLE_FIELDS,
) -> list[dict]:
    with Path(path).open("r", encoding="utf-8") as sample_file:
        payload = json.load(sample_file)
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("Sample input must be a GeoJSON FeatureCollection")
    features = payload.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= max_samples:
        raise ValueError(f"GeoJSON must contain between 1 and {max_samples} field samples")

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


def _boundary_cache_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    configured_data_dir = os.environ.get("DATA_DIR")
    data_dir = Path(configured_data_dir) if configured_data_dir else PROJECT_ROOT / "database"
    return data_dir / "osm_bihar_district_boundaries.geojson"


def _validated_district_boundaries(payload: dict) -> dict[str, dict]:
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        raise ValueError("OSM boundary response must be a GeoJSON FeatureCollection")

    boundaries = {}
    for feature in features:
        properties = feature.get("properties", {}) if isinstance(feature, dict) else {}
        name = properties.get("name")
        if name not in DISTRICT_BOUNDARY_RELATIONS:
            continue
        address = properties.get("address") or {}
        extra_tags = properties.get("extratags") or {}
        if (
            properties.get("addresstype") != "state_district"
            or address.get("state") != "Bihar"
            or str(extra_tags.get("admin_level")) != "5"
            or properties.get("osm_type") != "relation"
            or int(properties.get("osm_id", 0)) != DISTRICT_BOUNDARY_RELATIONS[name]
        ):
            raise ValueError(f"OSM result for {name} is not the expected Bihar district boundary")
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"OSM result for {name} has an unsupported geometry")
        boundaries[name] = geometry

    missing = set(DISTRICT_BOUNDARY_RELATIONS) - set(boundaries)
    if missing:
        raise ValueError(f"OSM boundary response is missing: {', '.join(sorted(missing))}")
    return boundaries


def load_district_boundaries(
    *,
    cache_path: str | Path | None = None,
    refresh: bool = False,
) -> dict[str, dict]:
    cache = _boundary_cache_path(cache_path)
    if cache.exists() and not refresh:
        try:
            return _validated_district_boundaries(json.loads(cache.read_text(encoding="utf-8")))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring invalid cached OSM district boundaries: %s", exc)

    params = {
        "osm_ids": ",".join(
            f"R{relation_id}" for relation_id in DISTRICT_BOUNDARY_RELATIONS.values()
        ),
        "format": "geojson",
        "polygon_geojson": 1,
        "addressdetails": 1,
        "extratags": 1,
    }
    last_error = None
    payload = None
    for attempt in range(3):
        try:
            response = requests.get(
                DISTRICT_BOUNDARY_LOOKUP_URL,
                params=params,
                headers={"User-Agent": DISTRICT_BOUNDARY_USER_AGENT},
                timeout=(5, 30),
            )
            if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            response.raise_for_status()
            payload = response.json()
            break
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))

    if payload is None:
        if cache.exists():
            logger.warning("Using cached OSM boundaries after lookup failed: %s", last_error)
            return _validated_district_boundaries(json.loads(cache.read_text(encoding="utf-8")))
        raise RuntimeError(f"Could not retrieve Bihar district boundaries from OpenStreetMap: {last_error}")

    boundaries = _validated_district_boundaries(payload)
    cache.parent.mkdir(parents=True, exist_ok=True)
    temporary_cache = cache.with_suffix(cache.suffix + ".tmp")
    temporary_cache.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    temporary_cache.replace(cache)
    return boundaries


def _point_in_ring(longitude: float, latitude: float, ring: list) -> bool:
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous[:2]
        x2, y2 = current[:2]
        if (y1 > latitude) != (y2 > latitude):
            crossing_x = (x2 - x1) * (latitude - y1) / (y2 - y1) + x1
            if longitude < crossing_x:
                inside = not inside
        previous = current
    return inside


def _point_in_geometry(longitude: float, latitude: float, geometry: dict) -> bool:
    polygons = (
        geometry["coordinates"]
        if geometry["type"] == "MultiPolygon"
        else [geometry["coordinates"]]
    )
    for rings in polygons:
        if _point_in_ring(longitude, latitude, rings[0]) and not any(
            _point_in_ring(longitude, latitude, hole) for hole in rings[1:]
        ):
            return True
    return False


def _segment_intersects_cell(
    start: list,
    end: list,
    min_longitude: float,
    min_latitude: float,
    max_longitude: float,
    max_latitude: float,
) -> bool:
    x1, y1 = start[:2]
    x2, y2 = end[:2]
    dx, dy = x2 - x1, y2 - y1
    lower, upper = 0.0, 1.0
    for direction, distance in (
        (-dx, x1 - min_longitude),
        (dx, max_longitude - x1),
        (-dy, y1 - min_latitude),
        (dy, max_latitude - y1),
    ):
        if direction == 0:
            if distance < 0:
                return False
            continue
        ratio = distance / direction
        if direction < 0:
            if ratio > upper:
                return False
            lower = max(lower, ratio)
        else:
            if ratio < lower:
                return False
            upper = min(upper, ratio)
    return lower <= upper


def _cell_is_inside_geometry(
    longitude: float,
    latitude: float,
    half_cell: float,
    geometry: dict,
    boundary_rings: list[list],
) -> bool:
    min_longitude, max_longitude = longitude - half_cell, longitude + half_cell
    min_latitude, max_latitude = latitude - half_cell, latitude + half_cell
    if not all(
        _point_in_geometry(longitude + dx, latitude + dy, geometry)
        for dx in (-half_cell, 0, half_cell)
        for dy in (-half_cell, 0, half_cell)
    ):
        return False
    for ring in boundary_rings:
        for index, start in enumerate(ring):
            end = ring[(index + 1) % len(ring)]
            if _segment_intersects_cell(
                start,
                end,
                min_longitude,
                min_latitude,
                max_longitude,
                max_latitude,
            ):
                return False
    return True


def generate_district_grid_samples(
    boundaries: dict[str, dict],
    *,
    samples_per_district: int = DEFAULT_SAMPLES_PER_DISTRICT,
    cell_width_degrees: float = AUTO_CELL_WIDTH_DEGREES,
) -> list[dict]:
    if not 1 <= samples_per_district <= MAX_AUTO_SAMPLES_PER_DISTRICT:
        raise ValueError(
            f"samples_per_district must be between 1 and "
            f"{MAX_AUTO_SAMPLES_PER_DISTRICT}"
        )
    if not 0 < cell_width_degrees <= MAX_AUTO_CELL_WIDTH_DEGREES:
        raise ValueError(
            f"Automatic sample cells must be no wider than {MAX_AUTO_CELL_WIDTH_DEGREES} degrees"
        )

    samples = []
    for district in DISTRICT_BOUNDARY_RELATIONS:
        geometry = boundaries.get(district)
        if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"A valid OSM boundary is required for {district}")
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        outer_rings = [polygon[0] for polygon in polygons]
        boundary_rings = [ring for polygon in polygons for ring in polygon]
        longitudes = [point[0] for ring in outer_rings for point in ring]
        latitudes = [point[1] for ring in outer_rings for point in ring]
        min_x, max_x = min(longitudes), max(longitudes)
        min_y, max_y = min(latitudes), max(latitudes)
        candidates = []
        grid_resolution = 24
        half_cell = cell_width_degrees / 2

        for row in range(grid_resolution):
            latitude = min_y + (row + 0.5) * (max_y - min_y) / grid_resolution
            for column in range(grid_resolution):
                longitude = min_x + (column + 0.5) * (max_x - min_x) / grid_resolution
                if _cell_is_inside_geometry(
                    longitude,
                    latitude,
                    half_cell,
                    geometry,
                    boundary_rings,
                ):
                    candidates.append((longitude, latitude))

        if len(candidates) < samples_per_district:
            raise ValueError(
                f"Found only {len(candidates)} valid grid cells inside {district}; "
                "reduce samples_per_district or the cell size"
            )

        center = ((min_x + max_x) / 2, (min_y + max_y) / 2)
        selected = [min(
            candidates,
            key=lambda cell: (cell[0] - center[0]) ** 2 + (cell[1] - center[1]) ** 2,
        )]
        remaining = [cell for cell in candidates if cell not in selected]
        while len(selected) < samples_per_district:
            next_cell = max(
                remaining,
                key=lambda cell: min(
                    (cell[0] - chosen[0]) ** 2 + (cell[1] - chosen[1]) ** 2
                    for chosen in selected
                ),
            )
            selected.append(next_cell)
            remaining.remove(next_cell)

        for longitude, latitude in selected:
            boundary = [
                [round(longitude - half_cell, 6), round(latitude - half_cell, 6)],
                [round(longitude + half_cell, 6), round(latitude - half_cell, 6)],
                [round(longitude + half_cell, 6), round(latitude + half_cell, 6)],
                [round(longitude - half_cell, 6), round(latitude + half_cell, 6)],
                [round(longitude - half_cell, 6), round(latitude - half_cell, 6)],
            ]
            sample_geometry = parse_satellite_geometry({"boundary": boundary})
            geometry_key = json.dumps(sample_geometry, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(geometry_key.encode("utf-8")).hexdigest()[:12]
            prefix = "BEG" if district == "Begusarai" else "PAT"
            samples.append({
                "sample_id": f"{prefix}-AUTO-{digest}",
                "district": district,
                "crop_label": "unknown",
                "geometry": sample_geometry,
            })
    return samples


def _database_path(path: str | Path | None) -> Path:
    if path is not None:
        return Path(path)
    configured_data_dir = os.environ.get("DATA_DIR")
    data_dir = Path(configured_data_dir) if configured_data_dir else PROJECT_ROOT / "database"
    return data_dir / "pidhauli.db"


def collect_satellite_samples(
    input_path: str | Path | None = None,
    *,
    sample_fields: list[dict] | None = None,
    database_path: str | Path | None = None,
    max_items: int = 2,
) -> dict:
    if not 1 <= max_items <= MAX_SCENES_PER_FIELD:
        raise ValueError(f"max_items must be between 1 and {MAX_SCENES_PER_FIELD}")
    if (input_path is None) == (sample_fields is None):
        raise ValueError("Provide either an input GeoJSON path or generated sample fields")
    samples = load_sample_fields(input_path) if input_path is not None else sample_fields
    max_samples = MAX_SAMPLE_FIELDS
    if input_path is None and isinstance(samples, list) and all(
        "-AUTO-" in sample.get("sample_id", "") for sample in samples
    ):
        max_samples = MAX_AUTO_GRID_SAMPLES
    if not isinstance(samples, list) or not 1 <= len(samples) <= max_samples:
        raise ValueError(f"Collection must contain between 1 and {max_samples} samples")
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


def collect_auto_district_samples(
    *,
    samples_per_district: int = DEFAULT_SAMPLES_PER_DISTRICT,
    database_path: str | Path | None = None,
    max_items: int = 1,
    refresh_boundaries: bool = False,
) -> dict:
    db_path = _database_path(database_path)
    boundaries = load_district_boundaries(
        cache_path=db_path.parent / "osm_bihar_district_boundaries.geojson",
        refresh=refresh_boundaries,
    )
    samples = generate_district_grid_samples(
        boundaries,
        samples_per_district=samples_per_district,
    )
    summary = collect_satellite_samples(
        sample_fields=samples,
        database_path=db_path,
        max_items=max_items,
    )
    summary.update({
        "sample_method": "district_grid_cells",
        "samples_per_district": samples_per_district,
        "boundary_source": "OpenStreetMap Nominatim (ODbL attribution required)",
    })
    return summary


def export_satellite_observations_csv(
    output_path: str | Path,
    *,
    database_path: str | Path | None = None,
) -> Path:
    db_path = _database_path(database_path)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    observations = _load_satellite_export_rows(db_path)

    columns = [
        "district", "sample_id", "sample_method", "crop_label", "crop_label_status",
        "sample_center_longitude", "sample_center_latitude", "observation_status",
        "collection", "item_id", "acquired_at", "cloud_cover_pct", "mean_ndvi",
        "median_ndvi", "green_pixels_pct", "valid_pixels", "field_pixels",
        "coverage_pct", "quality", "boundary_source",
    ]
    with output.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=columns)
        writer.writeheader()
        for observation in observations:
            row = dict(observation)
            geometry = json.loads(row.pop("boundary_json"))
            center_longitude, center_latitude = _geometry_bbox_center(geometry)
            automatic = "-AUTO-" in row["sample_id"]
            writer.writerow({
                **row,
                "sample_method": "district_grid_cell" if automatic else "user_field_polygon",
                "crop_label_status": "unverified" if row["crop_label"] == "unknown" else "user_reported",
                "sample_center_longitude": center_longitude,
                "sample_center_latitude": center_latitude,
                "observation_status": "observed" if row["item_id"] else "no_accepted_observation",
                "boundary_source": (
                    "OpenStreetMap Nominatim (ODbL)" if automatic else "User-provided GeoJSON"
                ),
            })
    return output


def export_satellite_samples_geojson(
    output_path: str | Path,
    *,
    database_path: str | Path | None = None,
) -> Path:
    db_path = _database_path(database_path)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    observations = _load_satellite_export_rows(db_path)

    features_by_id = {}
    for row in observations:
        observation = dict(row)
        geometry = json.loads(observation.pop("boundary_json"))
        sample_id = observation["sample_id"]
        feature = features_by_id.get(sample_id)
        if feature is None:
            automatic = "-AUTO-" in sample_id
            center_longitude, center_latitude = _geometry_bbox_center(geometry)
            feature = {
                "type": "Feature",
                "geometry": geometry,
                "properties": {
                    "sample_id": sample_id,
                    "district": observation["district"],
                    "sample_method": "district_grid_cell" if automatic else "user_field_polygon",
                    "crop_label": observation["crop_label"],
                    "crop_label_status": (
                        "unverified" if observation["crop_label"] == "unknown" else "user_reported"
                    ),
                    "sample_center_longitude": center_longitude,
                    "sample_center_latitude": center_latitude,
                    "boundary_source": (
                        "OpenStreetMap Nominatim (ODbL)"
                        if automatic else "User-provided GeoJSON"
                    ),
                    "observations": [],
                },
            }
            features_by_id[sample_id] = feature

        if observation["item_id"]:
            feature["properties"]["observations"].append({
                "collection": observation["collection"],
                "item_id": observation["item_id"],
                "acquired_at": observation["acquired_at"],
                "cloud_cover_pct": observation["cloud_cover_pct"],
                "mean_ndvi": observation["mean_ndvi"],
                "median_ndvi": observation["median_ndvi"],
                "green_pixels_pct": observation["green_pixels_pct"],
                "valid_pixels": observation["valid_pixels"],
                "field_pixels": observation["field_pixels"],
                "coverage_pct": observation["coverage_pct"],
                "quality": observation["quality"],
            })

    features = list(features_by_id.values())
    for feature in features:
        properties = feature["properties"]
        samples_observations = properties["observations"]
        properties["observation_count"] = len(samples_observations)
        properties["observation_status"] = (
            "observed" if samples_observations else "no_accepted_observation"
        )
        if samples_observations:
            latest = max(samples_observations, key=lambda item: item["acquired_at"])
            properties["latest_acquired_at"] = latest["acquired_at"]
            properties["latest_mean_ndvi"] = latest["mean_ndvi"]
            properties["latest_coverage_pct"] = latest["coverage_pct"]
            properties["latest_cloud_cover_pct"] = latest["cloud_cover_pct"]
            properties["latest_quality"] = latest["quality"]

    with output.open("w", encoding="utf-8") as geojson_file:
        json.dump(
            {"type": "FeatureCollection", "features": features},
            geojson_file,
            indent=2,
            allow_nan=False,
        )
    return output


def _load_satellite_export_rows(database_path: Path) -> list[sqlite3.Row]:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        with SAMPLE_SCHEMA_PATH.open("r", encoding="utf-8") as schema_file:
            connection.executescript(schema_file.read())
        return connection.execute(
            "SELECT fields.sample_id, fields.district, fields.crop_label, "
            "fields.boundary_json, observations.collection, observations.item_id, "
            "observations.acquired_at, observations.cloud_cover_pct, "
            "observations.mean_ndvi, observations.median_ndvi, "
            "observations.green_pixels_pct, observations.valid_pixels, "
            "observations.field_pixels, observations.coverage_pct, observations.quality "
            "FROM satellite_sample_fields AS fields "
            "LEFT JOIN satellite_sample_observations AS observations USING (sample_id) "
            "ORDER BY fields.district, fields.sample_id, observations.acquired_at"
        ).fetchall()
    finally:
        connection.close()


def _geometry_bbox_center(geometry: dict) -> tuple[float, float]:
    if geometry.get("type") == "Polygon":
        rings = geometry.get("coordinates", [])
    elif geometry.get("type") == "MultiPolygon":
        rings = [ring for polygon in geometry.get("coordinates", []) for ring in polygon]
    else:
        raise ValueError("Sample geometry must be a GeoJSON Polygon or MultiPolygon")
    points = [point for ring in rings for point in ring]
    if not points:
        raise ValueError("Sample geometry has no coordinates")
    longitudes = [point[0] for point in points]
    latitudes = [point[1] for point in points]
    return (min(longitudes) + max(longitudes)) / 2, (min(latitudes) + max(latitudes)) / 2


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Collect Sentinel-2 NDVI observations for field samples or automatic district grid cells.",
    )
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument("--input", help="GeoJSON sample pack exported from the field map")
    source_group.add_argument(
        "--auto-district-grid",
        action="store_true",
        help="Generate deterministic sample cells inside the cached Begusarai and Patna boundaries",
    )
    parser.add_argument("--database", help="SQLite database path (defaults to DATA_DIR/pidhauli.db)")
    parser.add_argument(
        "--max-items",
        type=int,
        help=f"Latest scenes to inspect per sample (1-{MAX_SCENES_PER_FIELD}; default: 1 for grid, 2 for GeoJSON)",
    )
    parser.add_argument(
        "--samples-per-district",
        type=int,
        default=DEFAULT_SAMPLES_PER_DISTRICT,
        help=f"Automatic grid cells per district (1-{MAX_AUTO_SAMPLES_PER_DISTRICT}; default: {DEFAULT_SAMPLES_PER_DISTRICT})",
    )
    parser.add_argument(
        "--refresh-boundaries",
        action="store_true",
        help="Refresh the cached district boundaries from OpenStreetMap",
    )
    parser.add_argument(
        "--csv-output",
        help="Optional observation CSV path; automatic grid runs default to DATA_DIR/satellite_sample_observations.csv",
    )
    parser.add_argument(
        "--geojson-output",
        help="Optional sample-cell GeoJSON path; automatic grid runs default to DATA_DIR/satellite_sample_cells.geojson",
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
    if arguments.samples_per_district < 1 or arguments.samples_per_district > MAX_AUTO_SAMPLES_PER_DISTRICT:
        parser.error(f"--samples-per-district must be between 1 and {MAX_AUTO_SAMPLES_PER_DISTRICT}")
    max_items = arguments.max_items
    if max_items is None:
        max_items = 1 if arguments.auto_district_grid else 2
    if not 1 <= max_items <= MAX_SCENES_PER_FIELD:
        parser.error(f"--max-items must be between 1 and {MAX_SCENES_PER_FIELD}")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    refresh_boundaries_pending = arguments.refresh_boundaries

    def run_collection() -> None:
        nonlocal refresh_boundaries_pending
        if arguments.auto_district_grid:
            summary = collect_auto_district_samples(
                samples_per_district=arguments.samples_per_district,
                database_path=arguments.database,
                max_items=max_items,
                refresh_boundaries=refresh_boundaries_pending,
            )
            refresh_boundaries_pending = False
            csv_path = arguments.csv_output or (
                _database_path(arguments.database).parent / "satellite_sample_observations.csv"
            )
            summary["csv_export"] = str(export_satellite_observations_csv(
                csv_path,
                database_path=arguments.database,
            ))
            geojson_path = arguments.geojson_output or (
                _database_path(arguments.database).parent / "satellite_sample_cells.geojson"
            )
            summary["geojson_export"] = str(export_satellite_samples_geojson(
                geojson_path,
                database_path=arguments.database,
            ))
        else:
            summary = collect_satellite_samples(
                arguments.input,
                database_path=arguments.database,
                max_items=max_items,
            )
            if arguments.csv_output:
                summary["csv_export"] = str(export_satellite_observations_csv(
                    arguments.csv_output,
                    database_path=arguments.database,
                ))
            if arguments.geojson_output:
                summary["geojson_export"] = str(export_satellite_samples_geojson(
                    arguments.geojson_output,
                    database_path=arguments.database,
                ))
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
