import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from arbitrage_os.engine.cross_domain_matcher import (
    build_opportunities,
    cached_opportunities,
    opportunity_output,
)
from arbitrage_os.models import ArbitrageOpportunity, Base, MarketSignal


class BrokerEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, expire_on_commit=False)()
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def add_signal(
        self, signal_type, location, price=None, quantity=10, *, observed_at=None,
        verified=False, extra_data=None,
    ):
        signal = MarketSignal(
            title=f"{signal_type} at {location}",
            signal_type=signal_type,
            domain="agriculture",
            commodity="maize",
            location=location,
            region="Bihar",
            price_inr_per_tonne=price,
            quantity_tonnes=quantity,
            source_name="test source",
            source_trust_score=0.8,
            verified=verified,
            is_demo=False,
            observed_at=observed_at or self.now,
            extra_data=extra_data or {},
        )
        self.session.add(signal)
        self.session.flush()
        return signal

    def add_pair(self, *, supply_observed_at=None):
        supply = self.add_signal(
            "surplus_supply", "Purnia", 20500, observed_at=supply_observed_at,
        )
        buyer = self.add_signal("buyer_demand", "Patna", 25500)
        return supply, buyer

    def test_commission_is_reported_separately_and_discount_defaults_to_zero(self):
        self.add_pair()
        opportunities = build_opportunities(self.session, use_osrm=False)

        self.assertEqual(len(opportunities), 1)
        row = opportunities[0]
        self.assertEqual(row.calculation["backhaul_discount_fraction"], 0)
        self.assertAlmostEqual(row.calculation["broker_fee_income_inr"], 25500 * 10 * 0.03)
        self.assertAlmostEqual(row.calculation["broker_fee_inr_per_quintal"], 76.5)
        self.assertEqual(row.net_profit_inr, row.calculation["trade_surplus_after_fee_inr"])
        self.assertEqual(opportunity_output(row)["broker_fee_estimate_inr"], 7650)

    def test_only_verified_fresh_sufficient_capacity_gets_discount(self):
        supply, _ = self.add_pair()
        carrier = self.add_signal(
            "backhaul_capacity", "Purnia", quantity=10, verified=True,
            extra_data={"origin": "Purnia", "destination": "Patna", "discount_fraction": 0.38},
        )
        opportunities = build_opportunities(self.session, use_osrm=False)
        self.assertEqual(opportunities[0].calculation["carrier_signal_id"], carrier.id)
        self.assertEqual(opportunities[0].calculation["backhaul_discount_fraction"], 0.38)

    def test_unverified_carrier_does_not_get_discount(self):
        self.add_pair()
        self.add_signal(
            "backhaul_capacity", "Purnia", quantity=10,
            extra_data={"origin": "Purnia", "destination": "Patna", "discount_fraction": 0.38},
        )

        opportunity = build_opportunities(self.session, use_osrm=False)[0]
        self.assertEqual(opportunity.calculation["backhaul_discount_fraction"], 0)
        self.assertIsNone(opportunity.calculation["carrier_signal_id"])

    def test_insufficient_carrier_capacity_does_not_get_discount(self):
        self.add_pair()
        self.add_signal(
            "backhaul_capacity", "Purnia", quantity=9, verified=True,
            extra_data={"origin": "Purnia", "destination": "Patna", "discount_fraction": 0.38},
        )

        opportunity = build_opportunities(self.session, use_osrm=False)[0]
        self.assertEqual(opportunity.calculation["backhaul_discount_fraction"], 0)

    def test_stale_offers_are_not_matched_and_stale_cached_opportunities_expire(self):
        supply, buyer = self.add_pair(supply_observed_at=self.now - timedelta(hours=25))
        stale = ArbitrageOpportunity(
            title="Old offer pair", commodity="maize", origin="Purnia", destination="Patna",
            quantity_tonnes=10, gross_margin_pct=10, net_margin_pct=5, net_profit_inr=100,
            verification_status="unverified", confidence_score=0.5, transport_mode="road",
            calculation={"calculation_version": 2, "backhaul_discount_fraction": 0},
            signal_ids=[supply.id, buyer.id], status="open",
        )
        self.session.add(stale)
        self.session.commit()

        self.assertEqual(cached_opportunities(self.session), [])
        self.assertEqual(build_opportunities(self.session, use_osrm=False), [])
        self.assertEqual(stale.status, "expired")

    def test_new_verified_carrier_replaces_previous_no_discount_calculation(self):
        self.add_pair()
        first = build_opportunities(self.session, use_osrm=False)[0]
        self.assertEqual(first.calculation["backhaul_discount_fraction"], 0)

        carrier = self.add_signal(
            "backhaul_capacity", "Purnia", quantity=10, verified=True,
            extra_data={"origin": "Purnia", "destination": "Patna", "discount_fraction": 0.38},
        )
        replacement = build_opportunities(self.session, use_osrm=False)

        self.assertEqual(len(replacement), 1)
        self.assertEqual(first.status, "superseded")
        self.assertEqual(replacement[0].calculation["carrier_signal_id"], carrier.id)
        self.assertEqual(replacement[0].calculation["backhaul_discount_fraction"], 0.38)


if __name__ == "__main__":
    unittest.main()
