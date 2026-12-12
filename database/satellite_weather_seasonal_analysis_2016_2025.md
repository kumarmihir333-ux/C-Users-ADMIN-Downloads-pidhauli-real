# Seasonal and extreme-weather correlation screen (2016–2025)

- Satellite monthly windows: 24,000 across 200 cells.
- Usable NDVI/weather joins: 18,356 cell-month rows.
- Distinct ERA5 grid points: 19.
- ERA5 duplicates inconsistent within a grid point/month: 0.
- NDVI anomaly: cell NDVI minus that cell's 2016–2025 average for the same calendar month.
- Weather anomaly/z-score: ERA5 variable minus the same grid point/calendar-month 2016–2025 average; z-score uses that group’s standard deviation.
- Seasonal labels are broad calendar groupings only; they do not label the unknown grid cells as crops.

## Seasonal correlations

Pearson and Spearman correlations pair aggregated grid-point NDVI anomalies with same-month or prior-month weather anomalies. `n` is the number of grid-point/month pairs; no significance tests are reported because the time and weather grids are serially and spatially dependent.

| Season | Pairing | n | Rain Pearson | Rain Spearman | Temp Pearson | Temp Spearman |
|---|---:|---:|---:|---:|---:|---:|
| Kharif/monsoon (Jun-Oct) | Same month | 721 | 0.023 | -0.044 | -0.265 | -0.206 |
| Kharif/monsoon (Jun-Oct) | Weather 1 month earlier | 721 | 0.084 | 0.055 | -0.278 | -0.273 |
| Rabi/winter (Nov-Mar) | Same month | 832 | 0.056 | 0.011 | 0.072 | 0.073 |
| Rabi/winter (Nov-Mar) | Weather 1 month earlier | 832 | -0.019 | 0.055 | -0.223 | -0.184 |
| Zaid/summer (Apr-May) | Same month | 361 | 0.169 | 0.341 | -0.277 | -0.334 |
| Zaid/summer (Apr-May) | Weather 1 month earlier | 361 | 0.350 | 0.238 | -0.336 | -0.278 |

## Extreme-month comparison

Dry/wet/hot events are months at least 1 standard deviation below/above each grid point’s calendar-month baseline. Controls are months within 0.5 standard deviations of that baseline. Values are mean NDVI anomalies at the event month and following months, not causal effects.

| Event | NDVI timing | Event n | Event mean NDVI anomaly | Control n | Control mean NDVI anomaly | Difference |
|---|---:|---:|---:|---:|---:|---:|
| Dry month | +0 month(s) | 123 | 0.019 | 613 | -0.016 | 0.036 |
| Dry month | +1 month(s) | 120 | -0.003 | 619 | -0.015 | 0.011 |
| Dry month | +2 month(s) | 142 | -0.021 | 575 | -0.010 | -0.010 |
| Wet month | +0 month(s) | 363 | 0.012 | 613 | -0.016 | 0.028 |
| Wet month | +1 month(s) | 385 | 0.022 | 619 | -0.015 | 0.036 |
| Wet month | +2 month(s) | 356 | 0.019 | 575 | -0.010 | 0.029 |
| Hot month | +0 month(s) | 320 | -0.003 | 656 | 0.003 | -0.006 |
| Hot month | +1 month(s) | 332 | -0.018 | 606 | -0.003 | -0.014 |
| Hot month | +2 month(s) | 341 | -0.030 | 595 | -0.004 | -0.026 |

## Interpretation limits

These are exploratory descriptive comparisons. The ten-year baseline is short for defining climate extremes; ERA5 is coarser than individual fields; some cells share identical weather inputs; and NDVI can represent non-crop vegetation or land-cover changes. Do not infer a crop-specific response or causality from these results. Confirm any candidate signal with crop identities and independent yield/field records before presenting it as a finding.
