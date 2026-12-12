from __future__ import annotations

import argparse
import csv
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import planetary_computer
from dotenv import load_dotenv
from pystac_client import Client
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.mask import mask
from rasterio.warp import reproject, transform_geom

from routes.satellite_services import PLANETARY_COMPUTER_STAC_URL

logger = logging.getLogger("pidhauli.satellite_water")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

FIRST_YEAR = 2016
SCENE_CLOUD_LIMIT_PCT = 40
NDWI_WATER_THRESHOLD = 0.1
AOI_LONGITUDE_WIDTH_DEGREES = 0.045
AOI_LATITUDE_HEIGHT_DEGREES = 0.035
MAX_SCENES_PER_SEARCH = 1500

STUDY_SITES = (
    {
        "name": "Barh",
        "latitude": 25.4711351,
        "longitude": 85.7060668,
        "anchor_source": "OpenStreetMap Nominatim town point",
    },
    {
        "name": "Mokama",
        "latitude": 25.3958052,
        "longitude": 85.9220644,
        "anchor_source": "OpenStreetMap Nominatim town point",
    },
    {
        "name": "Simaria",
        "latitude": 25.4107230,
        "longitude": 86.0137340,
        "anchor_source": "OpenStreetMap Nominatim station point",
    },
    {
        "name": "Pidhauli",
        "latitude": 25.5302806,
        "longitude": 85.9195789,
        "anchor_source": "Pidhauli map marker in the project",
    },
)


def build_season_windows(start_year: int = FIRST_YEAR, now: datetime | None = None) -> list[dict]:
    if start_year < 2015:
        raise ValueError("Sentinel-2 seasonal collection starts in 2015")
    current = now or datetime.now(timezone.utc)
    today = current.date()
    end_limit = today + timedelta(days=1)
    windows = []

    for year in range(start_year, today.year + 1):
        definitions = (
            ("Zaid", date(year, 3, 1), date(year, 6, 1), date(year, 4, 15)),
            ("Kharif", date(year, 6, 1), date(year, 10, 1), date(year, 8, 1)),
            ("Rabi", date(year, 10, 1), date(year + 1, 3, 1), date(year, 12, 15)),
        )
        for season, start, full_end, target in definitions:
            if start >= end_limit:
                continue
            end = min(full_end, end_limit)
            label = (
                f"Rabi {year}-{str(year + 1)[-2:]}"
                if season == "Rabi"
                else f"{season} {year}"
            )
            windows.append({
                "season": season,
                "season_year": year,
                "label": label,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "target": target.isoformat(),
                "in_progress": end < full_end,
            })
    return windows


def build_site_geometry(site: dict) -> dict:
    longitude = site["longitude"]
    latitude = site["latitude"]
    half_width = AOI_LONGITUDE_WIDTH_DEGREES / 2
    half_height = AOI_LATITUDE_HEIGHT_DEGREES / 2
    ring = [
        [longitude - half_width, latitude - half_height],
        [longitude + half_width, latitude - half_height],
        [longitude + half_width, latitude + half_height],
        [longitude - half_width, latitude + half_height],
        [longitude - half_width, latitude - half_height],
    ]
    return {"type": "Polygon", "coordinates": [ring]}


def select_seasonal_items(items: list, windows: list[dict]) -> list[tuple[dict, object | None]]:
    selections = []
    for window in windows:
        start = date.fromisoformat(window["start"])
        end = date.fromisoformat(window["end"])
        target = date.fromisoformat(window["target"])
        candidates = [
            item for item in items
            if item.datetime is not None
            and start <= item.datetime.date() < end
        ]
        selected = min(
            candidates,
            key=lambda item: (
                abs((item.datetime.date() - target).days),
                item.properties.get("eo:cloud_cover", 100),
            ),
            default=None,
        )
        selections.append((window, selected))
    return selections


