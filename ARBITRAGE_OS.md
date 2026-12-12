# Pidhauli Data Collection and Separate Analysis

The Flask website is for collecting, labeling, and reviewing evidence. Its `/dashboard` page links to the field map and the browser-local sample-pack builder; it does not display Ghost Pattern or arbitrage analysis. The separate analysis code remains available for local or cloud runs. Market-signal records use an isolated SQLAlchemy database (`database/arbitrage.sqlite` by default), so they do not alter the existing Pidhauli tables beyond the shared Gemini daily-usage counter.

## Local setup

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

`ADMIN_AUTH_REQUIRED` defaults to `false`, so dashboard write actions are currently public and do not need an admin key. Set it to `true` and configure a random `ADMIN_API_KEY` with at least 32 characters to require the key again. `GEMINI_API_KEY` is optional: the dashboard and seeded example spread work without it, while images, audio, scanned PDF extraction, and Gemini audits need it. Start the existing site as usual:

```powershell
python app.py
```

Open `http://localhost:5000/dashboard`. The first startup creates the arbitrage database and inserts clearly labeled demo market signals and an illustrative spread. Those records are not live offers; they cannot be manually verified or sent as real deal alerts.

### No-cost local harvest schedule

The local Windows option uses Task Scheduler and the existing four-hour interval; it does not require a paid hosting worker. Configure permitted sources once in `.env`, then run:

```powershell
.\scripts\register_local_harvester.ps1
```

The task runs only for the current Windows user while signed in, starts missed runs when available, and writes rotating logs to `database/harvester.log`. The computer must be awake and connected for a run to execute. To run a one-time harvest manually, use `python -m arbitrage_os.ingestion.scheduler --once`. To remove the scheduled task, run `.\scripts\register_local_harvester.ps1 -Unregister`.

The task harvests the built-in PIB feed, Open-Meteo forecasts, optional data.gov.in Agmarknet, and only the RSS/JSON feeds and exact HTML table pages configured in `PUBLIC_SOURCE_FEEDS_JSON` and `PUBLIC_SOURCE_PAGES_JSON`. This is not a crawler for every website: only use public sources you are authorized to collect, and the HTML page collector continues to enforce HTTPS and robots.txt. New sources can be added as feed/page configuration when formats fit, or as a connector in `public_harvesters.py` when they need source-specific API logic.

With the default public-access setting, anyone who can reach the site can run scans, harvest configured sources, ingest files or text, verify signals with an HTTPS evidence link, and read/write deal-operation and outcome records. Do not enter confidential data; operator names are self-entered and are not authenticated identities. Set `ADMIN_AUTH_REQUIRED=true` to restore key protection. `scripts/check_rate_limits.py` smoke-checks the public chat limiter:

```powershell
python scripts/check_rate_limits.py
```

## API routes

The collection page uses source intake, cached-record review, and verification. The separate analysis and operations APIs listed below are not linked from that page.

| Route | Access | Limit | Behavior |
|---|---|---:|---|
| `POST /api/chat` | Public | 10/minute and 60/day per IP | Message content max 800 characters; spends one global Gemini call from the daily budget |
| `GET /arbitrage/scan` | Public | 30/minute per IP | Reads saved calculations only; no scrape or model call |
| `GET /signals` | Public | 30/minute per IP | Reads cached signals only |
| `GET /health` | Public | 30/minute per IP | Local database, signal count, and admin-auth status |
| `GET /calibration-stats` | Public | 30/minute per IP | Reads stored EMA calibration and observed outcomes |
| `POST /arbitrage/scan` | Public by default; optional key | 5/minute per IP | Recalculates market spreads and runs the Gemini auditor when available |
| `POST /ingest/anything` | Public by default; optional key | 5/minute per IP | Text, public HTTPS URL, or PDF/JPEG/PNG/WebP/OGG/MPEG/CSV up to 5 MB |
| `POST /harvest/all` | Public by default; optional key | 5/minute per IP | Fetches configured RSS/JSON feeds, robots-checked HTML tables, data.gov.in Agmarknet and Open-Meteo |
| `POST /log-outcome` | Public by default; optional key | 5/minute per IP | Records outcome feedback and updates EMA calibration |
| `POST /signals/<id>/verify` | Public by default; optional key | 5/minute per IP | Records HTTPS evidence and verifies a non-demo signal |
| `GET/POST /opportunities/<id>/operations` | Public by default; optional key | 30/minute per IP | Reads or records field checks, written rates/fee terms, loading and payment events for a current non-demo opportunity |
| `POST /webhook/telegram` | Telegram secret header | 5/minute per IP | Handles Telegram text and inline outcome buttons |

