# Selected-field Sentinel-1 crop-structure experiment

**Field:** `CUSTOM-9854B23F4E974486`  
**Footprint:** saved field near Pidhauli, Begusarai  
**Period:** 2024-12-15 through 2026-10-10  
**Data:** Microsoft Planetary Computer Sentinel-1 RTC VV/VH, descending relative orbit 121

## Collection

- 103 Sentinel-1 VV/VH scenes intersected the field across both ascending and descending viewing geometries.
- To make the first comparison more consistent, the analysis retained the 52 scenes from one descending relative orbit (121); all 52 were read successfully.
- The field contained 31 valid 10 m pixels in every retained scene.
- VV and VH were summarized as field medians. Linear gamma0 backscatter was also converted to dB. `dual_pol_rvi_median` and the VH/VV ratio are structural-response indicators, not plant-height measurements.
- Thirty radar scenes had a Sentinel-2 observation within three days.

## Signals observed

| Period | Sentinel-1 scenes | NDVI mean | VH backscatter mean | Dual-pol RVI mean |
|---|---:|---:|---:|---:|
| Dec 2024–Mar 2025 (winter growth) | 9 | 0.444 | -14.32 dB | 0.658 |
| Apr–Jun 2025 (dry-down) | 7 | 0.302 | -15.00 dB | 0.737 |
| Aug–Sep 2025 (monsoon growth) | 5 | 0.469 | -12.51 dB | 0.896 |
| Dec 2025–Mar 2026 (winter growth) | 8 | 0.339 | -13.49 dB | 0.865 |
| Apr–Jun 2026 (dry-down) | 7 | 0.229 | -16.16 dB | 0.698 |
| Aug–Sep 2026 (monsoon growth) | 5 | 0.410 | -12.97 dB | 0.854 |

Across the 30 near-date Sentinel-1/Sentinel-2 pairs, NDVI and VH backscatter had a descriptive Pearson correlation of **r = 0.64**. The monsoon periods had stronger VH backscatter than the winter dry-down periods, consistent with a denser or more structurally developed canopy during those dates.

## Interpretation

Radar adds a canopy-structure signal that optical NDVI alone did not provide. It supports the inference that the field goes through distinct seasonal growth cycles and that canopy structure increases during the monsoon growth period.

This does **not** yet identify crop height in metres or separate maize from wheat. Sentinel-1 backscatter also responds to water in the soil and plants, irrigation/rain, crop stage, field geometry, and sensor/platform differences. Thirty-one 10 m pixels are useful for an experiment but give limited spatial replication in a small field. The NDVI/VH relationship is descriptive and partly reflects shared seasonal growth, not independent proof of crop identity.

## Crop prediction status

The seasonal evidence remains compatible with a rabi crop followed by a monsoon crop. The previous low-confidence ranking—**rabi maize slightly ahead of wheat**—does not change. To test whether height improves this ranking, the next useful evidence is a few dated plant-height measurements (for example, 5 representative plants on 2–3 dates), plus the farmer-reported crop and sowing/harvest dates. Those observations would let us check whether a radar-derived structure curve tracks actual crop height in this field.

## Reproduction

```powershell
python -u -m scripts.collect_selected_field_s1 --workers 3
```

Raw scene summaries are in `database/selected_field_s1_observations.json`; collection code is in `scripts/collect_selected_field_s1.py`.
