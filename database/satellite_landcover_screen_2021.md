# Satellite grid land-cover screen (2021)

## What was checked

The 200 automatic satellite grid cells (100 each in Patna and Begusarai) were compared with the ESA WorldCover 2021 10 m land-cover map. For each cell, the attached CSV records the share of classified pixels in each land-cover class, including cropland and built-up. The screen was also compared with the existing monthly Sentinel-2 NDVI series for a broad winter-green-up / spring-decline pattern.

## Results

- 146 of 200 cells have at least 50% of classified area mapped as cropland in 2021; 117 have at least 70%.
- 86 cells have no pixels mapped as built-up; 141 have at most 5% built-up.
- 118 cells have both at least 50% mapped cropland and at most 5% built-up.
- 131 cells have both at least 50% mapped cropland and the broad winter-rise/spring-decline NDVI pattern. Of those, 109 also have at most 5% mapped built-up.

These are cell-level screening results, not field-boundary determinations. “No built-up pixels” by itself does not establish farmland: a cell may contain water, trees, grass, or bare land. Cropland classification is stronger evidence of agricultural use, while the seasonal NDVI pattern is supporting evidence. Neither establishes a specific crop such as wheat or proves the land use in every year from 2016–2025. Crop labels therefore remain unverified.

## Data

- Per-cell percentages: [`satellite_sample_landcover_esa_worldcover_2021.csv`](satellite_sample_landcover_esa_worldcover_2021.csv)
- Source: [ESA WorldCover 2021 product manual](https://worldcover2021.esa.int/data/docs/WorldCover_PUM_V2.0.pdf), which defines the 10 m land-cover classes, including cropland and built-up.