When `ADMIN_AUTH_REQUIRED=true`, write requests send `X-Admin-Key: <ADMIN_API_KEY>`. Rate-limit and daily Gemini quota responses include JSON and `Retry-After`. CORS allows only `https://pidhauli.in`, `https://www.pidhauli.in`, and `http://localhost` origins including development ports; CORS is not an access-control mechanism.

The daily Gemini circuit breaker is stored atomically in the existing site SQLite database. `MAX_DAILY_GEMINI_CALLS` defaults to 250 globally across chat, signal extraction, and scan auditing. When reached, the API returns HTTP 429 with: “Daily AI assistant quota reached. Please check live cached mandi prices or try again tomorrow.”

## Production configuration

- Public write access is enabled by default for this temporary mode. Anyone can modify records and trigger configured operations; retain rate limits, do not store sensitive data, and set `ADMIN_AUTH_REQUIRED=true` before using the site for trusted or confidential workflows.
- Set a strong `FLASK_SECRET_KEY`. If key protection is enabled, also set a separate `ADMIN_API_KEY` secret. Never commit `.env`.
- Configure `RATELIMIT_STORAGE_URI` to a shared `redis://` or `rediss://` endpoint. Production startup refuses per-process memory-only limiting; `render.yaml` exposes this as a required secret variable.
- Keep `DATA_DIR` on persistent storage. The arbitrage SQLite database and Gemini-call counter need persistence. For a separate scheduler service or multiple app instances, set `ARBITRAGE_DATABASE_URL` to shared PostgreSQL instead of SQLite.
- The app trusts one forwarded client address from its hosting reverse proxy. Keep this deployment behind the expected trusted proxy.
- Configure edge limits/WAF, HTTPS, alerting, and admin-key rotation before public launch.
- For a paid hosted deployment, run one dedicated scheduler with `python -m arbitrage_os.ingestion.scheduler` against the same shared database as the web service. Do not start APScheduler in each Gunicorn worker. The job harvests every `HARVEST_INTERVAL_HOURS` and sends Telegram alerts only for manually verified opportunities at or above the 12% net-margin threshold. For a no-cost local schedule, use the Windows Task Scheduler instructions above instead.

## Data and model behavior