def _spectral_statistics(
    green,
    red,
    nir,
    scene_class,
    inside_boundary,
    pixel_area_sqm: float,
) -> dict:
    import numpy as np

    green = green.astype(np.float32)
    red = red.astype(np.float32)
    nir = nir.astype(np.float32)
    clear_class = np.isin(scene_class, (4, 5, 6))
    denominator = green + nir
    valid = (
        inside_boundary
        & clear_class
        & (green > 0)
        & (red > 0)
        & (nir > 0)
        & (denominator > 0)
    )
    valid_pixels = int(np.count_nonzero(valid))
    inside_pixels = int(np.count_nonzero(inside_boundary))
    if valid_pixels < 4:
        raise ValueError("Fewer than four clear land or water pixels are available in this scene")

    ndwi = (green[valid] - nir[valid]) / denominator[valid]
    water_mask = valid & ((green - nir) / np.where(denominator > 0, denominator, 1) >= NDWI_WATER_THRESHOLD)
    scl_water_pixels = int(np.count_nonzero(valid & (scene_class == 6)))
    ndwi_water_pixels = int(np.count_nonzero(water_mask))
    ndwi_denominator = nir + red
    land_valid = (
        inside_boundary
        & np.isin(scene_class, (4, 5))
        & (red > 0)
        & (nir > 0)
        & (ndwi_denominator > 0)
    )
    land_pixels = int(np.count_nonzero(land_valid))
    ndvi = (nir[land_valid] - red[land_valid]) / ndwi_denominator[land_valid]
    water_pixel_area_km2 = pixel_area_sqm / 1_000_000
    coverage_pct = round(valid_pixels / inside_pixels * 100, 1) if inside_pixels else 0

    return {
        "mean_ndwi": round(float(np.mean(ndwi)), 3),
        "water_area_ndwi_km2": round(ndwi_water_pixels * water_pixel_area_km2, 4),
        "water_area_scl_km2": round(scl_water_pixels * water_pixel_area_km2, 4),
        "water_pct_of_valid_pixels": round(ndwi_water_pixels / valid_pixels * 100, 1),
        "mean_ndvi": round(float(np.mean(ndvi)), 3) if land_pixels else None,
        "median_ndvi": round(float(np.median(ndvi)), 3) if land_pixels else None,
        "green_pixels_pct": (
            round(float(np.count_nonzero(ndvi >= 0.3) / land_pixels * 100), 1)
            if land_pixels else None
        ),
        "ndvi_valid_pixels": land_pixels,
        "valid_pixels": valid_pixels,
        "inside_pixels": inside_pixels,
        "coverage_pct": coverage_pct,
        "quality": "good" if coverage_pct >= 70 else ("partial" if coverage_pct >= 40 else "low"),
    }


def compute_water_green_statistics(item, geometry: dict) -> dict:
    import numpy as np
    import rasterio

    signed_item = planetary_computer.sign(item)
    required_assets = ("B03", "B04", "B08", "SCL")
    if any(key not in signed_item.assets for key in required_assets):
        raise ValueError(f"Sentinel-2 scene {item.id} is missing water or greenness bands")

    with (
        rasterio.open(signed_item.assets["B03"].href) as green_source,
        rasterio.open(signed_item.assets["B04"].href) as red_source,
        rasterio.open(signed_item.assets["B08"].href) as nir_source,
        rasterio.open(signed_item.assets["SCL"].href) as scl_source,
    ):
        if not green_source.crs.is_projected:
            raise ValueError(f"Sentinel-2 scene {item.id} does not use a projected grid")
        if any(
            source.crs != green_source.crs
            for source in (red_source, nir_source)
        ):
            raise ValueError(f"Sentinel-2 scene {item.id} spectral grids do not align")
        projected_geometry = transform_geom("EPSG:4326", green_source.crs, geometry)
        green, transform = mask(
            green_source, [projected_geometry], crop=True, filled=True, nodata=0,
        )
        red, red_transform = mask(
            red_source, [projected_geometry], crop=True, filled=True, nodata=0,
        )
        nir, nir_transform = mask(
            nir_source, [projected_geometry], crop=True, filled=True, nodata=0,
        )
        if (
            green.shape != red.shape
            or green.shape != nir.shape
            or transform != red_transform
            or transform != nir_transform
        ):
            raise ValueError(f"Sentinel-2 scene {item.id} spectral pixel grids do not align")

        scene_class = np.zeros(green.shape[1:], dtype=np.uint8)
        reproject(
            source=rasterio.band(scl_source, 1),
            destination=scene_class,
            src_transform=scl_source.transform,
            src_crs=scl_source.crs,
            src_nodata=scl_source.nodata,
            dst_transform=transform,
            dst_crs=green_source.crs,
            dst_nodata=0,
            resampling=Resampling.nearest,
        )
        inside_boundary = geometry_mask(
            [projected_geometry],
            out_shape=green.shape[1:],
            transform=transform,
            invert=True,
        )
        pixel_area_sqm = abs(
            transform.a * transform.e - transform.b * transform.d
        )
        return _spectral_statistics(
            green[0],
            red[0],
            nir[0],
            scene_class,
            inside_boundary,
            pixel_area_sqm,
        )


