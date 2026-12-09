# Pidhauli Market Intelligence

The arbitrage and market-signal workspace is integrated into the existing Flask site. It uses an isolated SQLAlchemy database (`database/arbitrage.sqlite` by default), so it does not alter the existing Pidhauli tables beyond the shared Gemini daily-usage counter. The dashboard is at `/dashboard` and links back to the field map.

## Local setup

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a random `ADMIN_API_KEY` with at least 32 characters in `.env`. `GEMINI_API_KEY` is optional: the dashboard and seeded example spread work without it, while images, audio, scanned PDF extraction, and Gemini audits need it. Start the existing site as usual:

```powershell
python app.py
```

Open `http://localhost:5000/dashboard`. The first startup creates the arbitrage database and inserts clearly labeled demo market signals and an illustrative spread. Those records are not live offers; they cannot be manually verified or sent as real deal alerts.

Enter the admin key in **Admin access** to run scans, harvest configured public sources, ingest files or text, verify signals with an HTTPS evidence link, and record outcomes. The key is stored only in the current browser tab. `scripts/check_rate_limits.py` smoke-checks the public chat limiter:

```powershell
python scripts/check_rate_limits.py
```

## API routes

| Route | Access | Limit | Behavior |
|---|---|---:|---|
| `POST /api/chat` | Public | 10/minute and 60/day per IP | Message content max 800 characters; spends one global Gemini call from the daily budget |
| `GET /arbitrage/scan` | Public | 30/minute per IP | Reads saved calculations only; no scrape or model call |
| `GET /signals` | Public | 30/minute per IP | Reads cached signals only |
| `GET /health` | Public | 30/minute per IP | Local database and integration status |
| `GET /calibration-stats` | Public | 30/minute per IP | Reads stored EMA calibration and observed outcomes |
| `POST /arbitrage/scan` | `X-Admin-Key` | 5/minute per IP | Recalculates market spreads and runs the Gemini auditor when available |
| `POST /ingest/anything` | `X-Admin-Key` | 5/minute per IP | Text, public HTTPS URL, or PDF/JPEG/PNG/WebP/OGG/MPEG/CSV up to 5 MB |
| `POST /harvest/all` | `X-Admin-Key` | 5/minute per IP | Fetches configured public RSS/JSON feeds, data.gov.in Agmarknet and Open-Meteo |
| `POST /log-outcome` | `X-Admin-Key` | 5/minute per IP | Records outcome feedback and updates EMA calibration |
| `POST /signals/<id>/verify` | `X-Admin-Key` | 5/minute per IP | Records HTTPS evidence and verifies a non-demo signal |
| `GET/POST /opportunities/<id>/operations` | `X-Admin-Key` | 30/minute per IP | Reads or records field checks, written rates/fee terms, loading and payment events for a current non-demo opportunity |
| `POST /webhook/telegram` | Telegram secret header | 5/minute per IP | Handles Telegram text and inline outcome buttons |

Admin write requests send `X-Admin-Key: <ADMIN_API_KEY>`. Rate-limit and daily Gemini quota responses include JSON and `Retry-After`. CORS allows only `https://pidhauli.in`, `https://www.pidhauli.in`, and `http://localhost` origins including development ports.

The daily Gemini circuit breaker is stored atomically in the existing site SQLite database. `MAX_DAILY_GEMINI_CALLS` defaults to 250 globally across chat, signal extraction, and scan auditing. When reached, the API returns HTTP 429 with: “Daily AI assistant quota reached. Please check live cached mandi prices or try again tomorrow.”

## Production configuration

