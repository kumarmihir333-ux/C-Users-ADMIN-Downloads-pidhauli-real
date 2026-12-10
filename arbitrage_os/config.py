from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "database")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
_default_db = f"sqlite:///{(DATA_DIR / 'arbitrage.sqlite').as_posix()}"
DATABASE_URL = os.getenv("ARBITRAGE_DATABASE_URL", _default_db)
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.removeprefix("postgres://")
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.removeprefix("postgresql://")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Gemini 2.5 API names are retired and automatically route to these successor models.
GEMINI_EXTRACTION_MODEL = os.getenv("GEMINI_EXTRACTION_MODEL", "gemini-3.5-flash-lite")
GEMINI_AUDIT_MODEL = os.getenv("GEMINI_AUDIT_MODEL", "gemini-3.8-flash")
DATA_GOV_API_KEY = os.getenv("DATA_GOV_API_KEY", "").strip()
DATA_GOV_MANDI_RESOURCE_ID = os.getenv("DATA_GOV_MANDI_RESOURCE_ID", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
API_BEARER_TOKEN = os.getenv("API_BEARER_TOKEN", "").strip()
DIESEL_PRICE_INR = float(os.getenv("DIESEL_PRICE_INR", "92"))
OSRM_BASE_URL = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
HARVEST_INTERVAL_HOURS = max(1, int(os.getenv("HARVEST_INTERVAL_HOURS", "4")))
MAX_UPLOAD_BYTES = min(5 * 1024 * 1024, max(1024, int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))))
MAX_SIGNAL_AGE_HOURS = max(1, int(os.getenv("MAX_SIGNAL_AGE_HOURS", "24")))
ALERT_MIN_NET_MARGIN_PCT = float(os.getenv("ALERT_MIN_NET_MARGIN_PCT", "12"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
APP_ENV = os.getenv("APP_ENV", "development").lower()


def configured_feeds() -> dict[str, str]:
    """Optional administrator-configured public JSON/RSS feed URLs by source name."""
    import json

    raw = os.getenv("PUBLIC_SOURCE_FEEDS_JSON", "{}").strip() or "{}"
    try:
        feeds = json.loads(raw)
        if not isinstance(feeds, dict):
            raise ValueError
        return {str(k)[:80]: str(v)[:2000] for k, v in feeds.items() if isinstance(v, str)}
    except (ValueError, TypeError):
        return {}


def configured_public_pages() -> list[dict]:
    """Optional exact public HTML table pages with explicit column mappings."""
    import json

    raw = os.getenv("PUBLIC_SOURCE_PAGES_JSON", "[]").strip() or "[]"
    pages = json.loads(raw)
    if not isinstance(pages, list):
        raise ValueError("PUBLIC_SOURCE_PAGES_JSON must be a JSON array.")
    if len(pages) > 25:
        raise ValueError("PUBLIC_SOURCE_PAGES_JSON supports at most 25 page sources.")
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("name"), str) or not isinstance(page.get("url"), str):
            raise ValueError("Each public page source requires string name and url fields.")
        if not isinstance(page.get("field_map", {}), dict):
            raise ValueError("Each public page source field_map must be a JSON object.")
        if "region" in page and not isinstance(page["region"], str):
            raise ValueError("Each public page source region must be a string.")
    return pages
