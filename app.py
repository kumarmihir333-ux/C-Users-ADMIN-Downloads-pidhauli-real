import os
import secrets
import sqlite3
from datetime import datetime

import requests
from flask import Flask, jsonify

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('DATA_DIR') or os.path.join(BASE_DIR, 'database')
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, 'pidhauli.db')
SCHEMA_PATH = os.path.join(BASE_DIR, 'database', 'schema.sql')
PLANETARY_COMPUTER_STAC_URL = 'https://planetarycomputer.microsoft.com/api/stac/v1'

app = Flask(__name__)
secret_key = os.getenv('FLASK_SECRET_KEY')
if os.getenv('APP_ENV') == 'production' and not secret_key:
    raise RuntimeError('FLASK_SECRET_KEY must be configured in production')
app.secret_key = secret_key or secrets.token_urlsafe(32)
def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def init_db():
    conn = get_db_connection()
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as fh:
        conn.executescript(fh.read())
    inquiry_columns = {
        row['name'] for row in conn.execute('PRAGMA table_info(inquiries)').fetchall()
    }
    if 'status' not in inquiry_columns:
        conn.execute(
            "ALTER TABLE inquiries ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'"
        )
    conn.commit()
    conn.close()


def get_markets():
    conn = get_db_connection()
    rows = conn.execute('SELECT * FROM markets ORDER BY id ASC').fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_weather():
    api_key = os.getenv('OPENWEATHER_API_KEY')
    if not api_key:
        return {
            'current': {
                'temp': 29,
                'description': 'Clear sky',
                'humidity': 58,
                'windSpeed': 11,
                'iconCode': 800,
                'time': int(datetime.now().timestamp())
            },
            'forecast': [
                {'date': '2026-11-11', 'max': 31, 'min': 20, 'description': 'Clear', 'iconCode': 800},
                {'date': '2026-11-12', 'max': 30, 'min': 20, 'description': 'Sunny', 'iconCode': 801},
                {'date': '2026-11-13', 'max': 31, 'min': 21, 'description': 'Warm', 'iconCode': 800},
                {'date': '2026-11-14', 'max': 32, 'min': 21, 'description': 'Partly cloudy', 'iconCode': 801},
                {'date': '2026-11-15', 'max': 33, 'min': 22, 'description': 'Bright', 'iconCode': 800},
            ]
        }

    lat = 25.5253
    lon = 85.9081
    url = (
        f'https://api.openweathermap.org/data/2.5/onecall?lat={lat}&lon={lon}&exclude=minutely,hourly,alerts&units=metric&appid={api_key}'
    )
    response = requests.get(url, timeout=15)
    if response.status_code != 200:
        raise RuntimeError('Unable to fetch weather data')
    payload = response.json()
    current = payload.get('current', {})
    daily = payload.get('daily', [])[:5]

    return {
        'current': {
            'temp': round(current.get('temp', 0)),
            'description': current.get('weather', [{}])[0].get('description', 'Unknown'),
            'humidity': current.get('humidity', 0),
            'windSpeed': round(current.get('wind_speed', 0)),
            'iconCode': current.get('weather', [{}])[0].get('id', 800),
            'time': current.get('dt', int(datetime.now().timestamp())),
        },
        'forecast': [
            {
                'date': datetime.utcfromtimestamp(day.get('dt', 0)).strftime('%Y-%m-%d'),
                'max': round(day.get('temp', {}).get('max', 0)),
                'min': round(day.get('temp', {}).get('min', 0)),
                'description': day.get('weather', [{}])[0].get('description', 'Unknown'),
                'iconCode': day.get('weather', [{}])[0].get('id', 800),
            }
            for day in daily
        ]
    }


if __name__ == '__main__':
    import sys
    sys.modules.setdefault('app', sys.modules[__name__])

import routes.public
import routes.satellite


if __name__ == '__main__':
    init_db()
    app.run(debug=os.getenv('APP_ENV') != 'production', host='0.0.0.0', port=5000)
