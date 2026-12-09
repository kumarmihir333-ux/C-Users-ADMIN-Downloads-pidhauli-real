import json
import unittest
from datetime import datetime, timezone

from arbitrage_os.engine.cross_domain_matcher import signal_is_fresh
from arbitrage_os.ingestion.public_harvesters import _parse_feed
from arbitrage_os.models import MarketSignal


class PublicFeedParsingTests(unittest.TestCase):
    def test_explicit_trade_types_and_source_timestamps_are_preserved(self):
        observed_at = datetime.now(timezone.utc).isoformat()
        payload = json.dumps({"records": [
            {
                "signal_type": "supply_offer",
                "title": "Current maize supply",
                "commodity": "maize",
                "location": "Purnia",
                "price_inr_per_quintal": 2050,
                "available_tonnes": 12,
                "observed_at": observed_at,
            },
            {
                "side": "buyer",
                "title": "Current maize demand",
                "commodity": "maize",
                "location": "Patna",
                "price_inr_per_tonne": 25500,
                "quantity_tonnes": 10,
                "observed_at": observed_at,
            },
        ]}).encode()

        signals = _parse_feed(payload, "Regional trade feed", "https://example.test/feed.json")

        self.assertEqual([item["signal_type"] for item in signals], ["supply_offer", "deficit_buyer"])
        self.assertEqual(signals[0]["price_inr_per_tonne"], 20500)
        self.assertEqual(signals[0]["quantity_tonnes"], 12)
        self.assertEqual(signals[0]["extra_data"]["conversion"], "x10")
        self.assertFalse(signals[0]["extra_data"]["observation_time_inferred"])
        model = MarketSignal(
            title=signals[0]["title"], signal_type=signals[0]["signal_type"],
            observed_at=signals[0]["observed_at"], extra_data=signals[0]["extra_data"],
        )
        self.assertTrue(signal_is_fresh(model))

    def test_feed_offer_without_source_timestamp_is_not_fresh(self):
        payload = json.dumps({"records": [{
            "signal_type": "surplus_supply",
            "commodity": "maize",
            "location": "Purnia",
            "price_inr_per_tonne": 20500,
            "quantity_tonnes": 12,
        }]}).encode()

        signal = _parse_feed(payload, "Regional trade feed", "https://example.test/feed.json")[0]
        model = MarketSignal(
            title=signal["title"], signal_type=signal["signal_type"],
            observed_at=signal["observed_at"], extra_data=signal["extra_data"],
        )
        self.assertTrue(signal["extra_data"]["observation_time_inferred"])
        self.assertFalse(signal_is_fresh(model))

    def test_old_source_timestamp_stays_stale_after_harvesting(self):
        old_timestamp = (datetime.now(timezone.utc).timestamp() - 48 * 60 * 60) * 1000
        payload = json.dumps({"records": [{
            "signal_type": "supply_offer",
            "commodity": "maize",
            "location": "Purnia",
            "price_inr_per_tonne": 20500,
            "quantity_tonnes": 12,
            "timestamp": str(old_timestamp),
        }]}).encode()

        signal = _parse_feed(payload, "Regional trade feed", "https://example.test/feed.json")[0]
        model = MarketSignal(
            title=signal["title"], signal_type=signal["signal_type"],
            observed_at=signal["observed_at"], extra_data=signal["extra_data"],
        )
        self.assertFalse(signal["extra_data"]["observation_time_inferred"])
        self.assertFalse(signal_is_fresh(model))

    def test_carrier_route_metadata_is_preserved_for_verified_matching(self):
        payload = json.dumps({"records": [{
            "signal_type": "backhaul_capacity",
            "origin": "Purnia",
            "destination": "Patna",
            "quantity_tonnes": 10,
            "discount_fraction": 0.38,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }]}).encode()

        signal = _parse_feed(payload, "Regional trade feed", "https://example.test/feed.json")[0]

        self.assertEqual(signal["extra_data"]["origin"], "Purnia")
        self.assertEqual(signal["extra_data"]["destination"], "Patna")
        self.assertEqual(signal["extra_data"]["discount_fraction"], 0.38)
        self.assertFalse(signal["verified"])


if __name__ == "__main__":
    unittest.main()
