from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import desc

from ..database import get_calibration
from ..models import ArbitrageOpportunity, MarketSignal
from ..seed import network_data
from .routing_and_rails import estimate_transport


def _norm(value: str | None) -> str:
    return " ".join((value or "").casefold().replace("-", " ").split())


def _safe_source_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if not parts.scheme or not parts.hostname:
            return None
        host = parts.hostname
        if parts.port:
            host = f"{host}:{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return None


def _signal_output(signal: MarketSignal) -> dict:
    metadata = signal.extra_data or {}
    public_metadata = {key: metadata[key] for key in (
        "demo", "note", "needs_review", "extraction_mode", "quoted_unit",
        "normalized_unit", "conversion", "seven_day_precipitation_mm",
        "harvest_type", "notice", "manually_verified_at", "verification_note",
    ) if key in metadata}
    safe_source_url = _safe_source_url(signal.source_url)
    return {
        "id": signal.id, "title": signal.title, "signal_type": signal.signal_type,
        "domain": signal.domain, "commodity": signal.commodity, "location": signal.location,
        "region": signal.region, "price_inr_per_tonne": signal.price_inr_per_tonne,
        "quantity_tonnes": signal.quantity_tonnes, "source_name": signal.source_name,
        "source_url": safe_source_url, "source_trust_score": signal.source_trust_score,
        "verified": signal.verified, "is_demo": signal.is_demo,
        "observed_at": signal.observed_at.isoformat() if signal.observed_at else None,
        "metadata": public_metadata,
    }


def signal_snapshot(session, limit: int = 100) -> list[dict]:
    rows = session.query(MarketSignal).order_by(desc(MarketSignal.created_at)).limit(limit).all()
    return [_signal_output(row) for row in rows]


