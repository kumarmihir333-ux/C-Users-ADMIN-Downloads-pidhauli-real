# Universal Global Pattern & Analog Engine

A standalone FastAPI service that converts an event description into a domain-neutral causal fingerprint, normalizes an optional numerical series, retrieves historical analogs with PostgreSQL/pgvector, and asks Gemini to synthesize similarities, divergences, and watch signals.

The requested Gemini 2.5 model IDs and `text-embedding-004` have since been retired. The defaults pin their supported successors explicitly: Gemini 3.5 Flash-Lite for abstraction, Gemini 3.8 Flash for synthesis, and Gemini Embedding 2 at 768 dimensions. This avoids the provider's automatic routing for retired IDs. All model IDs remain configurable. See Google's [model deprecations](https://ai.google.dev/gemini-api/docs/deprecations) and [embedding documentation](https://ai.google.dev/gemini-api/docs/embeddings).

## What it does

1. **Abstracts structure.** Gemini 3.5 Flash-Lite produces a strict JSON fingerprint with an archetype, drivers, feedback loops, bottlenecks, and a proper-noun-free causal narrative.
2. **Normalizes a series.** JSON numbers or CSV values become a 64-point z-score curve plus scale-independent slope and volatility features. Dated CSV rows are sorted by date when a date column is present.
3. **Retrieves and reranks.** The engine retrieves nearest fingerprint embeddings from pgvector. If a query series is present, it reranks with 70% semantic similarity and 30% curve similarity. Curve similarity combines cosine and dynamic time-warping scores with slope and volatility.
4. **Synthesizes a report.** Gemini 3.8 Flash receives only the fingerprint and retrieved evidence. Its candidate IDs are checked against the retrieved records before the API returns event titles, regions, years, scores, outcomes, differences, and watch signals.

The built-in historical seed events are sourced from public reports. Their `time_series_values` are **illustrative stress/adoption proxies**, not measured historical observations. They demonstrate normalization and hybrid ranking only. Scores based on seed curves must not be read as empirical historical comparisons. For decision use, ingest sourced numerical series with documented units and intervals.

## Requirements

- Python 3.11 or newer
- PostgreSQL 15 or newer with the pgvector 0.5+ extension installed and available to the database role
- A Google AI Studio API key with access to the configured Gemini models

The project uses the `google-genai` SDK (`google.genai`), not the retired `google-generativeai` package.

## Local setup

From this folder:

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux
# source .venv/bin/activate
python -m pip install -r requirements.txt
```

Create a PostgreSQL database and ensure pgvector is installed on the server. Copy the sample environment file and set credentials:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` and `DATABASE_URL` in `.env`. For a protected local API, set `API_BEARER_TOKEN` to a secret with at least 32 characters; otherwise it stays open for local development. Generate a token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. The default URL assumes a local database named `pattern_engine` and a local `postgres` role; replace it for your environment. The app enables the `vector` extension and creates missing tables at startup. The database role therefore needs permission to create the extension on first startup, or an administrator must run `CREATE EXTENSION vector;` beforehand.

Start the API:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open the interactive API docs at `http://localhost:8000/docs`. The service requires a working PostgreSQL/pgvector database at startup. Gemini configuration is checked when an ingest or analysis request calls the model.

## Seed the historical knowledge base

From the `pattern-engine` directory, with `.env` configured:

```bash
python scripts/seed_db.py
```

The script is idempotent by `(title, region, year)` and skips records already present. To recompute and update the seed records:

```bash
python scripts/seed_db.py --update-existing
```

Seeding calls the configured embedding model once per event. The seed fingerprints are curated in `seed_data/global_events.json`, so seeding does not require an abstraction call for each record.

## API

### `GET /health`

Checks PostgreSQL connectivity and confirms that the `vector` extension is active. Returns whether the Gemini API key is configured.

### `POST /ingest-history`

Abstracts, embeds, and stores one historical event. Supply either an optional precomputed structural fingerprint or a description to abstract. A numerical series is optional.

```json
{
  "title": "A regional harvest shortfall",
  "region": "Example region",
  "year": 2024,
  "domain": "agriculture",
  "description": "A delayed rainy season reduced planting and tightened local grain availability.",
  "outcome_timeline": {
    "next_30_days": "Traders sourced from neighboring markets.",
    "next_90_days": "New planting and purchases helped stabilize availability.",
    "longer_term": "Irrigation investments increased in exposed areas."
  },
  "time_series_values": [18, 23, 31, 48, 62, 55, 42, 34],
  "source_url": "https://example.org/report"
}
```

### `POST /analyze-pattern`

Accepts context and either a numeric array or CSV text. CSV headers should identify a date/time column and a numeric value column when the file has multiple columns. If value headers are not recognized, the last numeric column is used.

```json
{
  "context": "Delayed rains are reducing planting while input prices are rising and traders are tightening credit.",
  "domain": "agriculture",
  "time_series_values": [22, 25, 34, 48, 63, 69, 57, 43],
  "top_k": 5
}
```

CSV example:

```json
{
  "context": "A local supply disruption is pushing prices higher and slowing replenishment.",
  "csv_data": "date,value\n2024-01-01,12\n2024-02-01,17\n2024-03-01,24",
  "top_k": 5
}
```

The response contains `input_archetype`, `top_analogs`, `actionable_watch_signals`, `scoring_method`, and the normalized query signature when supplied. Each analog has its similarity score, why it matches, documented next-30/90-day outcomes, and transfer risks.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | unset | Google AI Studio API key |
| `DATABASE_URL` | local PostgreSQL URL | PostgreSQL connection string; `postgres://` and `postgresql://` are normalized to psycopg 3 |
| `APP_ENV` | `development` | Set to `production` to require production secrets at startup |
| `API_BEARER_TOKEN` | unset | Optional bearer token locally; at least 32 characters and required in production |
| `GEMINI_FLASH_MODEL` | `gemini-3.5-flash-lite` | Structural abstraction model |
| `GEMINI_SYNTHESIS_MODEL` | `gemini-3.8-flash` | Final analog synthesis model |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-2` | Embedding model; output is set to 768 dimensions |
| `LOG_LEVEL` | `INFO` | Python log level |

## Production notes

- Terminate TLS at a trusted reverse proxy. The optional bearer token protects both write/analysis routes, but this service does not implement user management or tenant isolation.
- Use a managed PostgreSQL deployment with backups, monitoring, and pgvector enabled. The database role must not be a superuser in normal operation; install the extension administratively before deployment if required.
- Schema creation uses SQLAlchemy `create_all` for first-run convenience. Use reviewed migrations (for example, Alembic) for future schema changes and zero-downtime rollouts.
- Configure a strong `API_BEARER_TOKEN`, rate limits, audit retention, and per-tenant data controls before exposing the API publicly. Production mode also requires an explicit database URL and Gemini API key.
- The engine reports pattern analogs, not causal estimates or forecasts. Inspect source records and uncertainty before acting on the report.

## Seed-event sources

The ten source links and curated event notes are kept beside each event in `seed_data/global_events.json`. Sources include NOAA, USDA, FAO, the World Bank, IMF, and U.S. EIA materials.
