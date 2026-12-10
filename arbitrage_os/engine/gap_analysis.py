from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..models import MarketSignal
from .cross_domain_matcher import signal_is_fresh

SUPPLY_TYPES = frozenset({"surplus_supply", "supply_offer"})
BUYER_TYPES = frozenset({"deficit_buyer", "buyer_demand", "demand_offer"})
QUOTE_TYPES = SUPPLY_TYPES | BUYER_TYPES
CONTEXT_TYPES = frozenset({
    "market_update", "policy_tailwind", "weather_tailwind", "rail_tariff",
    "toll_disruption", "logistics_vehicle_trend",
})
JOINABLE_TYPES = QUOTE_TYPES | {"market_price"}
MIN_BENCHMARK_VARIANCE_PCT = 2
MIN_MARKET_SPREAD_PCT = 2
MIN_WEATHER_SPREAD_MM = 5
MAX_MARKET_OBSERVATION_DELTA_HOURS = 24


def _norm(value: str | None) -> str:
    return " ".join((value or "").casefold().replace("-", " ").split())


def _observed_at(signal: MarketSignal) -> datetime:
    value = signal.observed_at or signal.created_at
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _evidence(signal: MarketSignal) -> dict:
    return {
        "id": signal.id,
        "title": signal.title,
        "signal_type": signal.signal_type,
        "commodity": signal.commodity,
        "location": signal.location,
        "source_name": signal.source_name,
        "price_inr_per_tonne": signal.price_inr_per_tonne,
        "quantity_tonnes": signal.quantity_tonnes,
        "observed_at": _observed_at(signal).isoformat(),
        "verified": signal.verified,
        "is_demo": signal.is_demo,
    }


def _gap(
    kind: str,
    title: str,
    summary: str,
    next_step: str,
    evidence: list[MarketSignal],
    *,
    is_demo: bool,
    total_count: int | None = None,
) -> dict:
    unique_evidence = {signal.id: signal for signal in evidence}
    rows = list(unique_evidence.values())
    return {
        "id": f"{kind}:{':'.join(signal.id for signal in rows)}",
        "kind": kind,
        "title": title,
        "summary": summary,
        "next_step": next_step,
        "evidence": [_evidence(signal) for signal in rows],
        "evidence_count": total_count if total_count is not None else len(rows),
        "source_labels": len({
            signal.source_name.casefold() for signal in rows if signal.source_name
        }),
        "verified_shown_count": sum(signal.verified for signal in rows),
        "is_demo": is_demo,
    }


def _location_scope_matches(left: MarketSignal, right: MarketSignal) -> bool:
    left_location, right_location = _norm(left.location), _norm(right.location)
    if left_location and right_location:
        return left_location == right_location
    left_region, right_region = _norm(left.region), _norm(right.region)
    return bool(left_region and left_region == right_region)


def _weather_forecast(signal: MarketSignal) -> tuple[tuple[str, ...], float] | None:
    metadata = signal.extra_data
    if not isinstance(metadata, dict):
        return None
    forecast = metadata.get("forecast")
    if not isinstance(forecast, dict):
        return None
    dates = forecast.get("time")
    if not isinstance(dates, list) or not dates or not all(
        isinstance(date, str) and date for date in dates
    ):
        return None
    try:
        rainfall = float(metadata["seven_day_precipitation_mm"])
    except (KeyError, TypeError, ValueError):
        return None
    if rainfall < 0:
        return None
    return tuple(dates), rainfall