def opportunity_output(row: ArbitrageOpportunity) -> dict:
    return {
        "id": row.id, "title": row.title, "commodity": row.commodity,
        "origin": row.origin, "destination": row.destination,
        "quantity_tonnes": round(row.quantity_tonnes, 2),
        "gross_margin_pct": round(row.gross_margin_pct, 2),
        "net_margin_pct": round(row.net_margin_pct, 2),
        "net_profit_inr": round(row.net_profit_inr, 2),
        "verification_status": row.verification_status,
        "confidence_score": round(row.confidence_score, 3), "transport_mode": row.transport_mode,
        "calculation": row.calculation, "signal_ids": row.signal_ids,
        "explanation": row.explanation, "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def cached_opportunities(session, limit: int = 30) -> list[dict]:
    rows = session.query(ArbitrageOpportunity).filter_by(status="open").order_by(desc(ArbitrageOpportunity.created_at)).limit(limit).all()
    return [opportunity_output(row) for row in rows]


def _get_discount(carriers: list[MarketSignal], origin: str, destination: str) -> float:
    for signal in carriers:
        meta = signal.extra_data or {}
        if _norm(meta.get("origin")) == _norm(origin) and _norm(meta.get("destination")) == _norm(destination):
            try:
                return min(0.65, max(0.0, float(meta.get("discount_fraction", 0))))
            except (TypeError, ValueError):
                continue
    return 0.0


def build_opportunities(session, *, use_osrm: bool = True) -> list[ArbitrageOpportunity]:
    signals = session.query(MarketSignal).order_by(desc(MarketSignal.created_at)).limit(1000).all()
    supplies = [s for s in signals if s.signal_type in {"surplus_supply", "supply_offer"} and s.price_inr_per_tonne and s.location]
    buyers = [s for s in signals if s.signal_type in {"deficit_buyer", "buyer_demand", "demand_offer"} and s.price_inr_per_tonne and s.location]
    carriers = [s for s in signals if s.signal_type == "backhaul_capacity"]
    existing_by_key = {tuple(sorted(row.signal_ids or [])): row.verification_status
                       for row in session.query(ArbitrageOpportunity).filter_by(status="open").all()}
    assumptions = network_data()["planning_assumptions"]
    weights = get_calibration(session)
    opportunities = []
    seen = set()
    for supply in supplies:
        for buyer in buyers:
            if supply.id == buyer.id or _norm(supply.commodity) != _norm(buyer.commodity):
                continue
            if _norm(supply.location) == _norm(buyer.location) or buyer.price_inr_per_tonne <= supply.price_inr_per_tonne:
                continue
            key = (supply.id, buyer.id)
            if key in seen:
                continue
            seen.add(key)
            qty_values = [value for value in (supply.quantity_tonnes, buyer.quantity_tonnes) if value and value > 0]
            if not qty_values:
                continue
            quantity = min(qty_values)
            discount = _get_discount(carriers, supply.location or "", buyer.location or "")
            route = estimate_transport(session, supply.location or "", buyer.location or "", quantity, discount, use_osrm=use_osrm)
            sale_price = buyer.price_inr_per_tonne
            haircuts = weights.portal_price_haircut_pct or {}
            haircut = float(haircuts.get(buyer.source_name, haircuts.get("default", 0.0)))
            sale_price_after_haircut = sale_price * (1 - min(0.8, max(0.0, haircut/100)))
            buy_cost = supply.price_inr_per_tonne * quantity
            revenue = sale_price_after_haircut * quantity
            transport = route["freight_inr_per_tonne"] * quantity
            shrinkage = buy_cost * assumptions["shrinkage_fraction"]
            cess = buy_cost * assumptions["default_mandi_cess_fraction"]
            gst = buy_cost * assumptions["default_gst_fraction"]
            commission = revenue * assumptions["broker_commission_fraction"]
            total_cost = buy_cost + transport + shrinkage + cess + gst + commission
            profit = revenue - total_cost
            net_margin = profit / max(total_cost, 1) * 100
            gross_margin = (sale_price_after_haircut - supply.price_inr_per_tonne) / supply.price_inr_per_tonne * 100
            if profit <= 0:
                continue
            sample = supply.is_demo or buyer.is_demo
            fully_verified = supply.verified and buyer.verified and not sample
            trust = min(supply.source_trust_score, buyer.source_trust_score)
            verification = "demo" if sample else ("verified" if fully_verified else "unverified")
            if existing_by_key.get(tuple(sorted(key))) == verification:
                continue
            calc = {
                **route, "buy_price_inr_per_tonne": supply.price_inr_per_tonne,
                "sale_price_inr_per_tonne": sale_price,
                "haircut_sale_price_inr_per_tonne": round(sale_price_after_haircut, 2),
                "buyer_portal_haircut_pct": round(haircut, 2),
                "quantity_tonnes": round(quantity, 2), "purchase_cost_inr": round(buy_cost, 2),
                "transport_cost_inr": round(transport, 2), "shrinkage_cost_inr": round(shrinkage, 2),
                "mandi_cess_inr": round(cess, 2), "gst_inr": round(gst, 2),
                "broker_commission_inr": round(commission, 2), "total_cost_inr": round(total_cost, 2),
                "revenue_inr": round(revenue, 2), "net_profit_inr": round(profit, 2),
                "assumptions": assumptions,
            }
            title = f"{supply.commodity.title()} spread: {supply.location} → {buyer.location}"
            opportunity = ArbitrageOpportunity(
                title=title[:300], commodity=supply.commodity or "unknown", origin=supply.location or "Unknown",
                destination=buyer.location or "Unknown", quantity_tonnes=quantity,
                gross_margin_pct=gross_margin, net_margin_pct=net_margin, net_profit_inr=profit,
                verification_status=verification, confidence_score=trust,
                transport_mode=route["mode"], calculation=calc, signal_ids=[supply.id, buyer.id],
                explanation=("Illustrative seed scenario. Do not treat as a live quote." if sample else
                             "Calculated from recorded signal prices and route-cost assumptions; confirm every input before acting."),
            )
            opportunities.append(opportunity)
    session.add_all(opportunities)
    weights.predicted_count += len(opportunities)
    session.commit()
    return opportunities
