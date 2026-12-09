from __future__ import annotations

import asyncio
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import httpx

from .. import config
from ..seed import network_data

PIB_AGRICULTURE_RSS = "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"
DATA_GOV_BASE = "https://api.data.gov.in/resource"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "PidhauliMarketIntelligence/1.0 (public-data-harvester)"


def _guess_domain(text: str) -> str:
    text = text.casefold()
    for domain, words in {
        "agriculture": ("mandi", "crop", "maize", "grain", "wheat", "agriculture", "farmer", "harvest"),
        "policy": ("dgft", "export", "import", "notification", "policy", "customs", "trade"),
        "logistics": ("rail", "freight", "truck", "highway", "toll", "rake", "transport"),
        "finance": ("auction", "mstc", "baanknet", "bank", "asset sale", "reserve price"),
    }.items():
        if any(word in text for word in words):
            return domain
    return "general"


def _source_observed_at(record: dict) -> datetime | None:
    india_timezone = timezone(timedelta(hours=5, minutes=30))
    for key in ("observed_at", "quote_date", "arrival_date", "date", "timestamp", "updated_at", "created_at"):
        value = record.get(key)
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str) and value.strip():
            try:
                parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            except ValueError:
                try:
                    timestamp = float(value.strip())
                    if abs(timestamp) > 1_000_000_000_000:
                        timestamp /= 1000
                    parsed = datetime.fromtimestamp(timestamp, tz=timezone.utc)
                except (OverflowError, OSError, ValueError):
                    continue
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                parsed = datetime.fromtimestamp(value, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                continue
        else:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=india_timezone)
        return parsed.astimezone(timezone.utc)
    return None