def analyze_signal_gaps(
    signals: list[MarketSignal],
    *,
    now: datetime | None = None,
) -> list[dict]:
    """Return explainable cross-source patterns from fresh cached signals only."""
    reference_time = now or datetime.now(timezone.utc)
    current = sorted(
        (signal for signal in signals if signal_is_fresh(signal, reference_time)),
        key=_observed_at,
        reverse=True,
    )
    results: list[dict] = []

    market_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    weather_groups: dict[
        tuple[bool, str, tuple[str, ...]], list[tuple[MarketSignal, float]]
    ] = {}
    for signal in current:
        if signal.signal_type == "market_price":
            commodity, region, location = (
                _norm(signal.commodity), _norm(signal.region), _norm(signal.location)
            )
            if (
                commodity and region and location
                and signal.price_inr_per_tonne is not None
                and signal.price_inr_per_tonne > 0
            ):
                market_groups.setdefault(
                    (signal.is_demo, commodity, region), [],
                ).append(signal)
        elif signal.signal_type == "weather_tailwind":
            region = _norm(signal.region)
            location = _norm(signal.location)
            forecast = _weather_forecast(signal)
            if region and location and forecast:
                dates, rainfall = forecast
                weather_groups.setdefault(
                    (signal.is_demo, region, dates), [],
                ).append((signal, rainfall))

    for (is_demo, _commodity, _region), records in market_groups.items():
        latest_by_location: dict[str, MarketSignal] = {}
        for signal in records:
            latest_by_location.setdefault(_norm(signal.location), signal)
        locations = list(latest_by_location.values())
        if len(locations) < 2:
            continue
        low = min(locations, key=lambda signal: signal.price_inr_per_tonne or 0)
        high = max(locations, key=lambda signal: signal.price_inr_per_tonne or 0)
        if abs(_observed_at(high) - _observed_at(low)) > timedelta(
            hours=MAX_MARKET_OBSERVATION_DELTA_HOURS
        ):
            continue
        low_price = low.price_inr_per_tonne
        high_price = high.price_inr_per_tonne
        if low_price is None or high_price is None:
            continue
        spread_pct = (high_price - low_price) / ((high_price + low_price) / 2) * 100
        if spread_pct < MIN_MARKET_SPREAD_PCT:
            continue
        results.append(_gap(
            "market_reference_dispersion",
            f"Market references diverge · {low.commodity} · {low.location}–{high.location}",
            f"Recent cached reference prices differ by {spread_pct:.1f}%: "
            f"{low.location} is INR {low_price:,.0f}/tonne and "
            f"{high.location} is INR {high_price:,.0f}/tonne. This is spatial "
            "price dispersion, not arbitrage profit; grade, market basis, "
            "observation time, and freight may differ.",
            "Match grade and market basis, confirm both prices with current sources, "
            "then check freight and executable buyer/seller terms.",
            [low, high],
            is_demo=is_demo,
        ))

    for (is_demo, _region, dates), records in weather_groups.items():
        latest_by_location: dict[str, tuple[MarketSignal, float]] = {}
        for signal, rainfall in records:
            latest_by_location.setdefault(_norm(signal.location), (signal, rainfall))
        locations = list(latest_by_location.values())
        if len(locations) < 2:
            continue
        low, high = min(locations, key=lambda row: row[1]), max(
            locations, key=lambda row: row[1],
        )
        spread_mm = high[1] - low[1]
        if spread_mm < MIN_WEATHER_SPREAD_MM:
            continue
        results.append(_gap(
            "regional_weather_divergence",
            f"Rainfall forecast diverges · {low[0].location}–{high[0].location}",
            f"For the same forecast dates ({dates[0]} to {dates[-1]}), "
            f"cumulative rainfall differs by {spread_mm:.1f} mm: "
            f"{low[0].location} {low[1]:.1f} mm vs {high[0].location} "
            f"{high[1]:.1f} mm. This is a forecast contrast, not evidence of "
            "crop damage, reduced supply, or price movement.",
            "Check the latest forecast and local field/road conditions; verify "
            "market and transport signals before changing sourcing or timing.",
            [low[0], high[0]],
            is_demo=is_demo,
        ))

    supply_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    buyer_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    for signal in current:
        commodity, location = _norm(signal.commodity), _norm(signal.location)
        if not commodity or not location:
            continue
        group_key = (signal.is_demo, commodity, location)
        if signal.signal_type in SUPPLY_TYPES:
            supply_groups.setdefault(group_key, []).append(signal)
        elif signal.signal_type in BUYER_TYPES:
            buyer_groups.setdefault(group_key, []).append(signal)

    for (is_demo, commodity, location), evidence in supply_groups.items():
        has_cross_location_buyer = any(
            key[0] == is_demo and key[1] == commodity and key[2] != location
            for key in buyer_groups
        )
        if not has_cross_location_buyer:
            latest = evidence[0]
            results.append(_gap(
                "unmatched_supply",
                f"Supply without cross-market demand · {latest.commodity} · {latest.location}",
                "No fresh buyer-demand signal for this commodity in another location appears in the current cache.",
                "Find and verify a buyer's current price, required grade, quantity, delivery point, and deadline.",
                evidence[:5],
                is_demo=is_demo,
                total_count=len(evidence),
            ))

    for (is_demo, commodity, location), evidence in buyer_groups.items():
        has_cross_location_supply = any(
            key[0] == is_demo and key[1] == commodity and key[2] != location
            for key in supply_groups
        )
        if not has_cross_location_supply:
            latest = evidence[0]
            results.append(_gap(
                "unmatched_demand",
                f"Demand without cross-market supply · {latest.commodity} · {latest.location}",
                "No fresh seller-supply signal for this commodity in another location appears in the current cache.",
                "Find and verify available stock, grade, asking price, quantity, and pickup date.",
                evidence[:5],
                is_demo=is_demo,
                total_count=len(evidence),
            ))

    quote_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    benchmark_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    for signal in current:
        key = (signal.is_demo, _norm(signal.commodity), _norm(signal.location))
        if not key[1] or not key[2] or not signal.price_inr_per_tonne:
            continue
        if signal.signal_type in QUOTE_TYPES:
            quote_groups.setdefault(key, []).append(signal)
        elif signal.signal_type == "market_price":
            benchmark_groups.setdefault(key, []).append(signal)

    for key, quotes in quote_groups.items():
        benchmarks = benchmark_groups.get(key, [])
        if not benchmarks:
            continue
        quote, benchmark = quotes[0], benchmarks[0]
        if benchmark.price_inr_per_tonne <= 0:
            continue
        difference_pct = (
            (quote.price_inr_per_tonne - benchmark.price_inr_per_tonne)
            / benchmark.price_inr_per_tonne
            * 100
        )
        if abs(difference_pct) < MIN_BENCHMARK_VARIANCE_PCT:
            continue
        direction = "above" if difference_pct > 0 else "below"
        results.append(_gap(
            "benchmark_variance",
            f"Quote differs from market reference · {quote.commodity} · {quote.location}",
            f"The latest quote is {abs(difference_pct):.1f}% {direction} the cached market-price reference. This is not a confirmed buy/sell spread; grade, date, and trade terms may differ.",
            "Check matching grade and observation date, then confirm an executable counterparty price before treating this as an opportunity.",
            [quote, benchmark],
            is_demo=key[0],
        ))

    quote_rows = [signal for signal in current if signal.signal_type in QUOTE_TYPES]
    for context in current:
        if context.signal_type not in CONTEXT_TYPES:
            continue
        related = [
            signal for signal in quote_rows
            if signal.is_demo == context.is_demo
            and (not _norm(context.commodity) or _norm(context.commodity) == _norm(signal.commodity))
            and _location_scope_matches(context, signal)
        ]
        if not related:
            continue
        related.sort(key=_observed_at, reverse=True)
        results.append(_gap(
            "context_overlap",
            f"Context overlaps with a local quote · {context.location or context.region or 'Bihar'}",
            f"A {context.signal_type.replace('_', ' ')} record and recent trade quotes share a location or region. The data does not establish a causal effect.",
            "Check the original notice or forecast and confirm whether it changes local availability, delivery timing, or cost.",
            [context, *related[:4]],
            is_demo=context.is_demo,
            total_count=len(related) + 1,
        ))

    incomplete_groups: dict[tuple[bool, str, str], list[MarketSignal]] = {}
    for signal in current:
        if signal.signal_type not in JOINABLE_TYPES:
            continue
        missing = []
        if not _norm(signal.commodity):
            missing.append("commodity")
        if not _norm(signal.location):
            missing.append("location")
        if signal.signal_type in QUOTE_TYPES and (
            signal.price_inr_per_tonne is None or signal.price_inr_per_tonne <= 0
        ):
            missing.append("price")
        if signal.signal_type in QUOTE_TYPES and (
            signal.quantity_tonnes is None or signal.quantity_tonnes <= 0
        ):
            missing.append("quantity")
        if signal.signal_type == "market_price" and (
            signal.price_inr_per_tonne is None or signal.price_inr_per_tonne <= 0
        ):
            missing.append("price")
        if missing:
            key = (signal.is_demo, signal.signal_type, ", ".join(missing))
            incomplete_groups.setdefault(key, []).append(signal)

    for (is_demo, signal_type, missing), evidence in incomplete_groups.items():
        results.append(_gap(
            "joinability_gap",
            f"Records need {missing} · {signal_type.replace('_', ' ')}",
            f"{len(evidence)} fresh record(s) cannot be reliably joined across markets because {missing} is missing.",
            "Add the missing commodity and/or district or market when confirming the source record.",
            evidence[:5],
            is_demo=is_demo,
            total_count=len(evidence),
        ))

    results.sort(key=lambda item: (item["is_demo"], -item["evidence_count"], item["title"].casefold()))
    return results[:100]
