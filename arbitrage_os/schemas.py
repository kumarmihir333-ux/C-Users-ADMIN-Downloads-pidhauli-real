from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