def _parse_feed(payload: bytes, source: str, url: str) -> list[dict]:
    events = []
    try:
        decoded = json.loads(payload.decode("utf-8"))
        if isinstance(decoded, dict):
            records = next((decoded[key] for key in ("records", "items", "results", "data") if isinstance(decoded.get(key), list)), [decoded])
        elif isinstance(decoded, list):
            records = decoded
        else:
            records = []
        for record in records[:100]:
            if not isinstance(record, dict):
                continue
            title = str(record.get("title") or record.get("name") or record.get("subject") or record.get("commodity") or "Public market record")[:300]
            source_key = source.casefold()
            allowed_types = {
                "market_update", "market_price", "surplus_supply", "supply_offer",
                "deficit_buyer", "buyer_demand", "demand_offer", "backhaul_capacity",
                "policy_tailwind", "weather_tailwind", "auction_asset", "rail_tariff",
                "toll_disruption", "logistics_vehicle_trend",
            }
            raw_type = str(record.get("signal_type") or record.get("side") or record.get("type") or "").casefold()
            normalized_type = re.sub(r"[^a-z0-9]+", "_", raw_type).strip("_")
            aliases = {
                "supply": "surplus_supply", "surplus": "surplus_supply", "seller": "surplus_supply",
                "seller_offer": "surplus_supply", "sell": "surplus_supply", "ask": "surplus_supply",
                "demand": "deficit_buyer", "buyer": "deficit_buyer", "buyer_offer": "deficit_buyer",
                "buy": "deficit_buyer", "bid": "deficit_buyer",
                "carrier": "backhaul_capacity", "backhaul": "backhaul_capacity",
                "return_truck": "backhaul_capacity",
            }
            explicit_type = aliases.get(normalized_type, normalized_type)
            if explicit_type in allowed_types:
                signal_type = explicit_type
            elif "dgft" in source_key:
                signal_type = "policy_tailwind"
            elif any(word in source_key for word in ("baanknet", "mstc", "auction")):
                signal_type = "auction_asset"
            elif "fois" in source_key or "rail" in source_key:
                signal_type = "rail_tariff"
            elif "nhai" in source_key or "highway" in source_key:
                signal_type = "toll_disruption"
            elif "vahan" in source_key:
                signal_type = "logistics_vehicle_trend"
            else:
                signal_type = "market_update"
            price = record.get("price_inr_per_tonne")
            quoted_quintal_price = record.get("price_inr_per_quintal", record.get("price_inr_per_qtl"))
            quantity = next((
                record.get(key) for key in ("quantity_tonnes", "available_tonnes", "volume_tonnes")
                if record.get(key) is not None
            ), None)
            try:
                price = float(price) if price is not None else None
            except (TypeError, ValueError):
                price = None
            try:
                if price is None and quoted_quintal_price is not None:
                    price = float(quoted_quintal_price) * 10
            except (TypeError, ValueError):
                price = None
            try:
                quantity = float(quantity) if quantity is not None else None
            except (TypeError, ValueError):
                quantity = None
            excerpt = json.dumps(record, ensure_ascii=False, default=str)[:3000]
            observed_at = _source_observed_at(record)
            extra_data = {
                "harvest_type": "configured_json_feed",
                "notice": "Public feed record; independently verify before trade.",
                "observation_time_inferred": observed_at is None,
            }
            if quoted_quintal_price is not None and record.get("price_inr_per_tonne") is None:
                extra_data.update({
                    "quoted_unit": "INR/quintal",
                    "normalized_unit": "INR/tonne",
                    "conversion": "x10",
                })
            if signal_type == "backhaul_capacity":
                origin = record.get("origin") or record.get("from_location")
                destination = record.get("destination") or record.get("to_location")
                if isinstance(origin, str) and isinstance(destination, str):
                    extra_data.update({
                        "origin": origin[:160],
                        "destination": destination[:160],
                    })
                if record.get("discount_fraction") is not None:
                    extra_data["discount_fraction"] = record["discount_fraction"]
            events.append({
                "title": title, "signal_type": signal_type, "domain": _guess_domain(f"{source} {excerpt}"),
                "commodity": str(record.get("commodity"))[:120] if record.get("commodity") else None,
                "location": str(record.get("location") or record.get("market") or record.get("district") or record.get("hub"))[:160] if any(record.get(key) for key in ("location", "market", "district", "hub")) else None,
                "region": str(record.get("state") or record.get("region") or "India")[:120],
                "price_inr_per_tonne": price, "quantity_tonnes": quantity,
                "source_name": source, "source_url": str(record.get("url") or record.get("link") or url)[:2000],
                "source_trust_score": 0.7, "verified": False, "is_demo": False,
                "raw_excerpt": excerpt, "extra_data": extra_data,
                "observed_at": observed_at or datetime.now(timezone.utc),
            })
        if events or decoded is not None:
            return events
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return events
    for item in root.findall(".//item")[:40]:
        title = (item.findtext("title") or "").strip()
        description = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", item.findtext("description") or "")).strip()
        link = (item.findtext("link") or url).strip()
        if not title:
            continue
        full = f"{title}. {description}"[:3000]
        events.append({
            "title": title[:300], "signal_type": "policy_tailwind" if _guess_domain(full) == "policy" else "market_update",
            "domain": _guess_domain(full), "commodity": None, "location": None, "region": "India",
            "source_name": source, "source_url": link[:2000], "source_trust_score": 0.8,
            "verified": False, "is_demo": False, "raw_excerpt": full,
            "extra_data": {"harvest_type": "rss", "notice": "Official/public feed headline; not a verified price or deal."},
            "observed_at": datetime.now(timezone.utc),
        })
    return events


async def _get(client: httpx.AsyncClient, url: str, params: dict | None = None):
    try:
        async with client.stream("GET", url, params=params, headers={"User-Agent": USER_AGENT}) as response:
            response.raise_for_status()
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > 2_000_000:
                return None
            chunks, total = [], 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > 2_000_000:
                    return None
                chunks.append(chunk)
            return httpx.Response(response.status_code, headers=response.headers,
                                  content=b"".join(chunks), request=response.request)
    except (httpx.HTTPError, ValueError, TypeError):
        return None


async def _collect_rss(client: httpx.AsyncClient) -> list[dict]:
    feeds = {"PIB Agriculture / Regional News": PIB_AGRICULTURE_RSS, **config.configured_feeds()}
    results = await asyncio.gather(*(_get(client, url) for url in feeds.values()))
    signals = []
    for (name, url), response in zip(feeds.items(), results):
        if response is not None:
            signals.extend(_parse_feed(response.content, name, url))
    return signals


