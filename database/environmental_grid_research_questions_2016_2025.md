# Environmental grid research screen (2016–2025)

- Satellite windows: 24,000; usable paired NDVI/weather rows: 18,356.
- Unique satellite cells: 200; distinct ERA5 point-month coordinates: 19.
- Conflicting duplicate ERA5 values for the same point/month: 0.
- NDVI is anomaly from each satellite cell’s calendar-month 2016–2025 mean. Rain and temperature are standardized anomalies from each ERA5 point’s calendar-month baseline.
- Early/late comparison uses 2016–2020 vs 2021–2025. All results are exploratory; no causal or crop-specific interpretation is justified by unlabeled cells.

## 1. Are grids becoming more temperature-sensitive?

Per-cell slopes of NDVI anomaly on temperature anomaly were estimated separately in each half (at least 12 observations per half). 186 cells qualified; 35 had a more negative slope change below −0.02, 5 had a more positive change above +0.02. Median late-minus-early slope change: -0.008.
This is a screening comparison, not proof that sensitivity changed: each half contains only five years and weather repeats across many cells.

## 2. Does similar rainfall produce different vegetation responses across years?

Within the same cell, calendar month, and 0.5-standard-deviation rainfall-anomaly band, 1577 groups had at least three observations. Median within-band NDVI-anomaly standard deviation was 0.063. This indicates how much NDVI varied under broadly similar rainfall; it does not isolate rainfall from temperature, management, or crop differences.

## 3. NDVI trend in rabi months with near-normal rainfall

124 cells had at least five rabi years with at least one near-normal-rainfall month in each qualifying year (|rain z| ≤ 0.5). 87 had a negative NDVI-anomaly trend. Median slope: -0.006 NDVI anomaly/year.
A downward candidate under normal rainfall may reflect heat, crop/land-cover change, irrigation, or observation differences; it is not evidence of a specific cause.

## 4. Are grids becoming more environmentally unstable?

Using annual standard deviation of monthly NDVI anomalies, 186 cells had enough data in both halves. 13 increased by more than 0.01; 130 decreased by more than 0.01. Median change in annual NDVI variability (late minus early): -0.018.
This metric measures variability in greenness anomalies, not all forms of environmental instability.

## 5. Are weather stress events becoming more frequent?

Stress thresholds are calendar-month ERA5 anomalies: dry ≤ −1 SD, hot ≥ +1 SD; dry-or-hot counts months meeting either threshold. Rates are computed once per distinct ERA5 point, not once per satellite cell.
| Event | 2016–2020 mean monthly rate | 2021–2025 mean monthly rate | Linear rate change/year |
|---|---:|---:|---:|
| Dry | 0.073 | 0.067 | -0.004 |
| Hot | 0.180 | 0.177 | -0.001 |
| Dry or hot | 0.222 | 0.218 | -0.003 |

These rates use a short, decade-specific baseline. They are descriptive and cannot establish a long-term climate trend.

## 6. Which cells look more resilient in dry/hot months?

For each cell, the screen compares mean NDVI anomaly in dry-or-hot months (rain ≤ −1 SD or temperature ≥ +1 SD) with months when both variables are near baseline (|z| < 0.5). A less-negative or positive difference is a candidate resilience signal, not a causal estimate.
| Candidate cell | Stress minus normal NDVI anomaly | Stress months | Normal-weather months |
|---|---:|---:|---:|
| BEG-AUTO-26b98f2e7f0e | 0.111 | 12 | 14 |
| BEG-AUTO-99c51e2d7ffd | 0.088 | 22 | 13 |
| PAT-AUTO-a0c552bdd84c | 0.075 | 14 | 7 |
| PAT-AUTO-31ed16571a75 | 0.065 | 20 | 18 |
| BEG-AUTO-b29fe02736af | 0.065 | 24 | 10 |
| PAT-AUTO-6a0d0d87ea8c | 0.063 | 17 | 16 |
| PAT-AUTO-86de5752d4e9 | 0.060 | 18 | 17 |
| BEG-AUTO-b7de649da3cc | 0.058 | 22 | 13 |
| PAT-AUTO-3e24f8d8f6e3 | 0.058 | 14 | 13 |
| BEG-AUTO-fbe9a911a9af | 0.055 | 21 | 13 |

## 7. Can these indicators provide early warning?

| Prior dry-or-hot exposure | Event months | Mean NDVI anomaly after exposure | Normal-weather control months | Mean NDVI anomaly after control |
|---|---:|---:|---:|---:|
| 1 month(s) earlier | 406 | -0.016 | 243 | -0.007 |
| 2 month(s) earlier | 432 | -0.028 | 212 | -0.016 |

The table shows an association useful for hypothesis screening, not a validated warning system. A warning model needs crop-labelled outcomes and out-of-year validation.

## Files and limits

Per-cell metrics: `environmental_grid_metrics_2016_2025.csv`. The 200 satellite cells are spatially unique, but nearby cells share one of a small number of coarse ERA5 locations. Repeated weather, spatial dependence, only ten years, missing cloudy satellite months, and unknown crops constrain inference. Avoid p-values or causal claims from these screens.
