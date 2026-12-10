import asyncio
import unittest
import zlib
from unittest.mock import AsyncMock, patch

import httpx

from arbitrage_os.ingestion.public_harvesters import (
    _allowed_by_robots,
    _get,
    harvest_public_signals,
    _parse_html_tables,
    _safe_public_https_url,
)
from arbitrage_os.ingestion.universal_ingestor import _fallback_signal
from arbitrage_os.seed import network_data


class PublicPageScraperTests(unittest.TestCase):
    def test_harvest_includes_configured_html_page_results(self):
        source = {"name": "Bihar source", "url": "https://example.test/table"}
        expected = [{"title": "Bihar source row"}]

        async def harvest():
            with (
                patch("arbitrage_os.ingestion.public_harvesters.config.configured_public_pages", return_value=[source]),
                patch("arbitrage_os.ingestion.public_harvesters._collect_rss", new_callable=AsyncMock, return_value=[]),
                patch("arbitrage_os.ingestion.public_harvesters._collect_mandi", new_callable=AsyncMock, return_value=[]),
                patch("arbitrage_os.ingestion.public_harvesters._collect_weather", new_callable=AsyncMock, return_value=[]),
                patch(
                    "arbitrage_os.ingestion.public_harvesters._collect_public_pages",
                    new_callable=AsyncMock,
                    return_value=expected,
                ) as collect_pages,
            ):
                signals = await harvest_public_signals()
                collect_pages.assert_awaited_once()
                return signals

        self.assertEqual(asyncio.run(harvest()), expected)

    def test_bihar_district_directory_covers_all_38_districts_in_text_fallback(self):
        districts = network_data()["districts"]
        self.assertEqual(len(districts), 38)
        self.assertEqual(len({name.casefold() for name in districts}), 38)

        signal = _fallback_signal(
            "Maize surplus available in Kishanganj, Bihar at Rs 21,000 per tonne, 5 tonnes.",
            None,
            None,
        )

        self.assertEqual(signal.location, "Kishanganj")
        self.assertEqual(signal.region, "Bihar")

    def test_explicit_table_mapping_normalizes_units_and_keeps_source_time(self):
        html = b"""
        <table>
          <thead><tr><th>Crop</th><th>Mandi</th><th>Modal Price (INR/quintal)</th>
          <th>Arrival Date</th><th>Qty MT</th><th>Contact Phone</th></tr></thead>
          <tbody><tr><td>maize</td><td>Purnia</td><td>2050</td>
          <td>2024-12-09T08:30:00+05:30</td><td>18</td><td>9999999999</td></tr></tbody>
        </table>
        """
        source = {
            "name": "Public Mandi Table",
            "url": "https://example.test/markets",
            "region": "Bihar",
            "signal_type": "market_price",
            "field_map": {
                "commodity": "Crop",
                "location": "Mandi",
                "price_inr_per_quintal": "Modal Price (INR/quintal)",
                "observed_at": "Arrival Date",
                "quantity_tonnes": "Qty MT",
            },
        }

        signals = _parse_html_tables(html, source)

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["price_inr_per_tonne"], 20500)
        self.assertEqual(signals[0]["quantity_tonnes"], 18)
        self.assertEqual(signals[0]["region"], "Bihar")
        self.assertFalse(signals[0]["extra_data"]["observation_time_inferred"])
        self.assertNotIn("contact_phone", signals[0]["extra_data"]["record_fields"])
        self.assertFalse(signals[0]["verified"])

    def test_html_listing_is_not_marked_as_offer_without_explicit_source_type(self):
        html = b"""
        <table><tr><th>Product</th><th>City</th><th>Price (INR/tonne)</th></tr>
        <tr><td>maize</td><td>Patna</td><td>25500</td></tr></table>
        """
        signals = _parse_html_tables(html, {
            "name": "Public Product Table",
            "url": "https://example.test/products",
            "field_map": {
                "commodity": "Product",
                "location": "City",
                "price_inr_per_tonne": "Price (INR/tonne)",
            },
        })

        self.assertEqual(signals[0]["signal_type"], "market_price")

    def test_explicit_sell_and_buy_rows_keep_their_signal_types(self):
        html = b"""
        <table><tr><th>Product</th><th>City</th><th>Side</th></tr>
        <tr><td>maize</td><td>Purnia</td><td>Sell</td></tr>
        <tr><td>maize</td><td>Patna</td><td>Buy</td></tr></table>
        """
        signals = _parse_html_tables(html, {
            "name": "Public Offers Table",
            "url": "https://example.test/offers",
            "field_map": {"commodity": "Product", "location": "City", "signal_type": "Side"},
        })

        self.assertEqual(
            [signal["signal_type"] for signal in signals],
            ["surplus_supply", "deficit_buyer"],
        )

    def test_local_or_non_https_page_is_rejected(self):
        self.assertFalse(_safe_public_https_url("http://example.test/listings"))
        self.assertFalse(_safe_public_https_url("https://127.0.0.1/private"))

    def test_robots_disallow_is_respected_and_rules_are_cached(self):
        async def check():
            robots_url = "https://example.test/robots.txt"
            request = httpx.Request("GET", robots_url)
            response = httpx.Response(
                200,
                content=b"User-agent: *\nDisallow: /blocked\nCrawl-delay: 2\n",
                request=request,
            )
            cache = {}
            with patch(
                "arbitrage_os.ingestion.public_harvesters._get",
                new_callable=AsyncMock,
                return_value=response,
            ) as get:
                allowed = await _allowed_by_robots(
                    object(), "https://example.test/markets", cache
                )
                blocked = await _allowed_by_robots(
                    object(), "https://example.test/blocked/list", cache
                )
                get.assert_awaited_once()
            return allowed, blocked

        allowed, blocked = asyncio.run(check())
        self.assertTrue(allowed[0])
        self.assertGreaterEqual(allowed[1], 2)
        self.assertFalse(blocked[0])

    def test_missing_robots_file_fails_closed(self):
        async def check():
            with patch(
                "arbitrage_os.ingestion.public_harvesters._get",
                new_callable=AsyncMock,
                return_value=None,
            ):
                return await _allowed_by_robots(
                    object(), "https://example.test/markets", {}
                )

        allowed, delay = asyncio.run(check())
        self.assertFalse(allowed)
        self.assertEqual(delay, 0)

    def test_http_fetch_retries_once_after_a_transient_server_error(self):
        async def check():
            attempts = []

            async def respond(request):
                attempts.append(request)
                status = 503 if len(attempts) == 1 else 200
                return httpx.Response(status, content=b"available", request=request)

            transport = httpx.MockTransport(respond)
            async with httpx.AsyncClient(transport=transport) as client:
                with patch(
                    "arbitrage_os.ingestion.public_harvesters.asyncio.sleep",
                    new_callable=AsyncMock,
                ) as sleep:
                    response = await _get(client, "https://example.test/feed.json")
                    sleep.assert_awaited_once()
            return response, attempts

        response, attempts = asyncio.run(check())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"available")
        self.assertEqual(len(attempts), 2)

    def test_http_fetch_decodes_compressed_response_once(self):
        async def check():
            payload = b'{"daily":{"time":["2026-12-10"]}}'
            compressed = zlib.compress(payload)
            transport = httpx.MockTransport(lambda request: httpx.Response(
                200,
                headers={"Content-Encoding": "deflate"},
                content=compressed,
                request=request,
            ))
            async with httpx.AsyncClient(transport=transport) as client:
                return await _get(client, "https://example.test/forecast")

        response = asyncio.run(check())

        self.assertIsNotNone(response)
        self.assertEqual(response.json(), {"daily": {"time": ["2026-12-10"]}})


if __name__ == "__main__":
    unittest.main()
