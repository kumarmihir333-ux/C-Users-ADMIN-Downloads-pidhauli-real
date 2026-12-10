import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import app
from arbitrage_os.engine.gap_analysis import analyze_signal_gaps
from arbitrage_os.models import Base, MarketSignal
import routes.arbitrage as arbitrage_routes


class GapAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.signal_number = 0

    def make_signal(
        self,
        signal_type,
        *,
        commodity="maize",
        location="Purnia",
        region="Bihar",
        price=20000,
        observed_at=None,
        verified=False,
        is_demo=False,
        source_name="test source",
    ):
        self.signal_number += 1
        return MarketSignal(
            id=f"test-signal-{self.signal_number}",
            title=f"{signal_type} test record",
            signal_type=signal_type,
            domain="agriculture",
            commodity=commodity,
            location=location,
            region=region,
            price_inr_per_tonne=price,
            quantity_tonnes=10,
            source_name=source_name,
            source_trust_score=0.5,
            verified=verified,
            is_demo=is_demo,
            observed_at=observed_at or self.now,
            extra_data={},
        )

    def test_unmatched_supply_uses_only_fresh_records_from_same_demo_class(self):
        supply = self.make_signal("supply_offer")
        same_location_buyer = self.make_signal("buyer_demand", location="Purnia")
        demo_buyer = self.make_signal("buyer_demand", location="Patna", is_demo=True)

        gaps = analyze_signal_gaps(
            [supply, same_location_buyer, demo_buyer],
            now=self.now,
        )

        real_supply_gaps = [gap for gap in gaps if gap["kind"] == "unmatched_supply" and not gap["is_demo"]]
        self.assertEqual(len(real_supply_gaps), 1)
        self.assertIn("current cache", real_supply_gaps[0]["summary"])

    def test_cross_market_buyer_suppresses_unmatched_supply(self):
        supply = self.make_signal("surplus_supply", location="Purnia")
        buyer = self.make_signal("buyer_demand", location="Patna")

        gaps = analyze_signal_gaps([supply, buyer], now=self.now)

        self.assertFalse(any(gap["kind"] == "unmatched_supply" for gap in gaps))
        self.assertFalse(any(gap["kind"] == "unmatched_demand" for gap in gaps))

    def test_benchmark_difference_is_context_not_a_deal_claim(self):
        quote = self.make_signal("supply_offer", price=900, source_name="seller quote")
        benchmark = self.make_signal(
            "market_price", price=1000, source_name="mandi feed",
        )

        gaps = analyze_signal_gaps([quote, benchmark], now=self.now)
        variance = next(gap for gap in gaps if gap["kind"] == "benchmark_variance")

        self.assertIn("10.0% below", variance["summary"])
        self.assertIn("not a confirmed", variance["summary"])
        self.assertEqual(variance["evidence_count"], 2)

    def test_context_overlap_requires_matching_location_and_disclaims_causality(self):
        quote = self.make_signal("supply_offer", location="Purnia")
        context = self.make_signal(
            "weather_tailwind", commodity=None, location="Purnia",
        )
        unrelated = self.make_signal(
            "policy_tailwind", commodity=None, location="Patna",
        )

        gaps = analyze_signal_gaps([quote, context, unrelated], now=self.now)
        overlaps = [gap for gap in gaps if gap["kind"] == "context_overlap"]

        self.assertEqual(len(overlaps), 1)
        self.assertIn("does not establish a causal effect", overlaps[0]["summary"])

    def test_stale_and_unjoinable_quotes_are_reported_appropriately(self):
        stale = self.make_signal(
            "buyer_demand", location="Patna",
            observed_at=self.now - timedelta(hours=25),
        )
        incomplete = self.make_signal("supply_offer", location=None)
        missing_terms = self.make_signal(
            "buyer_demand", location="Patna", price=None,
        )
        missing_terms.quantity_tonnes = None

        gaps = analyze_signal_gaps([stale, incomplete, missing_terms], now=self.now)

        self.assertFalse(any(
            evidence["id"] == stale.id
            for gap in gaps for evidence in gap["evidence"]
        ))
        joinability = [gap for gap in gaps if gap["kind"] == "joinability_gap"]
        self.assertTrue(any("location" in gap["title"] for gap in joinability))
        self.assertTrue(any("price, quantity" in gap["title"] for gap in joinability))


class GapEndpointTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.original_session_factory = arbitrage_routes.SessionLocal
        arbitrage_routes.SessionLocal = self.session_factory
        self.client = app.test_client()

    def tearDown(self):
        arbitrage_routes.SessionLocal = self.original_session_factory
        self.engine.dispose()

    def test_dashboard_renders_the_cross_source_view(self):
        response = self.client.get("/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Cross-source gaps", response.data)
        self.assertIn(b'id="gapsView"', response.data)

    def test_gaps_endpoint_returns_cached_explainable_results(self):
        with self.session_factory.begin() as session:
            session.add(MarketSignal(
                title="Supply record missing its market",
                signal_type="supply_offer",
                domain="agriculture",
                commodity="maize",
                location=None,
                region="Bihar",
                source_name="test source",
                observed_at=datetime.now(timezone.utc),
            ))

        response = self.client.get("/gaps")

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["cached"])
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["gaps"][0]["kind"], "joinability_gap")


if __name__ == "__main__":
    unittest.main()
