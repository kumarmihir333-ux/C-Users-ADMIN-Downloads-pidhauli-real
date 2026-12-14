# Research follow-up: observation quality and exact weather lags (2016-2025)

Reproducible supplementary analysis of the local satellite and weather CSVs. This is descriptive screening, not a crop classification, causal estimate, or validated forecast.

## 1. Is the 2020-to-2025 NDVI drop present in high-quality matched observations?

The comparison pairs each grid and calendar month across both years. The strict subset keeps pairs where both observations are labelled `good`.

| Comparison | Matched cell-month pairs | Mean 2020 NDVI | Mean 2025 NDVI | Mean change (2025-2020) | Pairs lower in 2025 |
|---|---:|---:|---:|---:|---:|
| all observed | 1,828 | 0.452 | 0.259 | -0.193 | 93.9% |
| both good | 955 | 0.465 | 0.288 | -0.177 | 95.9% |

## 2. Annual means by observation quality

Changes in the share of observations marked `good` can alter year-to-year sample composition. These means are not themselves quality-corrected estimates.

| Year | Observed records | Good records | Good share | All-observed mean NDVI | Good-only mean NDVI |
|---:|---:|---:|---:|---:|---:|
| 2016 | 854 | 423 | 49.5% | 0.320 | 0.362 |
| 2017 | 1,310 | 685 | 52.3% | 0.371 | 0.376 |
| 2018 | 1,834 | 1,004 | 54.7% | 0.346 | 0.400 |
| 2019 | 2,033 | 1,057 | 52.0% | 0.360 | 0.384 |
| 2020 | 1,972 | 1,110 | 56.3% | 0.447 | 0.475 |
| 2021 | 1,980 | 881 | 44.5% | 0.386 | 0.419 |
| 2022 | 2,013 | 1,526 | 75.8% | 0.285 | 0.279 |
| 2023 | 2,315 | 1,904 | 82.2% | 0.268 | 0.277 |
| 2024 | 1,915 | 1,562 | 81.6% | 0.264 | 0.272 |
| 2025 | 2,130 | 1,745 | 81.9% | 0.257 | 0.269 |

## 3. Seasonal weather associations with calendar-exact 0-2 month lags

For each quality setting, NDVI is converted to a grid-specific calendar-month anomaly. Those anomalies are averaged within unique ERA5 point/months, so a shared weather observation is not duplicated once per nearby sample grid. Rainfall and mean temperature are calendar-month z-scores. Lag 1 and lag 2 use the actual preceding calendar month(s), including year boundaries.

| Observation filter | Season of NDVI | Weather lead/lag | Unique point-months (n) | Rain z Pearson r | Rain z Spearman rho | Temp z Pearson r | Temp z Spearman rho |
|---|---|---:|---:|---:|---:|---:|---:|
| All observed | Monsoon (Jun-Oct) | 0 month(s) before NDVI | 721 | -0.010 | -0.063 | -0.171 | -0.166 |
| All observed | Monsoon (Jun-Oct) | 1 month(s) before NDVI | 721 | 0.135 | 0.074 | -0.255 | -0.272 |
| All observed | Monsoon (Jun-Oct) | 2 month(s) before NDVI | 721 | 0.235 | 0.190 | -0.314 | -0.321 |
| All observed | Rabi (Nov-Mar) | 0 month(s) before NDVI | 832 | 0.049 | 0.022 | 0.081 | 0.084 |
| All observed | Rabi (Nov-Mar) | 1 month(s) before NDVI | 832 | 0.016 | 0.026 | -0.203 | -0.167 |
| All observed | Rabi (Nov-Mar) | 2 month(s) before NDVI | 817 | -0.027 | -0.003 | -0.114 | -0.122 |
| All observed | Summer (Apr-May) | 0 month(s) before NDVI | 361 | 0.212 | 0.273 | -0.287 | -0.328 |
| All observed | Summer (Apr-May) | 1 month(s) before NDVI | 361 | 0.384 | 0.299 | -0.291 | -0.275 |
| All observed | Summer (Apr-May) | 2 month(s) before NDVI | 361 | 0.241 | 0.187 | -0.191 | -0.122 |
| Good only | Monsoon (Jun-Oct) | 0 month(s) before NDVI | 617 | 0.061 | -0.012 | -0.289 | -0.273 |
| Good only | Monsoon (Jun-Oct) | 1 month(s) before NDVI | 617 | 0.170 | 0.058 | -0.312 | -0.292 |
| Good only | Monsoon (Jun-Oct) | 2 month(s) before NDVI | 617 | 0.301 | 0.231 | -0.390 | -0.369 |
| Good only | Rabi (Nov-Mar) | 0 month(s) before NDVI | 701 | 0.032 | 0.039 | 0.037 | 0.046 |
| Good only | Rabi (Nov-Mar) | 1 month(s) before NDVI | 701 | 0.098 | 0.109 | -0.122 | -0.084 |
| Good only | Rabi (Nov-Mar) | 2 month(s) before NDVI | 686 | -0.049 | -0.018 | -0.129 | -0.146 |
| Good only | Summer (Apr-May) | 0 month(s) before NDVI | 351 | 0.245 | 0.328 | -0.345 | -0.401 |
| Good only | Summer (Apr-May) | 1 month(s) before NDVI | 351 | 0.412 | 0.294 | -0.311 | -0.275 |
| Good only | Summer (Apr-May) | 2 month(s) before NDVI | 351 | 0.211 | 0.144 | -0.141 | -0.070 |

## Interpretation and next work

- The matched 2020/2025 comparison addresses unequal location/month coverage, while the good-only filter checks the strongest available observation-quality subset. Neither removes sensor/processing changes, land-cover conversion, or crop-mix changes.
- Correlations are summaries of a small set of coarse weather point-months over only ten years. They are descriptive; this report does not calculate conventional p-values or claim causal weather effects.
- The analysis does not label any grid as wheat or another crop. Crop-specific findings still require field labels or official crop-cutting/yield records.
- The existing report's district-year APY join remains open: no complete, normalized district x crop x season x year source table is currently present in this repository's research files. Once added, link Begusarai/Patna production and yield separately from satellite indicators and record source versions.
- The report's water-to-grid join also remains open because the four-location water panel lacks verified spatial polygons/coordinates and a documented alignment with the sample grids.

Source files: `database/satellite_sample_history_2016_2025.csv`, `database/satellite_sample_weather_history_2016_2025.csv`, and `database/satellite_sample_cells.geojson`.
