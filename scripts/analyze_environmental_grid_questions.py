"""Exploratory per-grid analyses for the 2016–2025 satellite/weather archive."""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "database"
NDVI_PATH = DB_DIR / "satellite_sample_history_2016_2025.csv"
WEATHER_PATH = DB_DIR / "satellite_sample_weather_history_2016_2025.csv"
GRID_PATH = DB_DIR / "satellite_sample_cells.geojson"
REPORT_PATH = DB_DIR / "environmental_grid_research_questions_2016_2025.md"
CELL_PATH = DB_DIR / "environmental_grid_metrics_2016_2025.csv"


def mean(values):
    return sum(values) / len(values) if values else None


def sd(values):
    if len(values) < 2:
        return None
    center = mean(values)
    return math.sqrt(sum((value - center) ** 2 for value in values) / len(values))


def slope(xs, ys):
    if len(xs) < 3:
        return None
    xbar, ybar = mean(xs), mean(ys)
    denom = sum((x - xbar) ** 2 for x in xs)
    return sum((x - xbar) * (y - ybar) for x, y in zip(xs, ys)) / denom if denom else None


def corr(xs, ys):
    if len(xs) < 3:
        return None
    sx, sy = sd(xs), sd(ys)
    if not sx or not sy:
        return None
    xbar, ybar = mean(xs), mean(ys)
    return sum((x - xbar) * (y - ybar) for x, y in zip(xs, ys)) / (len(xs) * sx * sy)


