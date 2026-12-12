"""Exploratory seasonal and extreme-weather analysis for the satellite grid."""

from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "database" / "pidhauli.db"
SATELLITE_CSV = ROOT / "database" / "satellite_sample_history_2016_2025.csv"
GRID_GEOJSON = ROOT / "database" / "satellite_sample_cells.geojson"
REPORT_PATH = ROOT / "database" / "satellite_weather_seasonal_analysis_2016_2025.md"


def season_for_month(month: int) -> str:
    # Broad calendar groupings only; cells have not been crop-labelled.
    if 6 <= month <= 10:
        return "Kharif/monsoon (Jun-Oct)"
    if month in (11, 12, 1, 2, 3):
        return "Rabi/winter (Nov-Mar)"
    return "Zaid/summer (Apr-May)"


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    centered_x = [x - mean_x for x in xs]
    centered_y = [y - mean_y for y in ys]
    denominator = math.sqrt(
        sum(x * x for x in centered_x) * sum(y * y for y in centered_y)
    )
    if not denominator:
        return None
    return sum(x * y for x, y in zip(centered_x, centered_y)) / denominator


def average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[end]] == values[order[start]]:
            end += 1
        rank = (start + 1 + end) / 2
        for index in order[start:end]:
            ranks[index] = rank
        start = end
    return ranks


def correlation_record(xs: list[float], ys: list[float]) -> dict:
    return {
        "n": len(xs),
        "pearson": pearson(xs, ys),
        "spearman": pearson(average_ranks(xs), average_ranks(ys)),
    }


def fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def load_grid_points() -> dict[str, tuple[float, float]]:
    document = json.loads(GRID_GEOJSON.read_text(encoding="utf-8"))
    points = {}
    for feature in document["features"]:
        sample_id = feature.get("properties", {}).get("sample_id") or feature.get("id")
        ring = feature["geometry"]["coordinates"][0][:-1]
        latitude = sum(point[1] for point in ring) / len(ring)
        longitude = sum(point[0] for point in ring) / len(ring)
        points[sample_id] = (round(latitude * 4) / 4, round(longitude * 4) / 4)
    return points


