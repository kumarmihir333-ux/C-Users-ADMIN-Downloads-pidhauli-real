"""Re-run key satellite/weather findings with quality filters and exact month lags.

This is a descriptive research screen, not a crop classifier or causal model.
Run from the repository root with: python scripts/research_followup_quality_lags.py
"""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SATELLITE = ROOT / "database" / "satellite_sample_history_2016_2025.csv"
WEATHER = ROOT / "database" / "satellite_sample_weather_history_2016_2025.csv"
GRID = ROOT / "database" / "satellite_sample_cells.geojson"
OUTPUT = ROOT / "database" / "research_followup_quality_lags_2016_2025.md"


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = mean(xs), mean(ys)
    assert mx is not None and my is not None
    dx, dy = [x - mx for x in xs], [y - my for y in ys]
    denom = math.sqrt(sum(x * x for x in dx) * sum(y * y for y in dy))
    return sum(x * y for x, y in zip(dx, dy)) / denom if denom else None


def ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        rank = (i + 1 + j) / 2
        for index in order[i:j]:
            result[index] = rank
        i = j
    return result


def corr(xs: list[float], ys: list[float]) -> tuple[float | None, float | None]:
    return pearson(xs, ys), pearson(ranks(xs), ranks(ys))


def fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def load_weather_points() -> dict[str, tuple[float, float]]:
    doc = json.loads(GRID.read_text(encoding="utf-8"))
    result = {}
    for feature in doc["features"]:
        props = feature.get("properties", {})
        sample_id = props.get("sample_id") or feature.get("id")
        ring = feature["geometry"]["coordinates"][0][:-1]
        lat = sum(p[1] for p in ring) / len(ring)
        lon = sum(p[0] for p in ring) / len(ring)
        result[sample_id] = (round(lat * 4) / 4, round(lon * 4) / 4)
    return result


def month_index(year: int, month: int) -> int:
    return year * 12 + month - 1


