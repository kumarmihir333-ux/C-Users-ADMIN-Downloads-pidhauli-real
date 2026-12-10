import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import app
from arbitrage_os.models import ArbitrageOpportunity, Base, MarketSignal
import routes.arbitrage as arbitrage_routes


ADMIN_KEY = "test-admin-key-" + ("x" * 40)


class DealOperationsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.original_session_factory = arbitrage_routes.SessionLocal
        arbitrage_routes.SessionLocal = self.session_factory
        self.env_patch = patch.dict(os.environ, {
            "ADMIN_API_KEY": ADMIN_KEY,
            "ADMIN_AUTH_REQUIRED": "true",
        })
        self.env_patch.start()
        self.client = app.test_client()
        self.opportunity_id = self.add_opportunity()

    def tearDown(self):
        arbitrage_routes.SessionLocal = self.original_session_factory
        self.env_patch.stop()
        self.engine.dispose()

    def add_opportunity(self, *, demo=False, stale=False):
        observed_at = datetime.now(timezone.utc) - (timedelta(hours=30) if stale else timedelta())
        with self.session_factory.begin() as session:
            signals = [
                MarketSignal(
                    title="Seller maize offer" if index == 0 else "Buyer maize demand",
                    signal_type="surplus_supply" if index == 0 else "deficit_buyer",
                    domain="agriculture", commodity="maize",
                    location="Purnia" if index == 0 else "Patna", region="Bihar",
                    price_inr_per_tonne=20500 if index == 0 else 25500,
                    quantity_tonnes=20, source_name="test feed", source_trust_score=0.8,
                    verified=False, is_demo=demo, observed_at=observed_at,
                )
                for index in range(2)
            ]
            session.add_all(signals)
            session.flush()
            opportunity = ArbitrageOpportunity(
                title="Maize Purnia to Patna", commodity="maize",
                origin="Purnia", destination="Patna", quantity_tonnes=20,
                gross_margin_pct=20, net_margin_pct=10, net_profit_inr=10000,
                verification_status="demo" if demo else "unverified",
                confidence_score=0.8, transport_mode="road",
                calculation={"calculation_version": 2, "backhaul_discount_fraction": 0},
                signal_ids=[signal.id for signal in signals], status="open",
            )
            session.add(opportunity)
            session.flush()
            return opportunity.id

    def admin_headers(self):
        return {"X-Admin-Key": ADMIN_KEY}

    def test_operations_require_admin_and_record_audited_state(self):
        url = f"/opportunities/{self.opportunity_id}/operations"
        unauthorized = self.client.get(url)
        self.assertEqual(unauthorized.status_code, 401)

        stock_check = self.client.post(url, headers=self.admin_headers(), json={
            "event_type": "stock_check", "operator_name": "Asha",
            "party": "seller", "stage": "stock_verified",
            "verified_stock_tonnes": 18.5, "note": "Physical stock and bags counted.",
        })
        self.assertEqual(stock_check.status_code, 201)
        self.assertEqual(stock_check.get_json()["case"]["verified_stock_tonnes"], 18.5)

        terms = self.client.post(url, headers=self.admin_headers(), json={
            "event_type": "terms_confirmation", "operator_name": "Asha",
            "party": "buyer", "stage": "terms_confirmed",
            "agreed_buy_price_inr_per_tonne": 20500,
            "agreed_sale_price_inr_per_tonne": 25500,
            "confirmed_freight_inr_per_tonne": 1200,
            "broker_fee_fraction": 0.03, "broker_fee_payer": "seller",
            "terms_reference": "RATE-MZ-001",
            "note": "Rates and 3% seller-paid fee confirmed in written terms.",
        })
        self.assertEqual(terms.status_code, 200)

        payment = self.client.post(url, headers=self.admin_headers(), json={
            "event_type": "payment_update", "operator_name": "Asha",
            "payment_status": "partial", "payment_received_inr": 50000,
            "note": "Advance payment received; balance pending.",
        })
        self.assertEqual(payment.status_code, 200)

        response = self.client.get(url, headers=self.admin_headers())
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["case"]["stage"], "terms_confirmed")
        self.assertEqual(payload["case"]["payment_status"], "partial")
        self.assertEqual(payload["case"]["payment_received_inr"], 50000)
        self.assertEqual(payload["case"]["terms_reference"], "RATE-MZ-001")
        self.assertEqual(len(payload["events"]), 3)
        self.assertEqual(payload["events"][0]["snapshot"]["broker_fee_payer"], "seller")

    def test_operations_are_public_when_admin_auth_is_disabled(self):
        url = f"/opportunities/{self.opportunity_id}/operations"
        with patch.dict(os.environ, {"ADMIN_AUTH_REQUIRED": "false"}):
            read_response = self.client.get(url)
            write_response = self.client.post(url, json={
                "event_type": "stock_check", "operator_name": "Visitor",
                "party": "seller", "stage": "stock_verified",
                "verified_stock_tonnes": 12, "note": "Public-mode access test.",
            })
        self.assertEqual(read_response.status_code, 200)
        self.assertEqual(write_response.status_code, 201)

    def test_terms_confirmation_requires_rates_and_written_fee_payer(self):
        url = f"/opportunities/{self.opportunity_id}/operations"
        response = self.client.post(url, headers=self.admin_headers(), json={
            "event_type": "terms_confirmation", "operator_name": "Asha",
            "stage": "terms_confirmed", "note": "Terms were discussed.",
        })
        self.assertEqual(response.status_code, 422)
        payload = self.client.get(url, headers=self.admin_headers()).get_json()
        self.assertIsNone(payload["case"])
        self.assertEqual(payload["events"], [])

    def test_demo_and_stale_opportunities_are_not_operable(self):
        demo_id = self.add_opportunity(demo=True)
        stale_id = self.add_opportunity(stale=True)
        for opportunity_id in (demo_id, stale_id):
            response = self.client.get(
                f"/opportunities/{opportunity_id}/operations",
                headers=self.admin_headers(),
            )
            self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
