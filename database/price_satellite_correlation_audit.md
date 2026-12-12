# Existing crop price data vs satellite and weather history

## Finding

There is not enough dated crop-price data in the project to estimate a valid correlation with NDVI, rainfall, or temperature. This is a data limitation, not evidence that the variables are uncorrelated.

## Data available in the local project database

- Crop prices: **5 records**, all stamped **2026-11-11 01:00**; historical price import jobs: **0**.
- The five records are single displayed values for wheat (₹2,425/qtl), maize (₹2,180/qtl), potato (₹1,450/qtl), mustard (₹5,675/qtl), and lentil (₹6,480/qtl).
- Each price row has a seven-number `trend_data` string, but no dates, frequency, unit, source, or definition of the values. It cannot be joined safely to a calendar series.
- Satellite and monthly weather history cover **2016–2025**. The single price timestamp is outside that historical interval, and the price records do not contain a field or grid-cell location at a matching spatial scale.
- No dated arrivals or MSP time series are present in the local project database.

## Correlation result

**No defensible price–NDVI, price–rainfall, or price–temperature coefficient can be calculated from the current price table.** Pairing these five cross-crop snapshots with the 200 grid cells or 24,000 monthly weather rows would create pseudo-replication and mix different commodities, markets, and time periods. The seven-point trend strings also cannot be treated as daily or weekly observations without their missing date axis and source definition.

## Minimum data needed for the next analysis

Add dated market observations with at least: commodity/crop, market/APMC, observation date, modal price (and min/max if available), arrivals/quantity, unit, and source. To compare against satellite and weather, aggregate NDVI, rainfall, and temperature to the crop's relevant harvest/marketing season and a matched district or market catchment. Treat MSP as a separate policy series and distinguish it from observed mandi prices. With only two districts, report uncertainty and avoid causal claims.