def _site_scene_items(catalog, geometry: dict, end_date: date) -> list:
    search = catalog.search(
        collections=["sentinel-2-l2a"],
        intersects=geometry,
        datetime=f"{FIRST_YEAR}-03-01/{end_date.isoformat()}T23:59:59Z",
        query={"eo:cloud_cover": {"lt": SCENE_CLOUD_LIMIT_PCT}},
        max_items=MAX_SCENES_PER_SEARCH,
    )
    return list(search.items())


def _empty_observation(site: dict, geometry: dict, window: dict) -> dict:
    ring = geometry["coordinates"][0]
    return {
        "site": site["name"],
        "anchor_source": site["anchor_source"],
        "site_latitude": site["latitude"],
        "site_longitude": site["longitude"],
        "aoi_width_km_approx": round(AOI_LONGITUDE_WIDTH_DEGREES * 111 * 0.9, 2),
        "aoi_height_km_approx": round(AOI_LATITUDE_HEIGHT_DEGREES * 111, 2),
        "aoi_west": round(min(point[0] for point in ring), 6),
        "aoi_south": round(min(point[1] for point in ring), 6),
        "aoi_east": round(max(point[0] for point in ring), 6),
        "aoi_north": round(max(point[1] for point in ring), 6),
        "season": window["season"],
        "season_year": window["season_year"],
        "season_label": window["label"],
        "window_start": window["start"],
        "window_end_exclusive": window["end"],
        "season_in_progress": window["in_progress"],
        "status": "no_clear_scene",
        "item_id": None,
        "acquired_at": None,
        "cloud_cover_pct": None,
        "ndwi_threshold": NDWI_WATER_THRESHOLD,
        "mean_ndwi": None,
        "water_area_ndwi_km2": None,
        "water_area_scl_km2": None,
        "water_pct_of_valid_pixels": None,
        "mean_ndvi": None,
        "median_ndvi": None,
        "green_pixels_pct": None,
        "ndvi_valid_pixels": None,
        "valid_pixels": None,
        "inside_pixels": None,
        "coverage_pct": None,
        "quality": "unavailable",
        "error": None,
    }


