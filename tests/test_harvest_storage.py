import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from arbitrage_os.ingestion.storage import store_harvested_signals
from arbitrage_os.models import ArbitrageOpportunity, Base, MarketSignal


class HarvestStorageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()

    def record(self, price=20500, quantity=10):
        return {
            "title": "Current maize offer",
            "signal_type": "supply_offer",
            "domain": "agriculture",
            "commodity": "maize",
            "location": "Purnia",
            "region": "Bihar",
            "price_inr_per_tonne": price,
            "quantity_tonnes": quantity,
            "source_name": "Authorized feed",
            "source_url": "https://example.test/maize",
            "source_trust_score": 0.6,
            "verified": False,
            "is_demo": False,
            "observed_at": datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc),
            "raw_excerpt": "Offer record",
            "extra_data": {"observation_time_inferred": False},
        }

    def test_repeat_harvest_is_idempotent_and_refreshes_changed_records(self):
        record = self.record()
        with self.session_factory.begin() as session:
            initial = store_harvested_signals(session, [record])
        self.assertEqual(initial["new_signals"], 1)

        with self.session_factory.begin() as session:
            repeated = store_harvested_signals(session, [record])
        self.assertEqual(repeated["unchanged_signals"], 1)

        with self.session_factory.begin() as session:
            signal = session.query(MarketSignal).one()
            signal.verified = True
            signal.extra_data = {
                "observation_time_inferred": False,
                "manually_verified_at": "2026-12-10T08:30:00+00:00",
                "verification_note": "Checked against source.",
            }
            opportunity = ArbitrageOpportunity(
                title="Current maize spread",
                commodity="maize",
                origin="Purnia",
                destination="Patna",
                quantity_tonnes=10,
                gross_margin_pct=10,
                net_margin_pct=5,
                net_profit_inr=1000,
                verification_status="verified",
                confidence_score=0.9,
                transport_mode="road",
                signal_ids=[signal.id],
                status="open",
            )
            session.add(opportunity)
            session.flush()
            opportunity_id = opportunity.id

        with self.session_factory.begin() as session:
            updated = store_harvested_signals(session, [self.record(price=22000)])
            signal = session.query(MarketSignal).one()
            opportunity = session.get(ArbitrageOpportunity, opportunity_id)

        self.assertEqual(updated["updated_signals"], 1)
        self.assertEqual(signal.price_inr_per_tonne, 22000)
        self.assertFalse(signal.verified)
        self.assertTrue(signal.extra_data["needs_review"])
        self.assertNotIn("manually_verified_at", signal.extra_data)
        self.assertEqual(opportunity.status, "expired")

    def test_duplicate_records_in_a_single_batch_are_not_inserted_twice(self):
        record = self.record()
        with self.session_factory.begin() as session:
            counts = store_harvested_signals(session, [record, record])
            self.assertEqual(session.query(MarketSignal).count(), 1)

        self.assertEqual(counts["new_signals"], 1)
        self.assertEqual(counts["unchanged_signals"], 1)


if __name__ == "__main__":
    unittest.main()
