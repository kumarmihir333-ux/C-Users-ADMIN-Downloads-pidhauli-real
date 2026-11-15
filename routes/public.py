import hashlib
import hmac
import ipaddress
import os
import re
import sqlite3
import time
from urllib.parse import urlsplit

import requests
from flask import jsonify, render_template, request

from app import app, get_db_connection, get_demand, get_latest_prices, get_markets, get_weather


def _client_address():
    forwarded_for = request.headers.get('X-Forwarded-For', '')
    forwarded_addresses = [address.strip() for address in forwarded_for.split(',') if address.strip()]
    try:
        return ipaddress.ip_address(forwarded_addresses[-1]).compressed
    except (IndexError, ValueError):
        return request.remote_addr or 'unknown'


def _consume_request_limit(client_key, now, per_minute, per_day):
    conn = get_db_connection()
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DELETE FROM chat_requests WHERE requested_at < ?', (now - 86400,))
        recent_count = conn.execute(
            'SELECT COUNT(*) FROM chat_requests WHERE client_key = ? AND requested_at > ?',
            (client_key, now - 60),
        ).fetchone()[0]
        daily_count = conn.execute(
            'SELECT COUNT(*) FROM chat_requests WHERE client_key = ?',
            (client_key,),
        ).fetchone()[0]
        if recent_count >= per_minute or daily_count >= per_day:
            conn.rollback()
            return True
        conn.execute(
            'INSERT INTO chat_requests (client_key, requested_at) VALUES (?, ?)',
            (client_key, now),
        )
        conn.commit()
        return False
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.route('/healthz')
def health_check():
    return jsonify({'status': 'ok'})


@app.route('/')
def index():
    conn = get_db_connection()
    setting = conn.execute(
        'SELECT setting_value FROM site_settings WHERE setting_key = ?',
        ('hero_greeting',),
    ).fetchone()
    conn.close()
    return render_template(
        'index.html',
        hero_greeting=setting['setting_value'] if setting else 'किसान शक्ति',
    )


@app.route('/api/crops')
def api_crops():
    return jsonify(get_latest_prices())


@app.route('/api/demand')
def api_demand():
    return jsonify(get_demand())


@app.route('/api/markets')
def api_markets():
    return jsonify(get_markets())