def collect_seasonal_water_greenness(
    *,
    start_year: int = FIRST_YEAR,
    now: datetime | None = None,
) -> list[dict]:
    current = now or datetime.now(timezone.utc)
    windows = build_season_windows(start_year=start_year, now=current)
    catalog = Client.open(PLANETARY_COMPUTER_STAC_URL, timeout=30)
    observations = []

    for site in STUDY_SITES:
        geometry = build_site_geometry(site)
        items = _site_scene_items(catalog, geometry, current.date())
        selections = select_seasonal_items(items, windows)
        logger.info("%s: catalog returned %s clear-scene candidates", site["name"], len(items))
        for window, item in selections:
            observation = _empty_observation(site, geometry, window)
            if item is not None:
                observation.update({
                    "item_id": item.id,
                    "acquired_at": item.datetime.isoformat() if item.datetime else None,
                    "cloud_cover_pct": item.properties.get("eo:cloud_cover"),
                })
                try:
                    observation.update(compute_water_green_statistics(item, geometry))
                    observation["status"] = "observed"
                except ValueError as exc:
                    observation["status"] = "unusable_scene"
                    observation["quality"] = "unavailable"
                    observation["error"] = str(exc)
                    logger.warning(
                        "%s %s scene %s unusable: %s",
                        site["name"],
                        window["label"],
                        item.id,
                        exc,
                    )
            observations.append(observation)
    return observations


def export_water_greenness_csv(observations: list[dict], output_path: str | Path) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    columns = list(observations[0]) if observations else list(_empty_observation(
        STUDY_SITES[0],
        build_site_geometry(STUDY_SITES[0]),
        {
            "season": "Zaid",
            "season_year": FIRST_YEAR,
            "label": f"Zaid {FIRST_YEAR}",
            "start": f"{FIRST_YEAR}-03-01",
            "end": f"{FIRST_YEAR}-06-01",
            "in_progress": False,
        },
    ))
    with output.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(observations)
    return output


def export_water_greenness_geojson(
    observations: list[dict],
    output_path: str | Path,
) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    features = []
    for site in STUDY_SITES:
        site_observations = [
            observation for observation in observations
            if observation["site"] == site["name"]
        ]
        features.append({
            "type": "Feature",
            "geometry": build_site_geometry(site),
            "properties": {
                **site,
                "aoi_width_km_approx": round(AOI_LONGITUDE_WIDTH_DEGREES * 111 * 0.9, 2),
                "aoi_height_km_approx": round(AOI_LATITUDE_HEIGHT_DEGREES * 111, 2),
                "source": "Microsoft Planetary Computer Sentinel-2 L2A",
                "water_method": f"NDWI threshold >= {NDWI_WATER_THRESHOLD}; SCL class 6 reported separately",
                "observations": site_observations,
            },
        })
    with output.open("w", encoding="utf-8") as geojson_file:
        json.dump(
            {"type": "FeatureCollection", "features": features},
            geojson_file,
            indent=2,
            allow_nan=False,
        )
    return output


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Collect seasonal Sentinel-2 water extent and greenness for the Ganga reaches near Barh, Mokama, Simaria and Pidhauli.",
    )
    parser.add_argument("--start-year", type=int, default=FIRST_YEAR)
    parser.add_argument("--output-dir", help="Output directory (defaults to DATA_DIR or database/)")
    arguments = parser.parse_args(argv)
    if arguments.start_year < 2015:
        parser.error("--start-year cannot be earlier than 2015")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    observations = collect_seasonal_water_greenness(start_year=arguments.start_year)
    output_dir = Path(arguments.output_dir) if arguments.output_dir else Path(
        os.environ.get("DATA_DIR", PROJECT_ROOT / "database")
    )
    csv_path = export_water_greenness_csv(
        observations,
        output_dir / "ganga_seasonal_water_greenness.csv",
    )
    geojson_path = export_water_greenness_geojson(
        observations,
        output_dir / "ganga_seasonal_sites.geojson",
    )
    summary = {
        "sites": len(STUDY_SITES),
        "season_windows_per_site": len(build_season_windows(arguments.start_year)),
        "observations": len(observations),
        "usable_observations": sum(row["status"] == "observed" for row in observations),
        "unavailable_or_unusable": sum(row["status"] != "observed" for row in observations),
        "period_start_year": arguments.start_year,
        "period_end_date": date.today().isoformat(),
        "csv_export": str(csv_path),
        "geojson_export": str(geojson_path),
        "interpretation": "Seasonal surface-water extent and vegetation greenness; not water level or crop identification.",
    }
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
