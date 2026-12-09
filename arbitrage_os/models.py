from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class MarketSignal(Base):
    __tablename__ = "market_signals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    signal_type: Mapped[str] = mapped_column(String(60), index=True, default="market_update")
    domain: Mapped[str] = mapped_column(String(80), index=True, default="general")
    commodity: Mapped[str | None] = mapped_column(String(120), index=True)
    location: Mapped[str | None] = mapped_column(String(160), index=True)
    region: Mapped[str | None] = mapped_column(String(120))
    price_inr_per_tonne: Mapped[float | None] = mapped_column(Float)
    quantity_tonnes: Mapped[float | None] = mapped_column(Float)
    source_name: Mapped[str] = mapped_column(String(200), default="user submission")
    source_url: Mapped[str | None] = mapped_column(String(2000))
    source_trust_score: Mapped[float] = mapped_column(Float, default=0.5)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_excerpt: Mapped[str | None] = mapped_column(Text)
    extra_data: Mapped[dict] = mapped_column("metadata_json", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ArbitrageOpportunity(Base):
    __tablename__ = "arbitrage_opportunities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    commodity: Mapped[str] = mapped_column(String(120), index=True)
    origin: Mapped[str] = mapped_column(String(160))
    destination: Mapped[str] = mapped_column(String(160))
    quantity_tonnes: Mapped[float] = mapped_column(Float)
    gross_margin_pct: Mapped[float] = mapped_column(Float)
    net_margin_pct: Mapped[float] = mapped_column(Float)
    net_profit_inr: Mapped[float] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(String(30), default="unverified", index=True)
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0)
    transport_mode: Mapped[str] = mapped_column(String(30), default="road")
    calculation: Mapped[dict] = mapped_column(JSON, default=dict)
    signal_ids: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    outcomes: Mapped[list["DealOutcomeLog"]] = relationship(back_populates="opportunity")


class DealOutcomeLog(Base):
    __tablename__ = "deal_outcome_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("arbitrage_opportunities.id"), index=True)
    signal_id: Mapped[str | None] = mapped_column(ForeignKey("market_signals.id"), index=True)
    outcome: Mapped[str] = mapped_column(String(40), index=True)
    actual_sale_price_inr_per_tonne: Mapped[float | None] = mapped_column(Float)
    actual_freight_inr_per_tonne: Mapped[float | None] = mapped_column(Float)
    source_name: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    opportunity: Mapped[ArbitrageOpportunity | None] = relationship(back_populates="outcomes")


class LearnedCalibration(Base):
    __tablename__ = "learned_calibration"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    freight_multipliers: Mapped[dict] = mapped_column(JSON, default=lambda: {"default": 1.0})
    portal_price_haircut_pct: Mapped[dict] = mapped_column(JSON, default=lambda: {"default": 0.0})
    source_trust_scores: Mapped[dict] = mapped_column(JSON, default=lambda: {"default": 0.5})
    predicted_count: Mapped[int] = mapped_column(Integer, default=0)
    outcomes_count: Mapped[int] = mapped_column(Integer, default=0)
    closed_count: Mapped[int] = mapped_column(Integer, default=0)
    favorable_count: Mapped[int] = mapped_column(Integer, default=0)
    mean_absolute_price_error_pct: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