def fmt(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def season(month):
    if month in (11, 12, 1, 2, 3):
        return "Rabi/winter"
    if month in (4, 5):
        return "Zaid/summer"
    return "Kharif/monsoon"


def main():
    grid_doc = json.loads(GRID_PATH.read_text(encoding="utf-8"))
    cell_grid = {}
    for feature in grid_doc["features"]:
        props = feature.get("properties", {})
        ring = feature["geometry"]["coordinates"][0][:-1]
        cell_grid[props["sample_id"]] = (
            round((sum(p[1] for p in ring) / len(ring)) * 4) / 4,
            round((sum(p[0] for p in ring) / len(ring)) * 4) / 4,
        )

    weather_raw = {}
    weather_groups = defaultdict(list)
    weather_duplicates = 0
    with WEATHER_PATH.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            sid, year, month = row["sample_id"], int(row["year"]), int(row["month"])
            point = cell_grid[sid]
            key = (point, year, month)
            values = (float(row["precipitation_total_mm"]), float(row["temperature_mean_c"]))
            if key in weather_raw:
                weather_duplicates += weather_raw[key] != values
            weather_raw[key] = values
            weather_groups[(point, month)].append(values)

    climate = {}
    for key, rows in weather_groups.items():
        rains = [row[0] for row in rows]
        temps = [row[1] for row in rows]
        climate[key] = (mean(rains), sd(rains) or 0, mean(temps), sd(temps) or 0)
    weather = {}
    for (point, year, month), (rain, temp) in weather_raw.items():
        rain_mean, rain_sd, temp_mean, temp_sd = climate[(point, month)]
        weather[(point, year, month)] = (
            (rain - rain_mean) / rain_sd if rain_sd else 0,
            (temp - temp_mean) / temp_sd if temp_sd else 0,
        )

    ndvi_rows = []
    ndvi_groups = defaultdict(list)
    with NDVI_PATH.open(encoding="utf-8-sig", newline="") as source:
        windows = list(csv.DictReader(source))
    for row in windows:
        if row["status"] != "observed" or not row.get("mean_ndvi"):
            continue
        ndvi_groups[(row["sample_id"], int(row["month"]))].append(float(row["mean_ndvi"]))
    ndvi_climate = {key: mean(values) for key, values in ndvi_groups.items()}
    for row in windows:
        if row["status"] != "observed" or not row.get("mean_ndvi"):
            continue
        sid, year, month = row["sample_id"], int(row["year"]), int(row["month"])
        point = cell_grid[sid]
        weather_key = (point, year, month)
        if weather_key not in weather:
            continue
        ndvi = float(row["mean_ndvi"])
        rain_z, temp_z = weather[weather_key]
        ndvi_rows.append({
            "sample_id": sid, "district": row["district"], "year": year, "month": month,
            "point": point, "ndvi": ndvi,
            "ndvi_anomaly": ndvi - ndvi_climate[(sid, month)],
            "rain_z": rain_z, "temp_z": temp_z,
        })

    per_cell = defaultdict(list)
    per_point_month = defaultdict(list)
    for row in ndvi_rows:
        per_cell[row["sample_id"]].append(row)
        per_point_month[(row["point"], row["year"], row["month"])].append(row["ndvi_anomaly"])

    # Weather anomalies are already standardized against the same point and calendar month.
    # Estimate broad lag relationships on unique weather-grid/month units, not 200 repeated cells.
    lag_results = {}
    for season_name in ("Kharif/monsoon", "Rabi/winter", "Zaid/summer"):
        lag_results[season_name] = []
        for lag in (0, 1, 2):
            xs_r, xs_t, ys = [], [], []
            for (point, year, month), values in per_point_month.items():
                if season(month) != season_name:
                    continue
                target_index = year * 12 + month - 1 - lag
                source_year, source_month = target_index // 12, target_index % 12 + 1
                climate_key = (point, source_year, source_month)
                if climate_key not in weather:
                    continue
                xs_r.append(weather[climate_key][0])
                xs_t.append(weather[climate_key][1])
                ys.append(mean(values))
            lag_results[season_name].append((lag, len(ys), corr(xs_r, ys), corr(xs_t, ys)))

    cell_metrics = []
    sensitivity_changes = []
    normal_rain_trends = []
    instability_changes = []
    resilience = []
    rain_bin_spreads = []
    for sid, rows in per_cell.items():
        early = [r for r in rows if r["year"] <= 2020]
        late = [r for r in rows if r["year"] >= 2021]
        beta_early = slope([r["temp_z"] for r in early], [r["ndvi_anomaly"] for r in early]) if len(early) >= 12 else None
        beta_late = slope([r["temp_z"] for r in late], [r["ndvi_anomaly"] for r in late]) if len(late) >= 12 else None
        beta_change = beta_late - beta_early if beta_early is not None and beta_late is not None else None
        if beta_change is not None:
            sensitivity_changes.append(beta_change)

        rabi_year_values = defaultdict(list)
        annual_anomaly_values = defaultdict(list)
        rain_bins = defaultdict(list)
        stress_values, control_values = [], []
        for r in rows:
            annual_anomaly_values[r["year"]].append(r["ndvi_anomaly"])
            if r["month"] in (11, 12, 1, 2, 3) and abs(r["rain_z"]) <= 0.5:
                rabi_year_values[r["year"]].append(r["ndvi_anomaly"])
            if r["month"] in (11, 12, 1, 2, 3, 4, 5):
                rain_bin = round(r["rain_z"] * 2) / 2
                rain_bins[(r["month"], rain_bin)].append(r["ndvi_anomaly"])
            if r["rain_z"] <= -1 or r["temp_z"] >= 1:
                stress_values.append(r["ndvi_anomaly"])
            elif abs(r["rain_z"]) < 0.5 and abs(r["temp_z"]) < 0.5:
                control_values.append(r["ndvi_anomaly"])

        rabi_annual = {year: mean(values) for year, values in rabi_year_values.items() if values}
        trend = slope(list(rabi_annual), list(rabi_annual.values())) if len(rabi_annual) >= 5 else None
        if trend is not None:
            normal_rain_trends.append(trend)
        annual_sd = {year: sd(values) for year, values in annual_anomaly_values.items() if len(values) >= 5}
        early_sd = mean([v for year, v in annual_sd.items() if year <= 2020])
        late_sd = mean([v for year, v in annual_sd.items() if year >= 2021])
        instability_delta = late_sd - early_sd if early_sd is not None and late_sd is not None else None
        if instability_delta is not None:
            instability_changes.append(instability_delta)
        event_delta = mean(stress_values) - mean(control_values) if len(stress_values) >= 3 and len(control_values) >= 3 else None
        if event_delta is not None:
            resilience.append((sid, event_delta, len(stress_values), len(control_values)))
        for (month, _rain_band), values in rain_bins.items():
            if len(values) >= 3:
                rain_bin_spreads.append((sid, sd(values), len(values)))
        cell_metrics.append({
            "sample_id": sid,
            "district": rows[0]["district"],
            "observed_months": len(rows),
            "temp_sensitivity_2016_2020": beta_early,
            "temp_sensitivity_2021_2025": beta_late,
            "temp_sensitivity_change": beta_change,
            "normal_rain_rabi_ndvi_trend_per_year": trend,
            "ndvi_instability_change_late_minus_early": instability_delta,
            "stress_minus_normal_ndvi_anomaly": event_delta,
            "stress_months": len(stress_values),
            "normal_weather_months": len(control_values),
        })

    # Count environmental stress months on unique ERA5 points, comparing halves of the decade.
    stress_by_year = defaultdict(lambda: {"dry": 0, "hot": 0, "dry_or_hot": 0, "months": 0})
    for (point, year, month), (rain_z, temp_z) in weather.items():
        values = stress_by_year[year]
        values["months"] += 1
        dry, hot = rain_z <= -1, temp_z >= 1
        values["dry"] += dry
        values["hot"] += hot
        values["dry_or_hot"] += dry or hot
    early_stress = {key: mean([v[key] / v["months"] for year, v in stress_by_year.items() if year <= 2020])
                    for key in ("dry", "hot", "dry_or_hot")}
    late_stress = {key: mean([v[key] / v["months"] for year, v in stress_by_year.items() if year >= 2021])
                   for key in ("dry", "hot", "dry_or_hot")}
    stress_trends = {key: slope(sorted(stress_by_year), [stress_by_year[year][key] / stress_by_year[year]["months"] for year in sorted(stress_by_year)])
                     for key in ("dry", "hot", "dry_or_hot")}

    # Lead test: compare NDVI anomaly 1–2 months after hot/dry exposure with normal-weather controls.
    early_warning = []
    for lag in (1, 2):
        event, control = [], []
        for (point, year, month), (rain_z, temp_z) in weather.items():
            target = year * 12 + month - 1 + lag
            ndvi_key = (point, target // 12, target % 12 + 1)
            if ndvi_key not in per_point_month:
                continue
            outcome = mean(per_point_month[ndvi_key])
            if rain_z <= -1 or temp_z >= 1:
                event.append(outcome)
            elif abs(rain_z) < 0.5 and abs(temp_z) < 0.5:
                control.append(outcome)
        early_warning.append((lag, len(event), mean(event), len(control), mean(control)))

    with CELL_PATH.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(cell_metrics[0]))
        writer.writeheader()
        for row in sorted(cell_metrics, key=lambda item: item["sample_id"]):
            writer.writerow({key: "" if value is None else value for key, value in row.items()})

    lines = [
        "# Environmental grid research screen (2016–2025)", "",
        f"- Satellite windows: {len(windows):,}; usable paired NDVI/weather rows: {len(ndvi_rows):,}.",
        f"- Unique satellite cells: {len(cell_grid)}; distinct ERA5 point-month coordinates: {len({key[0] for key in weather_raw})}.",
        f"- Conflicting duplicate ERA5 values for the same point/month: {weather_duplicates}.",
        "- NDVI is anomaly from each satellite cell’s calendar-month 2016–2025 mean. Rain and temperature are standardized anomalies from each ERA5 point’s calendar-month baseline.",
        "- Early/late comparison uses 2016–2020 vs 2021–2025. All results are exploratory; no causal or crop-specific interpretation is justified by unlabeled cells.", "",
        "## 1. Are grids becoming more temperature-sensitive?", "",
        f"Per-cell slopes of NDVI anomaly on temperature anomaly were estimated separately in each half (at least 12 observations per half). {len(sensitivity_changes)} cells qualified; {sum(v < -0.02 for v in sensitivity_changes)} had a more negative slope change below −0.02, {sum(v > 0.02 for v in sensitivity_changes)} had a more positive change above +0.02. Median late-minus-early slope change: {fmt(__import__('statistics').median(sensitivity_changes) if sensitivity_changes else None)}.",
        "This is a screening comparison, not proof that sensitivity changed: each half contains only five years and weather repeats across many cells.", "",
        "## 2. Does similar rainfall produce different vegetation responses across years?", "",
        f"Within the same cell, calendar month, and 0.5-standard-deviation rainfall-anomaly band, {len(rain_bin_spreads)} groups had at least three observations. Median within-band NDVI-anomaly standard deviation was {fmt(__import__('statistics').median([v[1] for v in rain_bin_spreads])) if rain_bin_spreads else '—'}. This indicates how much NDVI varied under broadly similar rainfall; it does not isolate rainfall from temperature, management, or crop differences.", "",
        "## 3. NDVI trend in rabi months with near-normal rainfall", "",
        f"{len(normal_rain_trends)} cells had at least five rabi years with at least one near-normal-rainfall month in each qualifying year (|rain z| ≤ 0.5). {sum(value < 0 for value in normal_rain_trends)} had a negative NDVI-anomaly trend. Median slope: {fmt(__import__('statistics').median(normal_rain_trends) if normal_rain_trends else None)} NDVI anomaly/year.",
        "A downward candidate under normal rainfall may reflect heat, crop/land-cover change, irrigation, or observation differences; it is not evidence of a specific cause.", "",
        "## 4. Are grids becoming more environmentally unstable?", "",
        f"Using annual standard deviation of monthly NDVI anomalies, {len(instability_changes)} cells had enough data in both halves. {sum(value > 0.01 for value in instability_changes)} increased by more than 0.01; {sum(value < -0.01 for value in instability_changes)} decreased by more than 0.01. Median change in annual NDVI variability (late minus early): {fmt(__import__('statistics').median(instability_changes) if instability_changes else None)}.",
        "This metric measures variability in greenness anomalies, not all forms of environmental instability.", "",
        "## 5. Are weather stress events becoming more frequent?", "",
        "Stress thresholds are calendar-month ERA5 anomalies: dry ≤ −1 SD, hot ≥ +1 SD; dry-or-hot counts months meeting either threshold. Rates are computed once per distinct ERA5 point, not once per satellite cell.",
        "| Event | 2016–2020 mean monthly rate | 2021–2025 mean monthly rate | Linear rate change/year |",
        "|---|---:|---:|---:|",
    ]
    for key, label in (("dry", "Dry"), ("hot", "Hot"), ("dry_or_hot", "Dry or hot")):
        lines.append(f"| {label} | {fmt(early_stress[key])} | {fmt(late_stress[key])} | {fmt(stress_trends[key])} |")
    lines += ["", "These rates use a short, decade-specific baseline. They are descriptive and cannot establish a long-term climate trend.", "",
        "## 6. Which cells look more resilient in dry/hot months?", "",
        "For each cell, the screen compares mean NDVI anomaly in dry-or-hot months (rain ≤ −1 SD or temperature ≥ +1 SD) with months when both variables are near baseline (|z| < 0.5). A less-negative or positive difference is a candidate resilience signal, not a causal estimate.",
        "| Candidate cell | Stress minus normal NDVI anomaly | Stress months | Normal-weather months |",
        "|---|---:|---:|---:|"]
    for sid, difference, event_n, control_n in sorted(resilience, key=lambda item: item[1], reverse=True)[:10]:
        lines.append(f"| {sid} | {fmt(difference)} | {event_n} | {control_n} |")
    lines += ["", "## 7. Can these indicators provide early warning?", "",
        "| Prior dry-or-hot exposure | Event months | Mean NDVI anomaly after exposure | Normal-weather control months | Mean NDVI anomaly after control |",
        "|---|---:|---:|---:|---:|"]
    for lag, event_n, event_mean, control_n, control_mean in early_warning:
        lines.append(f"| {lag} month(s) earlier | {event_n} | {fmt(event_mean)} | {control_n} | {fmt(control_mean)} |")
    lines += ["", "The table shows an association useful for hypothesis screening, not a validated warning system. A warning model needs crop-labelled outcomes and out-of-year validation.", "",
        "## Files and limits", "",
        f"Per-cell metrics: `{CELL_PATH.name}`. The 200 satellite cells are spatially unique, but nearby cells share one of a small number of coarse ERA5 locations. Repeated weather, spatial dependence, only ten years, missing cloudy satellite months, and unknown crops constrain inference. Avoid p-values or causal claims from these screens.", ""]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print(f"Wrote {CELL_PATH}")
    print(f"cells={len(cell_grid)}; paired_rows={len(ndvi_rows)}; weather_points={len({key[0] for key in weather_raw})}; dup_conflicts={weather_duplicates}")
    print(f"temperature_slope_cells={len(sensitivity_changes)} more_negative={sum(v < -0.02 for v in sensitivity_changes)} more_positive={sum(v > 0.02 for v in sensitivity_changes)} median_change={fmt(__import__('statistics').median(sensitivity_changes) if sensitivity_changes else None)}")
    print(f"normal_rain_rabi_cells={len(normal_rain_trends)} declining={sum(v < 0 for v in normal_rain_trends)} median_slope={fmt(__import__('statistics').median(normal_rain_trends) if normal_rain_trends else None)}")
    print(f"instability_cells={len(instability_changes)} increased_gt_0.01={sum(v > .01 for v in instability_changes)} median_change={fmt(__import__('statistics').median(instability_changes) if instability_changes else None)}")
    print("stress_frequency", early_stress, late_stress)
    print("early_warning", early_warning)
    print("lagged_correlations", lag_results)


if __name__ == "__main__":
    main()
