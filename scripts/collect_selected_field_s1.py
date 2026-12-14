"""Collect Sentinel-1 RTC VV/VH time series for the saved research field.

Uses one fixed relative orbit and pass direction to reduce viewing-geometry
differences. Measurements are field-level summaries, not direct plant-height
observations.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import planetary_computer
from pystac_client import Client

STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
OUTPUT = ROOT / "database" / "selected_field_s1_observations.json"
LOG = ROOT / "database" / "selected_field_s1_collection.log"
SOURCE = ROOT / "database" / "selected_field_l2a_observations.json"
ORBIT_STATE = "descending"
RELATIVE_ORBIT = 121


def dB(value: float) -> float | None:
    return round(10 * math.log10(value), 3) if value > 0 else None


def extract(item, geometry):
    import numpy as np
    import rasterio
    from rasterio.mask import mask
    from rasterio.warp import transform_geom

    signed = planetary_computer.sign(item)
    if "vv" not in signed.assets or "vh" not in signed.assets:
        return None, "missing_polarization"
    try:
        with rasterio.open(signed.assets["vv"].href) as vv_src, rasterio.open(
            signed.assets["vh"].href
        ) as vh_src:
            projected = transform_geom("EPSG:4326", vv_src.crs, geometry)
            vv, vv_transform = mask(vv_src, [projected], crop=True, filled=False)
            vh, vh_transform = mask(vh_src, [projected], crop=True, filled=False)
            if vv.shape != vh.shape or vv_transform != vh_transform:
                return None, "polarization_grid_mismatch"

            vv_values = np.asarray(vv[0].filled(np.nan), dtype=np.float64)
            vh_values = np.asarray(vh[0].filled(np.nan), dtype=np.float64)
            vv_nodata = vv_src.nodata
            vh_nodata = vh_src.nodata
            valid = np.isfinite(vv_values) & np.isfinite(vh_values)
            valid &= (vv_values > 0) & (vh_values > 0)
            if vv_nodata is not None:
                valid &= vv_values != vv_nodata
            if vh_nodata is not None:
                valid &= vh_values != vh_nodata
            if not np.any(valid):
                return None, "no_valid_pixels"

            vv_valid = vv_values[valid]
            vh_valid = vh_values[valid]
            ratio = vh_valid / vv_valid
            rvi = 4 * vh_valid / (vv_valid + vh_valid)
            vv_median = float(np.median(vv_valid))
            vh_median = float(np.median(vh_valid))
            row = {
                "item_id": item.id,
                "acquired_at": item.datetime.isoformat() if item.datetime else None,
                "orbit_state": item.properties.get("sat:orbit_state"),
                "relative_orbit": item.properties.get("sat:relative_orbit"),
                "valid_pixels": int(np.count_nonzero(valid)),
                "vv_gamma0_linear_median": round(vv_median, 7),
                "vh_gamma0_linear_median": round(vh_median, 7),
                "vv_gamma0_db_median": dB(vv_median),
                "vh_gamma0_db_median": dB(vh_median),
                "vh_vv_ratio_median": round(float(np.median(ratio)), 5),
                "vh_vv_ratio_db_median": dB(float(np.median(ratio))),
                "dual_pol_rvi_median": round(float(np.median(rvi)), 5),
            }
            return row, None
    except Exception as error:
        return None, type(error).__name__


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default="2024-12-15")
    parser.add_argument("--end-date", default="2026-10-10")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    date.fromisoformat(args.start_date)
    date.fromisoformat(args.end_date)
    if args.workers < 1 or args.workers > 4:
        parser.error("--workers must be between 1 and 4")

    logging.basicConfig(
        filename=LOG,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    geometry = source["geometry"]

    existing = {}
    if OUTPUT.exists():
        old = json.loads(OUTPUT.read_text(encoding="utf-8"))
        existing = {
            row["item_id"]: row
            for row in old.get("observations", [])
            if row.get("item_id")
        }

    catalog = Client.open(STAC_URL, timeout=30)
    search = catalog.search(
        collections=["sentinel-1-rtc"],
        intersects=geometry,
        datetime=f"{args.start_date}/{args.end_date}",
        query={
            "sar:instrument_mode": {"eq": "IW"},
            "sar:polarizations": {"eq": ["VV", "VH"]},
            "sat:orbit_state": {"eq": ORBIT_STATE},
            "sat:relative_orbit": {"eq": RELATIVE_ORBIT},
        },
        sortby=[{"field": "properties.datetime", "direction": "asc"}],
        max_items=300,
    )
    items = list(search.items())
    payload = {
        "sample_id": source.get("sample_id"),
        "source": "Microsoft Planetary Computer Sentinel-1 RTC",
        "start_date": args.start_date,
        "end_date": args.end_date,
        "orbit_state": ORBIT_STATE,
        "relative_orbit": RELATIVE_ORBIT,
        "polarizations": ["VV", "VH"],
        "backscatter_units": "linear gamma0, converted to dB for display",
        "height_interpretation": "backscatter structure proxy; not measured height",
        "catalog_items_found": len(items),
        "observations": sorted(existing.values(), key=lambda row: row["acquired_at"] or ""),
        "collection_status": "processing",
    }

    todo = [item for item in items if item.id not in existing]
    logging.info("Catalog items=%d; new=%d; existing=%d", len(items), len(todo), len(existing))
    errors: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="field-s1") as pool:
        futures = {pool.submit(extract, item, geometry): item for item in todo}
        done = 0
        for future in as_completed(futures):
            item = futures[future]
            row, error = future.result()
            if row:
                existing[item.id] = row
            else:
                errors[error or "unknown"] = errors.get(error or "unknown", 0) + 1
            done += 1
            if done % 5 == 0 or done == len(todo):
                payload["observations"] = sorted(
                    existing.values(), key=lambda entry: entry["acquired_at"] or ""
                )
                payload["scenes_processed_this_run"] = done
                payload["scenes_skipped_this_run"] = sum(errors.values())
                payload["sanitized_skip_reasons"] = errors
                temp = OUTPUT.with_suffix(".json.tmp")
                temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                temp.replace(OUTPUT)
                logging.info("Progress %d/%d; observations=%d", done, len(todo), len(existing))

    payload["observations"] = sorted(
        existing.values(), key=lambda row: row["acquired_at"] or ""
    )
    payload["scenes_processed_this_run"] = len(todo)
    payload["scenes_skipped_this_run"] = sum(errors.values())
    payload["sanitized_skip_reasons"] = errors
    payload["collection_status"] = "complete"
    temp = OUTPUT.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp.replace(OUTPUT)
    print(
        f"Complete: {len(items)} catalog scenes on one orbit; "
        f"{len(existing)} unique radar observations saved; "
        f"{sum(errors.values())} skipped."
    )


if __name__ == "__main__":
    main()