def main() -> None:
    satellite = load_rows(SATELLITE)
    weather_rows = load_rows(WEATHER)
    cell_points = load_weather_points()
    observed = [r for r in satellite if r["status"] == "observed" and r["mean_ndvi"]]

    annual_quality: dict[tuple[int, str], list[float]] = defaultdict(list)
    for row in observed:
        annual_quality[(int(row["year"]), row["quality"])].append(float(row["mean_ndvi"]))

    # Matched cells and calendar months prevent the 2020 and 2025 samples from
    # changing simply because different places/months happen to be observed.
    lookup = {(r["sample_id"], int(r["year"]), int(r["month"])): r for r in satellite}
    paired: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for cell in sorted({r["sample_id"] for r in satellite}):
        for month in range(1, 13):
            a, b = lookup.get((cell, 2020, month)), lookup.get((cell, 2025, month))
            if not a or not b or not a["mean_ndvi"] or not b["mean_ndvi"]:
                continue
            av, bv = float(a["mean_ndvi"]), float(b["mean_ndvi"])
            paired["all observed"].append((av, bv))
            if a["quality"] == b["quality"] == "good":
                paired["both good"].append((av, bv))

    # Weather is repeated for cells sharing an ERA5 0.25-degree location.
    # Collapse exact duplicates to one location/month before computing normals.
    weather: dict[tuple[tuple[float, float], int, int], tuple[float, float]] = {}
    for row in weather_rows:
        point = cell_points[row["sample_id"]]
        key = (point, int(row["year"]), int(row["month"]))
        values = (float(row["precipitation_total_mm"]), float(row["temperature_mean_c"]))
        if key in weather and weather[key] != values:
            raise ValueError(f"Conflicting repeated weather for point/month: {key}")
        weather[key] = values

    weather_clim: dict[tuple[tuple[float, float], int], list[tuple[float, float]]] = defaultdict(list)
    for (point, _year, month), value in weather.items():
        weather_clim[(point, month)].append(value)
    weather_z: dict[tuple[tuple[float, float], int, int], tuple[float, float]] = {}
    for key, value in weather.items():
        point, _year, month = key
        baseline = weather_clim[(point, month)]
        rains = [v[0] for v in baseline]
        temps = [v[1] for v in baseline]
        rm, tm = mean(rains), mean(temps)
        assert rm is not None and tm is not None
        rsd = math.sqrt(sum((v - rm) ** 2 for v in rains) / len(rains))
        tsd = math.sqrt(sum((v - tm) ** 2 for v in temps) / len(temps))
        weather_z[key] = ((value[0] - rm) / rsd if rsd else 0.0,
                          (value[1] - tm) / tsd if tsd else 0.0)

    season = lambda m: "Monsoon (Jun-Oct)" if 6 <= m <= 10 else ("Rabi (Nov-Mar)" if m in (11, 12, 1, 2, 3) else "Summer (Apr-May)")
    seasonal_results = {}
    # Recompute each sample's normal for each calendar month under the same
    # filter, then average anomalies to ERA5 point/month to avoid replicating
    # identical weather across neighbouring sample grids.
    for quality_mode in ("all", "good"):
        selected = [r for r in observed if quality_mode == "all" or r["quality"] == "good"]
        ndvi_clim: dict[tuple[str, int], list[float]] = defaultdict(list)
        for row in selected:
            ndvi_clim[(row["sample_id"], int(row["month"]))].append(float(row["mean_ndvi"]))
        point_month_anoms: dict[tuple[tuple[float, float], int, int], list[float]] = defaultdict(list)
        for row in selected:
            cell, year, month = row["sample_id"], int(row["year"]), int(row["month"])
            values = ndvi_clim[(cell, month)]
            baseline = mean(values)
            assert baseline is not None
            point_month_anoms[(cell_points[cell], year, month)].append(float(row["mean_ndvi"]) - baseline)
        ndvi_anom = {key: mean(values) for key, values in point_month_anoms.items()}
        for season_name in ("Monsoon (Jun-Oct)", "Rabi (Nov-Mar)", "Summer (Apr-May)"):
            for lag in (0, 1, 2):
                pairs = {"rain": ([], []), "temp": ([], [])}
                for (point, year, month), ndvi_value in ndvi_anom.items():
                    if season(month) != season_name or ndvi_value is None:
                        continue
                    wi = month_index(year, month) - lag
                    wy, wm = wi // 12, wi % 12 + 1
                    wz = weather_z.get((point, wy, wm))
                    if wz is None:
                        continue
                    for var, vi in (("rain", 0), ("temp", 1)):
                        pairs[var][0].append(ndvi_value)
                        pairs[var][1].append(wz[vi])
                for var, (ys, xs) in pairs.items():
                    seasonal_results[(quality_mode, season_name, lag, var)] = (len(xs), *corr(xs, ys))

    lines = [
        "# Research follow-up: observation quality and exact weather lags (2016-2025)", "",
        "Reproducible supplementary analysis of the local satellite and weather CSVs. This is descriptive screening, not a crop classification, causal estimate, or validated forecast.", "",
        "## 1. Is the 2020-to-2025 NDVI drop present in high-quality matched observations?", "",
        "The comparison pairs each grid and calendar month across both years. The strict subset keeps pairs where both observations are labelled `good`.", "",
        "| Comparison | Matched cell-month pairs | Mean 2020 NDVI | Mean 2025 NDVI | Mean change (2025-2020) | Pairs lower in 2025 |", "|---|---:|---:|---:|---:|---:|",
    ]
    for label in ("all observed", "both good"):
        pairs = paired[label]
        ys20, ys25 = [x[0] for x in pairs], [x[1] for x in pairs]
        delta = [b - a for a, b in pairs]
        lines.append(f"| {label} | {len(pairs):,} | {fmt(mean(ys20))} | {fmt(mean(ys25))} | {fmt(mean(delta))} | {sum(v < 0 for v in delta) / len(delta):.1%} |" if pairs else f"| {label} | 0 | n/a | n/a | n/a | n/a |")
    lines += ["", "## 2. Annual means by observation quality", "", "Changes in the share of observations marked `good` can alter year-to-year sample composition. These means are not themselves quality-corrected estimates.", "", "| Year | Observed records | Good records | Good share | All-observed mean NDVI | Good-only mean NDVI |", "|---:|---:|---:|---:|---:|---:|"]
    for year in range(2016, 2026):
        all_values = annual_quality[(year, "good")] + annual_quality[(year, "partial")] + annual_quality[(year, "low")]
        good = annual_quality[(year, "good")]
        lines.append(f"| {year} | {len(all_values):,} | {len(good):,} | {len(good)/len(all_values):.1%} | {fmt(mean(all_values))} | {fmt(mean(good))} |")
    lines += ["", "## 3. Seasonal weather associations with calendar-exact 0-2 month lags", "", "For each quality setting, NDVI is converted to a grid-specific calendar-month anomaly. Those anomalies are averaged within unique ERA5 point/months, so a shared weather observation is not duplicated once per nearby sample grid. Rainfall and mean temperature are calendar-month z-scores. Lag 1 and lag 2 use the actual preceding calendar month(s), including year boundaries.", "", "| Observation filter | Season of NDVI | Weather lead/lag | Unique point-months (n) | Rain z Pearson r | Rain z Spearman rho | Temp z Pearson r | Temp z Spearman rho |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for mode, label in (("all", "All observed"), ("good", "Good only")):
        for season_name in ("Monsoon (Jun-Oct)", "Rabi (Nov-Mar)", "Summer (Apr-May)"):
            for lag in (0, 1, 2):
                rain = seasonal_results[(mode, season_name, lag, "rain")]
                temp = seasonal_results[(mode, season_name, lag, "temp")]
                lines.append(f"| {label} | {season_name} | {lag} month(s) before NDVI | {min(rain[0], temp[0]):,} | {fmt(rain[1])} | {fmt(rain[2])} | {fmt(temp[1])} | {fmt(temp[2])} |")
    lines += ["", "## Interpretation and next work", "", "- The matched 2020/2025 comparison addresses unequal location/month coverage, while the good-only filter checks the strongest available observation-quality subset. Neither removes sensor/processing changes, land-cover conversion, or crop-mix changes.", "- Correlations are summaries of a small set of coarse weather point-months over only ten years. They are descriptive; this report does not calculate conventional p-values or claim causal weather effects.", "- The analysis does not label any grid as wheat or another crop. Crop-specific findings still require field labels or official crop-cutting/yield records.", "- The existing report's district-year APY join remains open: no complete, normalized district x crop x season x year source table is currently present in this repository's research files. Once added, link Begusarai/Patna production and yield separately from satellite indicators and record source versions.", "- The report's water-to-grid join also remains open because the four-location water panel lacks verified spatial polygons/coordinates and a documented alignment with the sample grids.", "", f"Source files: `{SATELLITE.relative_to(ROOT).as_posix()}`, `{WEATHER.relative_to(ROOT).as_posix()}`, and `{GRID.relative_to(ROOT).as_posix()}`.", ""]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUTPUT}")
    print("Matched year comparison:")
    for label, values in paired.items():
        delta = [b - a for a, b in values]
        print(f"{label}: n={len(values)} mean_delta={fmt(mean(delta))} lower={sum(x < 0 for x in delta)/len(delta):.1%}")
    print("Wrote exact-lag correlations for all-observed and good-only subsets.")


if __name__ == "__main__":
    main()