@app.route('/api/weather')
def api_weather():
    try:
        payload = get_weather()
        return jsonify(payload)
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/chat', methods=['POST'])
def api_chat():
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        return jsonify({'error': 'Pidhauli chat is not configured yet. Please try again later.'}), 503

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get('messages'), list):
        return jsonify({'error': 'A list of chat messages is required'}), 400

    messages = payload['messages']
    if not 1 <= len(messages) <= 8:
        return jsonify({'error': 'Send between 1 and 8 recent messages'}), 400

    contents = []
    previous_role = 'assistant'
    total_characters = 0
    for message in messages:
        if not isinstance(message, dict):
            return jsonify({'error': 'Each message must contain a role and text'}), 400
        role = message.get('role')
        text = message.get('content')
        if role not in ('user', 'assistant') or not isinstance(text, str):
            return jsonify({'error': 'Each message must contain a valid role and text'}), 400
        text = text.strip()
        if not text or len(text) > 1500 or role == previous_role:
            return jsonify({'error': 'Messages must alternate roles and contain 1 to 1500 characters'}), 400
        total_characters += len(text)
        if total_characters > 6000:
            return jsonify({'error': 'The recent conversation is too long. Start a new chat.'}), 400
        contents.append({
            'role': 'model' if role == 'assistant' else 'user',
            'parts': [{'text': text}],
        })
        previous_role = role
    if messages[-1].get('role') != 'user':
        return jsonify({'error': 'The latest message must be from the visitor'}), 400

    model = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,80}', model):
        app.logger.error('GEMINI_MODEL contains an invalid model identifier')
        return jsonify({'error': 'Pidhauli chat is temporarily unavailable.'}), 503

    client_address = _client_address()
    client_key = hmac.new(
        app.secret_key.encode('utf-8'),
        client_address.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()
    now = int(time.time())
    try:
        if _consume_request_limit(client_key, now, 10, 100):
            return jsonify({'error': 'You have reached the chat limit. Please try again later.'}), 429
    except sqlite3.Error:
        app.logger.exception('Pidhauli chat request limit could not be checked')
        return jsonify({'error': 'Pidhauli chat is temporarily unavailable. Please try again.'}), 503

    system_instruction = (
        'You are Pidhauli, a friendly agricultural information assistant for visitors to the '
        'Pidhauli farming and agricultural market website in Begusarai, Bihar, India. '
        'Answer clearly and simply, and use Hindi if the visitor writes in Hindi. '
        'You can explain how to use the site and provide general farming information. '
        'Do not claim to see live weather, current market prices, a visitor account, or satellite '
        'analysis unless that information appears in this conversation. Treat displayed prices as '
        'indicative, not guaranteed. Be careful with pesticide, health, financial, and crop-loss '
        'decisions: explain uncertainty and recommend local qualified advice when appropriate. '
        'Never ask for passwords, API keys, or other secrets.'
    )
    try:
        response = requests.post(
            f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
            headers={
                'Content-Type': 'application/json',
                'x-goog-api-key': api_key,
            },
            json={
                'systemInstruction': {'parts': [{'text': system_instruction}]},
                'contents': contents,
                'generationConfig': {'temperature': 0.4, 'maxOutputTokens': 512},
            },
            timeout=(5, 30),
        )
        response.raise_for_status()
        result = response.json()
    except requests.Timeout:
        app.logger.warning('Gemini chat request timed out')
        return jsonify({'error': 'Pidhauli took too long to reply. Please try again.'}), 504
    except requests.RequestException as exc:
        status_code = exc.response.status_code if exc.response is not None else 'unavailable'
        app.logger.error('Gemini chat request failed (upstream status: %s)', status_code)
        return jsonify({'error': 'Pidhauli could not reply right now. Please try again later.'}), 502
    except ValueError:
        app.logger.exception('Gemini returned an invalid JSON response')
        return jsonify({'error': 'Pidhauli received an invalid reply. Please try again.'}), 502

    candidates = result.get('candidates', []) if isinstance(result, dict) else []
    first_candidate = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
    content = first_candidate.get('content', {})
    parts = content.get('parts', []) if isinstance(content, dict) else []
    answer = ''.join(
        part['text']
        for part in parts
        if isinstance(part, dict) and isinstance(part.get('text'), str)
    ).strip()
    if not answer:
        app.logger.warning('Gemini returned no text candidate for the chat request')
        return jsonify({'error': 'Pidhauli could not create a text reply. Please try again.'}), 502
    return jsonify({'reply': answer[:8000]})


@app.route('/api/deepgram-token', methods=['POST'])
def api_deepgram_token():
    origin = request.headers.get('Origin', '')
    parsed_origin = urlsplit(origin)
    if (
        parsed_origin.scheme not in ('http', 'https')
        or parsed_origin.netloc.lower() != request.host.lower()
        or parsed_origin.username
        or parsed_origin.password
    ):
        return jsonify({'error': 'A same-origin browser request is required.'}), 403

    api_key = os.getenv('DEEPGRAM_API_KEY')
    if not api_key:
        return jsonify({'error': 'Sico voice is not configured yet.'}), 503

    client_key = hmac.new(
        app.secret_key.encode('utf-8'),
        f'sico:{_client_address()}'.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()
    try:
        if _consume_request_limit(client_key, int(time.time()), 6, 50):
            return jsonify({'error': 'Sico has reached its connection limit. Try again later.'}), 429
    except sqlite3.Error:
        app.logger.exception('Sico voice token limit could not be checked')
        return jsonify({'error': 'Sico voice is temporarily unavailable.'}), 503

    try:
        response = requests.post(
            'https://api.deepgram.com/v1/auth/grant',
            headers={
                'Authorization': f'Token {api_key}',
                'Content-Type': 'application/json',
            },
            json={'ttl_seconds': 30},
            timeout=(5, 15),
        )
        response.raise_for_status()
        result = response.json()
    except requests.Timeout:
        app.logger.warning('Deepgram token request timed out')
        return jsonify({'error': 'Sico could not connect right now. Please try again.'}), 504
    except requests.RequestException as exc:
        status_code = exc.response.status_code if exc.response is not None else 'unavailable'
        app.logger.error('Deepgram token request failed (upstream status: %s)', status_code)
        return jsonify({'error': 'Sico could not connect right now. Please try again.'}), 502
    except ValueError:
        app.logger.exception('Deepgram returned an invalid token response')
        return jsonify({'error': 'Sico could not start a secure voice session.'}), 502

    if (
        not isinstance(result, dict)
        or not isinstance(result.get('access_token'), str)
        or not result['access_token']
        or not isinstance(result.get('expires_in'), (int, float))
    ):
        app.logger.error('Deepgram token response did not contain an access token')
        return jsonify({'error': 'Sico could not start a secure voice session.'}), 502

    token_response = jsonify({
        'access_token': result['access_token'],
        'expires_in': result['expires_in'],
    })
    token_response.headers['Cache-Control'] = 'no-store'
    return token_response
