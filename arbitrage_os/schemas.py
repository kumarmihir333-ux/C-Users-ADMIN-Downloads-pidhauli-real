from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SignalInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=300)
    signal_type: str = Field(default="market_update", max_length=60)
    domain: str = Field(default="general", max_length=80)
    commodity: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=160)
    region: str | None = Field(default=None, max_length=120)
    price_inr_per_tonne: float | None = Field(default=None, ge=0, le=100_000_000)
    quantity_tonnes: float | None = Field(default=None, ge=0, le=10_000_000)
    source_name: str = Field(default="user submission", max_length=200)
    source_url: str | None = Field(default=None, max_length=2000)
    observed_at: datetime | None = None
    extra_data: dict = Field(default_factory=dict)


class OutcomeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str | None = None
    signal_id: str | None = None
    outcome: Literal["closed", "fake_price", "high_freight", "rejected"]
    actual_sale_price_inr_per_tonne: float | None = Field(default=None, ge=0, le=100_000_000)
    actual_freight_inr_per_tonne: float | None = Field(default=None, ge=0, le=10_000_000)
    source_name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=3000)


class DealOperationsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_type: Literal[
        "call", "stock_check", "quality_check", "terms_confirmation",
        "loading_check", "payment_update", "note",
    ]
    operator_name: str = Field(min_length=2, max_length=80)
    note: str = Field(min_length=3, max_length=2000)
    party: Literal["seller", "buyer", "carrier", "other"] | None = None
    result: str | None = Field(default=None, max_length=300)
    stage: Literal[
        "lead", "supplier_contacted", "buyer_contacted", "stock_verified",
        "quality_checked", "terms_confirmed", "loading", "in_transit",
        "payment_pending", "paid", "closed", "blocked",
    ] | None = None
    verified_stock_tonnes: float | None = Field(default=None, ge=0, le=10_000_000)
    moisture_pct: float | None = Field(default=None, ge=0, le=100)
    quality_grade: str | None = Field(default=None, max_length=120)
    agreed_buy_price_inr_per_tonne: float | None = Field(default=None, gt=0, le=100_000_000)
    agreed_sale_price_inr_per_tonne: float | None = Field(default=None, gt=0, le=100_000_000)
    confirmed_freight_inr_per_tonne: float | None = Field(default=None, ge=0, le=10_000_000)
    broker_fee_fraction: float | None = Field(default=None, ge=0, le=0.05)
    broker_fee_payer: Literal["seller", "buyer", "split"] | None = None
    terms_reference: str | None = Field(default=None, min_length=2, max_length=200)
    payment_status: Literal["unknown", "pending", "partial", "paid", "overdue", "disputed"] | None = None
    payment_received_inr: float | None = Field(default=None, ge=0, le=1_000_000_000_000)

    @model_validator(mode="after")
    def validate_event_details(self):
        if self.stage == "terms_confirmed" and self.event_type != "terms_confirmation":
            raise ValueError("Confirm commercial terms with a terms_confirmation event.")
        if self.stage == "stock_verified" and self.event_type != "stock_check":
            raise ValueError("Confirm stock with a stock_check event.")
        if self.stage == "stock_verified" and (self.verified_stock_tonnes is None or self.verified_stock_tonnes <= 0):
            raise ValueError("Stock cannot be marked verified without a positive physical quantity.")
        if self.stage == "quality_checked" and self.event_type != "quality_check":
            raise ValueError("Confirm quality with a quality_check event.")
        if self.stage == "paid" and (self.event_type != "payment_update" or self.payment_status != "paid"):
            raise ValueError("Mark a deal paid only in a payment_update event with paid status.")
        if self.event_type == "call" and self.party is None:
            raise ValueError("A call log must identify whether the seller, buyer, or carrier was contacted.")
        if self.event_type == "stock_check" and self.verified_stock_tonnes is None:
            raise ValueError("A stock check must record the physically verified quantity.")
        if self.event_type == "quality_check" and self.moisture_pct is None and not self.quality_grade:
            raise ValueError("A quality check must record moisture or the observed grade.")
        if self.event_type == "terms_confirmation" and any(value is None for value in (
            self.agreed_buy_price_inr_per_tonne,
            self.agreed_sale_price_inr_per_tonne,
            self.broker_fee_fraction,
            self.broker_fee_payer,
            self.terms_reference,
        )):
            raise ValueError("Written terms must include both prices, broker-fee rate, fee payer, and a document reference.")
        if self.event_type == "payment_update" and self.payment_status is None:
            raise ValueError("A payment update must include the current payment status.")
        if self.payment_status in {"partial", "paid"} and (
            self.payment_received_inr is None or self.payment_received_inr <= 0
        ):
            raise ValueError("Partial or paid status must include a positive amount received so far.")
        return self
