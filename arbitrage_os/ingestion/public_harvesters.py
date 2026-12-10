from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import math
import re
import socket
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .. import config
from ..seed import network_data

PIB_AGRICULTURE_RSS = "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"
DATA_GOV_BASE = "https://api.data.gov.in/resource"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "PidhauliMarketIntelligence/1.0 (public-data-harvester)"
logger = logging.getLogger(__name__)
_PUBLIC_SIGNAL_TYPES = {
    "market_update", "market_price", "surplus_supply", "supply_offer",
    "deficit_buyer", "buyer_demand", "demand_offer", "backhaul_capacity",
    "policy_tailwind", "weather_tailwind", "auction_asset", "rail_tariff",
    "toll_disruption", "logistics_vehicle_trend",
}


class _HTMLTables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, _attrs):
        tag = tag.casefold()
        if tag == "table" and self.table is None:
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in {"th", "td"} and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None and data.strip():
            self.cell.append(data.strip())

    def handle_endtag(self, tag):
        tag = tag.casefold()
        if tag in {"th", "td"} and self.cell is not None:
            self.row.append(" ".join(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            if any(self.row):
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def _normalize_column(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def _safe_public_https_url(url: str) -> bool:
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or port not in (None, 443):
        return False
    try:
        addresses = socket.getaddrinfo(parts.hostname, port or 443, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(addresses) and all(ipaddress.ip_address(item[4][0]).is_global for item in addresses)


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
    for attempt in range(2):
        try:
            async with client.stream("GET", url, params=params, headers={"User-Agent": USER_AGENT}) as response:
                if attempt == 0 and (response.status_code == 429 or response.status_code >= 500):
                    try:
                        retry_after = min(5.0, max(0.0, float(response.headers.get("retry-after", "1"))))
                    except ValueError:
                        retry_after = 1.0
                    await asyncio.sleep(retry_after)
                    continue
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
                decoded_headers = {
                    name: value for name, value in response.headers.items()
                    if name.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
                }
                return httpx.Response(response.status_code, headers=decoded_headers,
                                      content=b"".join(chunks), request=response.request)
        except (httpx.HTTPError, ValueError, TypeError):
            return None
    return None


def _parse_html_tables(payload: bytes, source: dict) -> list[dict]:
    parser = _HTMLTables()
    parser.feed(payload.decode("utf-8", errors="replace")[:500_000])
    field_map = source.get("field_map", {})
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in field_map.items()):
        raise ValueError(f"{source['name']}: field_map entries must map field names to column names.")
    aliases = {
        "title": ("title", "listing", "description", "asset_name", "lot_description"),
        "commodity": ("commodity", "crop", "product", "item", "material"),
        "location": ("location", "market", "district", "city", "mandi", "hub", "site"),
        "region": ("state", "region"),
        "price_inr_per_tonne": ("price_inr_per_tonne", "price_per_tonne", "price_per_ton"),
        "price_inr_per_quintal": ("price_inr_per_quintal", "price_per_quintal", "price_per_qtl", "modal_price"),
        "price": ("price", "asking_price", "reserve_price"),
        "quantity_tonnes": ("quantity_tonnes", "available_tonnes", "volume_tonnes", "stock_tonnes"),
        "quantity": ("quantity", "volume", "stock", "arrival"),
        "observed_at": ("observed_at", "quote_date", "arrival_date", "date", "timestamp", "updated_at"),
        "signal_type": ("signal_type", "side", "listing_type", "category"),
        "origin": ("origin", "from_location"),
        "destination": ("destination", "to_location"),
        "discount_fraction": ("discount_fraction",),
    }
    configured_type = source.get("signal_type")
    if configured_type is not None and configured_type not in _PUBLIC_SIGNAL_TYPES:
        raise ValueError(f"{source['name']}: unsupported signal_type.")
    price_unit = source.get("price_unit")
    if price_unit not in (None, "INR/tonne", "INR/quintal"):
        raise ValueError(f"{source['name']}: price_unit must be INR/tonne or INR/quintal.")
    quantity_unit = source.get("quantity_unit", "tonne")
    if quantity_unit not in ("tonne", "quintal"):
        raise ValueError(f"{source['name']}: quantity_unit must be tonne or quintal.")

    signals = []
    for table in parser.tables:
        header_index = next((
            index for index, row in enumerate(table[:5])
            if len(row) >= 2 and any(_normalize_column(cell) in {
                alias for values in aliases.values() for alias in values
            } for cell in row)
        ), None)
        if header_index is None:
            continue
        headers = [_normalize_column(cell) for cell in table[header_index]]
        for raw_row in table[header_index + 1:]:
            record = {
                header: value.strip()
                for header, value in zip(headers, raw_row)
                if header and value.strip()
            }
            if not record:
                continue

            mapped = {}
            for field, names in aliases.items():
                configured_header = field_map.get(field)
                candidates = [_normalize_column(configured_header)] if configured_header else []
                candidates.extend(names)
                mapped[field] = next((record[name] for name in candidates if record.get(name)), None)

            price = None
            price_source = None
            for field in ("price_inr_per_tonne", "price_inr_per_quintal", "price"):
                raw_price = mapped.get(field)
                if raw_price is None:
                    continue
                try:
                    value = float(re.sub(r"[^0-9.\-]", "", raw_price.replace(",", "")))
                except ValueError:
                    continue
                if not math.isfinite(value) or value < 0:
                    continue
                unit = "INR/tonne" if field == "price_inr_per_tonne" else (
                    "INR/quintal" if field == "price_inr_per_quintal" else price_unit
                )
                if unit is None:
                    continue
                price = value * 10 if unit == "INR/quintal" else value
                price_source = unit
                break

            quantity = None
            raw_quantity = mapped.get("quantity_tonnes") or mapped.get("quantity")
            if raw_quantity is not None:
                try:
                    quantity = float(re.sub(r"[^0-9.\-]", "", raw_quantity.replace(",", "")))
                except ValueError:
                    quantity = None
                if quantity is not None and (quantity < 0 or not math.isfinite(quantity)):
                    quantity = None
                if quantity is not None and mapped.get("quantity_tonnes") is None and quantity_unit == "quintal":
                    quantity /= 10

            source_type = str(mapped.get("signal_type") or configured_type or "").casefold()
            source_type = re.sub(r"[^a-z0-9]+", "_", source_type).strip("_")
            source_type = {
                "supply": "surplus_supply", "surplus": "surplus_supply",
                "seller": "surplus_supply", "sell": "surplus_supply", "ask": "surplus_supply",
                "demand": "deficit_buyer", "buyer": "deficit_buyer",
                "buy": "deficit_buyer", "bid": "deficit_buyer",
                "carrier": "backhaul_capacity", "backhaul": "backhaul_capacity",
            }.get(source_type, source_type)
            if source_type not in _PUBLIC_SIGNAL_TYPES:
                source_type = "auction_asset" if "auction" in source["name"].casefold() else (
                    "market_price" if price is not None else "market_update"
                )
            observed_at = _source_observed_at({"observed_at": mapped.get("observed_at")})
            commodity = mapped.get("commodity")
            location = mapped.get("location")
            title = mapped.get("title") or " — ".join(value for value in (commodity, location) if value) or f"{source['name']} public table record"
            safe_fields = {
                key: value for key, value in record.items()
                if not any(term in key for term in ("phone", "mobile", "contact", "email", "person", "address"))
            }
            metadata = {
                "harvest_type": "configured_html_table",
                "notice": "Public page table; verify the source quote and terms before trade.",
                "observation_time_inferred": observed_at is None,
                "record_fields": safe_fields,
            }
            if price_source:
                metadata.update({
                    "quoted_unit": price_source,
                    "normalized_unit": "INR/tonne",
                    "conversion": "x10" if price_source == "INR/quintal" else "none",
                })
            if source_type == "backhaul_capacity":
                if mapped.get("origin") and mapped.get("destination"):
                    metadata.update({
                        "origin": mapped["origin"][:160],
                        "destination": mapped["destination"][:160],
                    })
                if mapped.get("discount_fraction") is not None:
                    metadata["discount_fraction"] = mapped["discount_fraction"]
            excerpt = json.dumps(safe_fields, ensure_ascii=False)[:3000]
            signals.append({
                "title": title[:300], "signal_type": source_type,
                "domain": _guess_domain(f"{source['name']} {excerpt}"),
                "commodity": commodity[:120] if commodity else None,
                "location": location[:160] if location else None,
                "region": (mapped.get("region") or source.get("region") or "India")[:120],
                "price_inr_per_tonne": price, "quantity_tonnes": quantity,
                "source_name": source["name"][:200], "source_url": source["url"][:2000],
                "source_trust_score": 0.6, "verified": False, "is_demo": False,
                "raw_excerpt": excerpt, "extra_data": metadata,
                "observed_at": observed_at or datetime.now(timezone.utc),
            })
            if len(signals) >= 100:
                return signals
    return signals


async def _allowed_by_robots(client: httpx.AsyncClient, url: str, cache: dict) -> tuple[bool, float]:
    parts = urlsplit(url)
    host = parts.netloc
    if host not in cache:
        robots_url = f"{parts.scheme}://{host}/robots.txt"
        response = await _get(client, robots_url)
        if response is None:
            logger.warning("Skipping public page because robots.txt could not be read: %s", host)
            cache[host] = None
        else:
            content = response.content.decode("utf-8", errors="replace")
            if not re.search(r"(?im)^\s*user-agent\s*:", content):
                logger.warning("Skipping public page because robots.txt is not valid: %s", host)
                cache[host] = None
            else:
                parser = RobotFileParser(robots_url)
                parser.parse(content.splitlines())
                cache[host] = parser
    robot_parser = cache[host]
    if robot_parser is None or not robot_parser.can_fetch(USER_AGENT, url):
        return False, 0
    delay = robot_parser.crawl_delay(USER_AGENT) or robot_parser.crawl_delay("*") or 0
    return True, max(1.0, float(delay))


async def _collect_public_pages(
    client: httpx.AsyncClient,
    sources: list[dict] | None = None,
) -> list[dict]:
    if sources is None:
        sources = config.configured_public_pages()
    signals = []
    robots_cache = {}
    last_request_by_host = {}
    loop = asyncio.get_running_loop()
    for configured_source in sources:
        source = dict(configured_source)
        url = source["url"].strip()
        source["url"] = url
        if not _safe_public_https_url(url):
            logger.warning("Skipping unsafe or unreachable configured public page: %s", source["name"])
            continue
        allowed, delay = await _allowed_by_robots(client, url, robots_cache)
        if not allowed:
            logger.info("Skipping page disallowed by robots.txt: %s", url)
            continue
        host = urlsplit(url).netloc
        last_request = last_request_by_host.get(host)
        if last_request is not None:
            await asyncio.sleep(max(0, delay - (loop.time() - last_request)))
        response = await _get(client, url)
        last_request_by_host[host] = loop.time()
        if response is None:
            logger.warning("Could not fetch configured public page: %s", url)
            continue
        content_type = response.headers.get("content-type", "").split(";", 1)[0].casefold()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            logger.warning("Skipping configured page with unsupported content type %s: %s", content_type, url)
            continue
        try:
            signals.extend(_parse_html_tables(response.content, source))
        except (UnicodeDecodeError, ValueError) as exc:
            logger.warning("Could not parse configured public page %s: %s", url, exc)
    return signals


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
    page_sources = config.configured_public_pages()
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        tasks = (
            ("RSS/JSON feeds", _collect_rss(client)),
            ("Agmarknet", _collect_mandi(client)),
            ("weather", _collect_weather(client)),
            ("configured HTML pages", _collect_public_pages(client, page_sources)),
        )
        results = await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)
    signals = []
    for (name, _), batch in zip(tasks, results):
        if isinstance(batch, list):
            signals.extend(batch)
        else:
            logger.warning("Public source batch failed (%s): %s", name, batch)
    return signals
