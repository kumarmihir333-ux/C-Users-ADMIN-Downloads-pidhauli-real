import os
import re
import secrets
import sqlite3
import time
from dotenv import load_dotenv
from flask import Flask, jsonify
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('DATA_DIR') or os.path.join(BASE_DIR, 'database')
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, 'pidhauli.db')
SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'schema.sql')
SATELLITE_SAMPLE_SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'satellite_samples.sql')
CROP_OBSERVATIONS_SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'crop_observations.sql')
FARMER_SALE_REPORTS_SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'farmer_sale_reports.sql')
SATELLITE_ANALYSIS_JOBS_SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'satellite_analysis_jobs.sql')
SATELLITE_CROP_DATA_SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'satellite_crop_data.sql')
PLANETARY_COMPUTER_STAC_URL = 'https://planetarycomputer.microsoft.com/api/stac/v1'

app = Flask(__name__)
secret_key = os.getenv('FLASK_SECRET_KEY')
if os.getenv('APP_ENV') == 'production' and (
    not secret_key or len(secret_key) < 32 or secret_key.startswith('replace-')
):
    raise RuntimeError('A strong FLASK_SECRET_KEY of at least 32 characters must be configured in production')
app.secret_key = secret_key or secrets.token_urlsafe(32)
app.config["MAX_CONTENT_LENGTH"] = min(5 * 1024 * 1024, max(1024, int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))))
limiter_storage = os.getenv("RATELIMIT_STORAGE_URI", "memory://").strip() or "memory://"
if os.getenv("APP_ENV", "development").lower() == "production" and not limiter_storage.startswith(("redis://", "rediss://")):
    raise RuntimeError("Production requires RATELIMIT_STORAGE_URI pointing to shared Redis.")
# The hosting proxy is trusted for the client address used by the rate limiter.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


def _rate_limit_response(limit):
    reset_at = getattr(limit, "reset_at", None)
    retry_after = max(1, int(reset_at - time.time())) if reset_at else 60
    response = jsonify({"error": "Rate limit exceeded. Please retry shortly.", "retry_after_seconds": retry_after})
    response.status_code = 429
    response.headers["Retry-After"] = str(retry_after)
    return response


limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=limiter_storage,
    strategy="fixed-window",
    headers_enabled=True,
    on_breach=_rate_limit_response,
)

allowed_cors_origins = [
    "https://pidhauli.in",
    "https://www.pidhauli.in",
    re.compile(r"^http://localhost(?::\d+)?$"),
]
CORS(app, resources={
    r"/api/*": {"origins": allowed_cors_origins},
    r"/health*": {"origins": allowed_cors_origins},
}, expose_headers=["Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"])


@app.errorhandler(413)
def upload_too_large(_error):
    return jsonify({"error": "Request body exceeds the 5 MB upload limit."}), 413


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 5000')
    return conn


def init_db():
    conn = get_db_connection()
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    with open(SATELLITE_SAMPLE_SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    with open(CROP_OBSERVATIONS_SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    with open(FARMER_SALE_REPORTS_SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    with open(SATELLITE_ANALYSIS_JOBS_SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    with open(SATELLITE_CROP_DATA_SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    crop_columns = {
        row['name'] for row in conn.execute('PRAGMA table_info(crop_observations)').fetchall()
    }
    if 'contact_phone' not in crop_columns:
        conn.execute('ALTER TABLE crop_observations ADD COLUMN contact_phone TEXT')
    if 'crop_season' not in crop_columns:
        conn.execute(
            "ALTER TABLE crop_observations ADD COLUMN crop_season TEXT NOT NULL DEFAULT 'unknown' "
            "CHECK (crop_season IN ('rabi', 'kharif', 'summer', 'unknown'))"
        )
    if 'sowing_date' not in crop_columns:
        conn.execute('ALTER TABLE crop_observations ADD COLUMN sowing_date TEXT')
    if 'harvest_date' not in crop_columns:
        conn.execute('ALTER TABLE crop_observations ADD COLUMN harvest_date TEXT')
    sale_columns = {
        row['name'] for row in conn.execute('PRAGMA table_info(farmer_sale_reports)').fetchall()
    }
    if 'crop_season' not in sale_columns:
        conn.execute(
            "ALTER TABLE farmer_sale_reports ADD COLUMN crop_season TEXT NOT NULL DEFAULT 'unknown' "
            "CHECK (crop_season IN ('rabi', 'kharif', 'summer', 'unknown'))"
        )
    inquiry_columns = {
        row['name'] for row in conn.execute('PRAGMA table_info(inquiries)').fetchall()
    }
    if 'status' not in inquiry_columns:
        conn.execute(
            "ALTER TABLE inquiries ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'"
        )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS gemini_usage (usage_date TEXT PRIMARY KEY, request_count INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    conn.close()


if __name__ == '__main__':
    import sys
    sys.modules.setdefault('app', sys.modules[__name__])

import routes.public
import routes.satellite
import routes.environmental_anomalies
import routes.crop_observations
import routes.field_crop_screen
import routes.field_crop_data
import routes.satellite_jobs

# WSGI servers import this module without executing the __main__ block.
init_db()


if __name__ == '__main__':
    app.run(debug=os.getenv('APP_ENV') != 'production', host='0.0.0.0', port=5000)