- Set strong, separate `FLASK_SECRET_KEY` and `ADMIN_API_KEY` secrets. Never commit `.env`.
- Configure `RATELIMIT_STORAGE_URI` to a shared `redis://` or `rediss://` endpoint. Production startup refuses per-process memory-only limiting; `render.yaml` exposes this as a required secret variable.
- Keep `DATA_DIR` on persistent storage. The arbitrage SQLite database and Gemini-call counter need persistence. For a separate scheduler service or multiple app instances, set `ARBITRAGE_DATABASE_URL` to shared PostgreSQL instead of SQLite.
- The app trusts one forwarded client address from its hosting reverse proxy. Keep this deployment behind the expected trusted proxy.
- Configure edge limits/WAF, HTTPS, alerting, and admin-key rotation before public launch.
- Run one dedicated scheduler with `python -m arbitrage_os.ingestion.scheduler`. Do not start APScheduler in each Gunicorn worker. The job harvests every `HARVEST_INTERVAL_HOURS` and sends Telegram alerts only for manually verified opportunities at or above the 12% net-margin threshold.

## Data and model behavior

- Seed records and route assumptions are illustrative. Sample quotes, distances, freight, tolls, rail rates, and contacts are placeholders until replaced with actual feeds and written quotes.
- Offers older than `MAX_SIGNAL_AGE_HOURS` (24 by default) are marked stale and excluded from new calculations; stale cached opportunities are hidden. Re-ingest a current quote rather than verifying an old one.
- The default broker fee is 3% of transaction value and is shown separately from the estimated trade surplus. The fee payer and final rate must be agreed in writing before any deal.
- Deal operations capture operator-attributed call/contact notes, physical stock, observed maize moisture/grade, agreed buy/sale prices, freight, fee rate/payer, a written-terms document reference, loading notes, and payment status/amount. Terms confirmation requires both prices, fee rate/payer, and document reference; a stock-verified stage requires positive physically checked stock. Quality values are recorded without assuming a buyer acceptance threshold. The first operational pilot selected is maize from Purnia to Patna.
- Operation records are admin-key protected, but the operator name is self-entered and the key is shared; this is not employee identity or role-based access control. Do not store phone numbers, bank details, or sensitive personal data in notes. Demo and stale opportunities cannot have operation records.
- A backhaul discount is used only when a fresh, manually verified carrier signal matches the corridor and covers the deal quantity. There is no default discount.
- The illustrative route network currently covers eight hubs, not all 38 Bihar districts.
- `/harvest/all` reads PIB RSS, Open-Meteo forecasts, optional data.gov.in resources, and administrator-configured RSS or JSON URLs in `PUBLIC_SOURCE_FEEDS_JSON`. Configure authorized endpoints for DGFT, BAANKNET/MSTC, Vahan, FOIS, and NHAI there; these services do not all expose stable public APIs. Harvested reports and forecasts are context, never auto-verified trade offers.
- Configured JSON records retain source observation timestamps; the harvester does not make old quotes fresh. Actionable records without a source timestamp are marked stale and excluded until a current, dated quote is ingested. Explicit per-quintal prices are normalized to INR/tonne.
- Agmarknet mandi prices are normalized from INR/quintal to INR/tonne. A mandi observation alone is never treated as buyer demand. Matching needs distinct supply and buyer-demand signals.
- Route calculations use the explicit assumptions in `arbitrage_os/data/eastern_india_network.json`, OSRM when available, and an approximate distance fallback. They cannot know every route rule or current tariff. Confirm route, truck/rake availability, freight, toll, GST, mandi cess, grade, shrinkage, broker fee, insurance, finance, loading/unloading, payment risk, and counterparty.
- User-submitted signals begin unverified with low trust. Admin evidence is required for verified status. Seeded examples are permanently excluded from verified deal alerts.
- Gemini extraction and risk review are aids; server-side arithmetic remains authoritative. The auditor cannot upgrade demo data into a real deal. Gemini requests are counted before calls to prevent concurrent usage overshooting the cap.
- The original request named Gemini 2.5, but those API IDs are retired as of December 1, 2026 and now route to successor models. Defaults use `gemini-3.5-flash-lite` for extraction and `gemini-3.8-flash` for audit. See Google's [model deprecations](https://ai.google.dev/gemini-api/docs/deprecations) and [official Python SDK](https://googleapis.github.io/python-genai/).

This is a discovery and calibration tool, not financial, legal, logistics, or agricultural advice. No seed data is a current quote.