async def _collect_mandi(client: httpx.AsyncClient) -> list[dict]:
    if not config.DATA_GOV_API_KEY or not config.DATA_GOV_MANDI_RESOURCE_ID:
        return []
    url = f"{DATA_GOV_BASE}/{config.DATA_GOV_MANDI_RESOURCE_ID}"
    response = await _get(client, url, {"api-key": config.DATA_GOV_API_KEY, "format": "json", "limit": 100})
    if response is None:
        return []
    try:
        records = response.json().get("records", [])
    except (ValueError, AttributeError):
        return []
    signals = []
    for record in records:
        if not isinstance(record, dict):
            continue
        if str(record.get("state", "")).casefold() not in {"bihar", "west bengal", "jharkhand", "uttar pradesh"}:
            continue
        try:
            modal = float(str(record.get("modal_price", "")).replace(",", ""))
        except ValueError:
            modal = None
        commodity = str(record.get("commodity", "Unknown"))[:120]
        market = str(record.get("market", record.get("district", "Unknown")))[:160]
        observed_at = _source_observed_at(record)
        signals.append({
            "title": f"Agmarknet/data.gov.in mandi quote: {commodity} at {market}",
            "signal_type": "market_price", "domain": "agriculture", "commodity": commodity,
            "location": market, "region": str(record.get("state", "India"))[:120],
            "price_inr_per_tonne": modal * 10 if modal is not None else None,
            "source_name": "data.gov.in Agmarknet", "source_url": f"{DATA_GOV_BASE}/{config.DATA_GOV_MANDI_RESOURCE_ID}",
            "source_trust_score": 0.85, "verified": False, "is_demo": False,
            "raw_excerpt": json.dumps(record, ensure_ascii=False)[:2500],
            "extra_data": {
                "quoted_unit": "INR/quintal", "normalized_unit": "INR/tonne",
                "conversion": "x10", "observation_time_inferred": observed_at is None,
                "notice": "Official mandi observation; verify freshness, grade and executable volume.",
            },
            "observed_at": observed_at or datetime.now(timezone.utc),
        })
    return signals


async def _collect_weather(client: httpx.AsyncClient) -> list[dict]:
    selected = [hub for hub in network_data()["hubs"] if hub["name"] in {"Purnia", "Patna", "Begusarai", "Muzaffarpur"}]
    responses = await asyncio.gather(*(
        _get(client, OPEN_METEO_URL, {
            "latitude": hub["lat"], "longitude": hub["lon"],
            "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min",
            "forecast_days": 7, "timezone": "Asia/Kolkata",
        }) for hub in selected
    ))
    now = datetime.now(timezone.utc)
    signals = []
    for hub, response in zip(selected, responses):
        if response is None:
            continue
        try:
            data = response.json()
            daily = data.get("daily", {})
            rainfall = sum(float(value or 0) for value in daily.get("precipitation_sum", []))
            title = f"7-day Open-Meteo forecast for {hub['name']}"
        except (ValueError, TypeError):
            continue
        signals.append({
            "title": title, "signal_type": "weather_tailwind", "domain": "weather",
            "commodity": None, "location": hub["name"], "region": hub["state"],
            "source_name": "Open-Meteo forecast", "source_url": "https://open-meteo.com/",
            "source_trust_score": 0.75, "verified": False, "is_demo": False,
            "raw_excerpt": f"Seven-day total precipitation: {rainfall:.1f} mm; forecast horizon is not a local crop impact assessment.",
            "extra_data": {"forecast": daily, "seven_day_precipitation_mm": round(rainfall, 1), "notice": "Forecast signal; do not interpret as verified field conditions."},
            "observed_at": now,
        })
    return signals


async def harvest_public_signals() -> list[dict]:
    timeout = httpx.Timeout(12, connect=5)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        batches = await asyncio.gather(_collect_rss(client), _collect_mandi(client), _collect_weather(client), return_exceptions=True)
    signals = []
    for batch in batches:
        if isinstance(batch, list):
            signals.extend(batch)
    return signals