def main() -> None:
    cell_grid = load_grid_points()
    with SATELLITE_CSV.open(encoding="utf-8-sig", newline="") as stream:
        satellite = [
            row for row in csv.DictReader(stream)
            if row["status"] == "observed" and row.get("mean_ndvi") not in (None, "")
        ]

    connection = sqlite3.connect(DB_PATH, timeout=60)
    connection.row_factory = sqlite3.Row
    try:
        weather_rows = [dict(row) for row in connection.execute(
            "SELECT sample_id, year, month, precipitation_total_mm, temperature_mean_c "
            "FROM satellite_sample_weather_monthly"
        )]
    finally:
        connection.close()

    weather_by_grid_month: dict[tuple, tuple[float, float]] = {}
    weather_consistency_mismatches = 0
    weather_climatology_values = defaultdict(list)
    for row in weather_rows:
        sample_id = row["sample_id"]
        grid_point = cell_grid[sample_id]
        year, month = int(row["year"]), int(row["month"])
        value = (
            float(row["precipitation_total_mm"]),
            float(row["temperature_mean_c"]),
        )
        key = (grid_point, year, month)
        if key in weather_by_grid_month and weather_by_grid_month[key] != value:
            weather_consistency_mismatches += 1
        weather_by_grid_month[key] = value
        weather_climatology_values[(grid_point, month)].append(value)

    weather_climatology = {
        key: (
            sum(value[0] for value in values) / len(values),
            sum(value[1] for value in values) / len(values),
        )
        for key, values in weather_climatology_values.items()
    }
    weather_anomalies = {}
    weather_z_scores = {}
    for key, value in weather_by_grid_month.items():
        grid_point, year, month = key
        climate_mean = weather_climatology[(grid_point, month)]
        anomaly = (value[0] - climate_mean[0], value[1] - climate_mean[1])
        weather_anomalies[key] = anomaly
        values = weather_climatology_values[(grid_point, month)]
        sd_rain = math.sqrt(sum((item[0] - climate_mean[0]) ** 2 for item in values) / len(values))
        sd_temp = math.sqrt(sum((item[1] - climate_mean[1]) ** 2 for item in values) / len(values))
        weather_z_scores[key] = (
            anomaly[0] / sd_rain if sd_rain else None,
            anomaly[1] / sd_temp if sd_temp else None,
        )

    ndvi_climatology_values = defaultdict(list)
    for row in satellite:
        ndvi_climatology_values[(row["sample_id"], int(row["month"]))].append(
            float(row["mean_ndvi"])
        )
    ndvi_climatology = {
        key: sum(values) / len(values)
        for key, values in ndvi_climatology_values.items()
    }
    ndvi_grid_month_values = defaultdict(list)
    for row in satellite:
        sample_id = row["sample_id"]
        year, month = int(row["year"]), int(row["month"])
        grid_point = cell_grid[sample_id]
        anomaly = float(row["mean_ndvi"]) - ndvi_climatology[(sample_id, month)]
        ndvi_grid_month_values[(grid_point, year, month)].append(anomaly)
    ndvi_anomalies = {
        key: sum(values) / len(values)
        for key, values in ndvi_grid_month_values.items()
    }

    season_rows = defaultdict(lambda: {"same_rain": ([], []), "lag1_rain": ([], []),
                                      "same_temp": ([], []), "lag1_temp": ([], [])})
    for (grid_point, year, month), ndvi_anomaly in ndvi_anomalies.items():
        season = season_for_month(month)
        index = year * 12 + month - 1
        for lag, suffix in ((0, "same"), (1, "lag1")):
            weather_index = index - lag
            weather_year, weather_month = weather_index // 12, weather_index % 12 + 1
            weather_key = (grid_point, weather_year, weather_month)
            if weather_key not in weather_anomalies:
                continue
            rain_values, rain_anomalies_list = season_rows[season][f"{suffix}_rain"]
            temp_values, temp_anomalies_list = season_rows[season][f"{suffix}_temp"]
            rain_values.append(ndvi_anomaly)
            rain_anomalies_list.append(weather_anomalies[weather_key][0])
            temp_values.append(ndvi_anomaly)
            temp_anomalies_list.append(weather_anomalies[weather_key][1])

    season_results = {}
    for season, metrics in season_rows.items():
        season_results[season] = {}
        for name, (ndvi_values, weather_values) in metrics.items():
            season_results[season][name] = correlation_record(ndvi_values, weather_values)

    event_definitions = [
        ("Dry month", 0, lambda rain, temp: rain is not None and rain <= -1.0),
        ("Wet month", 0, lambda rain, temp: rain is not None and rain >= 1.0),
        ("Hot month", 1, lambda rain, temp: temp is not None and temp >= 1.0),
    ]
    event_rows = []
    for title, variable_index, predicate in event_definitions:
        for lag in (0, 1, 2):
            event_values, control_values = [], []
            for key, z_values in weather_z_scores.items():
                grid_point, year, month = key
                index = year * 12 + month - 1 + lag
                ndvi_key = (grid_point, index // 12, index % 12 + 1)
                if ndvi_key not in ndvi_anomalies:
                    continue
                rain_z, temp_z = z_values
                z = rain_z if variable_index == 0 else temp_z
                value = ndvi_anomalies[ndvi_key]
                if predicate(rain_z, temp_z):
                    event_values.append(value)
                elif z is not None and abs(z) < 0.5:
                    control_values.append(value)
            event_rows.append({
                "event": title,
                "lag": lag,
                "event_n": len(event_values),
                "event_mean": sum(event_values) / len(event_values) if event_values else None,
                "control_n": len(control_values),
                "control_mean": sum(control_values) / len(control_values) if control_values else None,
            })

    total_windows = 0
    with SATELLITE_CSV.open(encoding="utf-8-sig", newline="") as stream:
        total_windows = sum(1 for _ in csv.DictReader(stream))
    report = [
        "# Seasonal and extreme-weather correlation screen (2016–2025)",
        "",
        f"- Satellite monthly windows: {total_windows:,} across {len(cell_grid)} cells.",
        f"- Usable NDVI/weather joins: {len(satellite):,} cell-month rows.",
        f"- Distinct ERA5 grid points: {len({grid for grid, _, _ in weather_by_grid_month}):,}.",
        f"- ERA5 duplicates inconsistent within a grid point/month: {weather_consistency_mismatches}.",
        "- NDVI anomaly: cell NDVI minus that cell's 2016–2025 average for the same calendar month.",
        "- Weather anomaly/z-score: ERA5 variable minus the same grid point/calendar-month 2016–2025 average; z-score uses that group’s standard deviation.",
        "- Seasonal labels are broad calendar groupings only; they do not label the unknown grid cells as crops.",
        "",
        "## Seasonal correlations",
        "",
        "Pearson and Spearman correlations pair aggregated grid-point NDVI anomalies with same-month or prior-month weather anomalies. `n` is the number of grid-point/month pairs; no significance tests are reported because the time and weather grids are serially and spatially dependent.",
        "",
        "| Season | Pairing | n | Rain Pearson | Rain Spearman | Temp Pearson | Temp Spearman |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for season in ("Kharif/monsoon (Jun-Oct)", "Rabi/winter (Nov-Mar)", "Zaid/summer (Apr-May)"):
        metrics = season_results.get(season, {})
        for suffix, label in (("same", "Same month"), ("lag1", "Weather 1 month earlier")):
            rain = metrics.get(f"{suffix}_rain", {})
            temp = metrics.get(f"{suffix}_temp", {})
            report.append(
                f"| {season} | {label} | {rain.get('n', 0)} | "
                f"{fmt(rain.get('pearson'))} | {fmt(rain.get('spearman'))} | "
                f"{fmt(temp.get('pearson'))} | {fmt(temp.get('spearman'))} |"
            )
    report.extend([
        "",
        "## Extreme-month comparison",
        "",
        "Dry/wet/hot events are months at least 1 standard deviation below/above each grid point’s calendar-month baseline. Controls are months within 0.5 standard deviations of that baseline. Values are mean NDVI anomalies at the event month and following months, not causal effects.",
        "",
        "| Event | NDVI timing | Event n | Event mean NDVI anomaly | Control n | Control mean NDVI anomaly | Difference |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for row in event_rows:
        difference = (
            row["event_mean"] - row["control_mean"]
            if row["event_mean"] is not None and row["control_mean"] is not None
            else None
        )
        report.append(
            f"| {row['event']} | +{row['lag']} month(s) | {row['event_n']} | "
            f"{fmt(row['event_mean'])} | {row['control_n']} | "
            f"{fmt(row['control_mean'])} | {fmt(difference)} |"
        )
    report.extend([
        "",
        "## Interpretation limits",
        "",
        "These are exploratory descriptive comparisons. The ten-year baseline is short for defining climate extremes; ERA5 is coarser than individual fields; some cells share identical weather inputs; and NDVI can represent non-crop vegetation or land-cover changes. Do not infer a crop-specific response or causality from these results. Confirm any candidate signal with crop identities and independent yield/field records before presenting it as a finding.",
        "",
    ])
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print(f"Satellite windows={total_windows}; usable rows={len(satellite)}; distinct ERA5 points={len({grid for grid, _, _ in weather_by_grid_month})}")
    print("Seasonal results:")
    for season, metrics in season_results.items():
        for suffix in ("same", "lag1"):
            rain = metrics.get(f"{suffix}_rain", {})
            temp = metrics.get(f"{suffix}_temp", {})
            print(f"{season}; {suffix}; n={rain.get('n',0)}; rain r={fmt(rain.get('pearson'))}, rho={fmt(rain.get('spearman'))}; temp r={fmt(temp.get('pearson'))}, rho={fmt(temp.get('spearman'))}")
    print("Extreme comparisons:")
    for row in event_rows:
        print(f"{row['event']} +{row['lag']}m: n={row['event_n']} mean={fmt(row['event_mean'])}; controls n={row['control_n']} mean={fmt(row['control_mean'])}")


if __name__ == "__main__":
    main()