- Seed records and route assumptions are illustrative. Sample quotes, distances, freight, tolls, rail rates, and contacts are placeholders until replaced with actual feeds and written quotes.
- Offers older than `MAX_SIGNAL_AGE_HOURS` (24 by default) are marked stale and excluded from new calculations; stale cached opportunities are hidden. Re-ingest a current quote rather than verifying an old one.
- The default broker fee is 3% of transaction value and is shown separately from the estimated trade surplus. The fee payer and final rate must be agreed in writing before any deal.
- Deal operations capture operator-attributed call/contact notes, physical stock, observed maize moisture/grade, agreed buy/sale prices, freight, fee rate/payer, a written-terms document reference, loading notes, and payment status/amount. Terms confirmation requires both prices, fee rate/payer, and document reference; a stock-verified stage requires positive physically checked stock. Quality values are recorded without assuming a buyer acceptance threshold. The first operational pilot selected is maize from Purnia to Patna.
- Operation records are admin-key protected, but the operator name is self-entered and the key is shared; this is not employee identity or role-based access control. Do not store phone numbers, bank details, or sensitive personal data in notes. Demo and stale opportunities cannot have operation records.
- A backhaul discount is used only when a fresh, manually verified carrier signal matches the corridor and covers the deal quantity. There is no default discount.
- Bihar-wide coverage means all 38 districts across agriculture/backhaul, auctions, and industrial overstock. Purnia → Patna is one pilot corridor, not the scope limit. The directory recognizes all 38 district names during local text extraction, but route coordinates and weather coverage are currently limited to selected hubs; district-wide freight estimates are not yet production-ready.
- `/harvest/all` reads PIB RSS, Open-Meteo forecasts for selected hubs, optional data.gov.in resources, and administrator-configured RSS or JSON URLs in `PUBLIC_SOURCE_FEEDS_JSON`. Configure authorized Bihar-relevant endpoints for DGFT, BAANKNET/MSTC, Vahan, FOIS, and NHAI there; these services do not all expose stable public APIs. Harvested reports and forecasts are context, never auto-verified trade offers.
- Repeated harvests refresh an existing record with the same title/source/URL. Changes to commodity, location, price, quantity, or signal type expire calculations that used the old values and clear any manual verification so the updated record must be checked again.
- Public HTML tables may be configured as exact URLs in `PUBLIC_SOURCE_PAGES_JSON`, with optional `region`, `signal_type`, `price_unit`, `quantity_unit`, and `field_map` values. For the Bihar-first rollout, configure Bihar-scoped pages with `"region":"Bihar"` unless each row provides a mapped state/region column. The fetcher checks the site's `robots.txt`, uses HTTPS without redirects, limits each page to 2 MB and 100 table rows, and fails closed if robots rules are missing or disallow the page. It does not recursively crawl a site, click through links, or fetch linked PDFs; use the existing manual URL/file ingestion for individual public documents.
- The field map's Begusarai–Patna sample builder keeps up to 50 mapped polygons in browser `localStorage` and exports a GeoJSON file; it does not upload field boundaries. Crop labels are user-reported. Run `python -m routes.satellite_sample_collector --input <sample.geojson>` to store Sentinel-2 L2A NDVI observations in `DATA_DIR/pidhauli.db`; repeat with `--watch --interval-hours 24` for a dedicated collector process. Each run inspects up to two latest scenes per field by default, filters scenes above 40% cloud cover, and deduplicates by sample ID and scene ID. Fields are limited to 200 hectares; use a new sample ID if a boundary or crop label changes.
- Field boundaries are not required for an automatic district pilot: `python -m routes.satellite_sample_collector --auto-district-grid --samples-per-district 1` retrieves/caches the Begusarai and Patna administrative boundaries from OpenStreetMap Nominatim, creates deterministic 0.005-degree grid cells, stores observations with `crop_label=unknown`, and exports `DATA_DIR/satellite_sample_observations.csv` plus `DATA_DIR/satellite_sample_cells.geojson`. Both exports include every saved sample cell, including cells without an accepted observation; CSV includes bounding-box center coordinates and GeoJSON preserves the full cell polygon and observation history. The grid cells are checked against the OSM district boundaries, but this does not establish that they are cropland; a land-cover layer and field checks are needed for that. The default is 10 cells per district; up to 100 per district is supported. Use `--max-items 1` to cap each cell to its latest scene, `--csv-output <path>` or `--geojson-output <path>` to choose export paths. The collector does not start Gemini, analysis, alerts, or the arbitrage scheduler. OpenStreetMap data is ODbL-licensed and must be attributed; generated cells are sampling areas, not surveyed field boundaries. NDVI measures greenness only and cannot identify crops or estimate yield, and a small sample does not represent a complete district. Keep the database/cache on persistent storage and do not ingest private visitor boundaries without explicit permission. The current Render Blueprint starts only the web service; do not run the watcher inside Gunicorn workers. Hosted scheduling needs a dedicated worker and shared persistent database.
- To enrich saved grid cells with historical satellite data, run `python -m routes.satellite_sample_history_collector --start-year 2016 --end-year 2025`. It searches Sentinel-2 L2A for each sample and chooses up to one usable scene per calendar month nearest the 15th (trying up to three candidates), with scene cloud cover below 40%; transient raster read errors are retried once. Accepted observations are deduplicated into `DATA_DIR/pidhauli.db`; `satellite_sample_history_2016_2025.csv` includes all 24,000 possible cell-month windows for a 200-cell grid, including missing-scene gaps, and the existing observation CSV and GeoJSON are refreshed. This is a monthly representative-scene series, not a cloud-free monthly composite or every available image; coverage/quality fields must be checked, and cells retain unknown crop labels.
- For seasonal Ganga water extent and nearby greenness around Barh, Mokama, Simaria, and Pidhauli, run `python -m routes.satellite_water_collector`. It searches Sentinel-2 L2A from 2016 through the current date and exports `DATA_DIR/ganga_seasonal_water_greenness.csv` and `DATA_DIR/ganga_seasonal_sites.geojson`. Each site is an approximate 4.5-by-3.9 km rectangle around an OSM town/station point (or the site's Pidhauli map marker); one scene under 40% scene cloud cover closest to each Zaid, Kharif, and Rabi midpoint is summarized per year. NDWI-threshold water area and Sentinel scene-class water area are separate estimates; NDVI is computed only on clear land pixels. The selected Kharif snapshot is not the seasonal maximum, and cloud gaps are recorded. These AOIs are not official Diara/Tal boundaries, the output measures surface-water extent rather than water level, and NDVI does not identify crop type or yield. Monsoon radar data, official water gauges, and ground verification would be needed to estimate inundation more reliably or water height.
- Example (replace the placeholder with a page you are authorized to access):
  ```json
  [{"name":"Authorized Bihar mandi table","url":"https://your-authorized-source.example/markets","region":"Bihar","signal_type":"market_price","field_map":{"commodity":"Commodity","location":"Market","price_inr_per_quintal":"Modal Price","observed_at":"Date"}}]
  ```
  `PUBLIC_SOURCE_PAGES_JSON` accepts at most 25 entries. `field_map` maps internal fields to exact table-column names; prefer explicit per-tonne or per-quintal price fields so units are unambiguous. Generic `price` needs `price_unit`. Only static HTML tables are parsed.
- Site terms still apply even where `robots.txt` allows access. OLX's listing/API paths and several IndiaMART/TradeIndia search or lead paths are disallowed by their current robots rules; do not scrape those paths. Prefer official/licensed APIs or an authorized feed. Public pages without a clear offer/demand type are stored as context, not executable supply or buyer signals.
- Configured JSON records retain source observation timestamps; the harvester does not make old quotes fresh. Actionable records without a source timestamp are marked stale and excluded until a current, dated quote is ingested. Explicit per-quintal prices are normalized to INR/tonne.
- Agmarknet mandi prices are normalized from INR/quintal to INR/tonne. A mandi observation alone is never treated as buyer demand. Matching needs distinct supply and buyer-demand signals.
- Ghost-pattern rules remain in `arbitrage_os/engine/gap_analysis.py` for separate local/cloud analysis and are not exposed by the website dashboard. They are evidence contrasts, not predicted or confirmed deals; price dispersion is not arbitrage profit, and forecast divergence does not establish crop or price impact.
- Route calculations use the explicit assumptions in `arbitrage_os/data/eastern_india_network.json`, OSRM when available, and an approximate distance fallback. They cannot know every route rule or current tariff. Confirm route, truck/rake availability, freight, toll, GST, mandi cess, grade, shrinkage, broker fee, insurance, finance, loading/unloading, payment risk, and counterparty.
- User-submitted signals begin unverified with low trust. Admin evidence is required for verified status. Seeded examples are permanently excluded from verified deal alerts.
- Gemini extraction and risk review are aids; server-side arithmetic remains authoritative. The auditor cannot upgrade demo data into a real deal. Gemini requests are counted before calls to prevent concurrent usage overshooting the cap.
- The original request named Gemini 2.5, but those API IDs are retired as of December 1, 2026 and now route to successor models. Defaults use `gemini-3.5-flash-lite` for extraction and `gemini-3.8-flash` for audit. See Google's [model deprecations](https://ai.google.dev/gemini-api/docs/deprecations) and [official Python SDK](https://googleapis.github.io/python-genai/).

The website is a data collection and review tool. Separate analysis code is not financial, legal, logistics, or agricultural advice. No seed data is a current quote.
