from __future__ import annotations

import math
from functools import lru_cache

import httpx

from .. import config
from ..database import get_calibration
from ..seed import network_data


@lru_cache(maxsize=1)
def _hubs() -> dict[str, dict]:
    return {hub["name"].casefold(): hub for hub in network_data()["hubs"]}


def haversine_km(origin: str, destination: str) -> float:
    hubs = _hubs()
    a, b = hubs.get(origin.casefold()), hubs.get(destination.casefold())
    if not a or not b:
        return 0.0
    lat1, lat2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlat, dlon = lat2-lat1, math.radians(b["lon"]-a["lon"])
    hav = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371 * 2 * math.asin(math.sqrt(hav))


def road_distance_km(origin: str, destination: str) -> tuple[float, str]:
    """Use OSRM when available; fall back to 1.25x great-circle hub distance."""
    hubs = _hubs()
    a, b = hubs.get(origin.casefold()), hubs.get(destination.casefold())
    if not a or not b:
        return 0.0, "distance unavailable: no network coordinates"
    coords = f'{a["lon"]},{a["lat"]};{b["lon"]},{b["lat"]}'
    try:
        response = httpx.get(f"{config.OSRM_BASE_URL}/route/v1/driving/{coords}", params={"overview": "false"}, timeout=2.5)
        response.raise_for_status()
        routes = response.json().get("routes", [])
        if routes:
            return float(routes[0]["distance"]) / 1000, "OSRM road route"
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    return haversine_km(origin, destination) * 1.25, "approximate hub road distance"


def estimate_transport(session, origin: str, destination: str, quantity_tonnes: float, carrier_discount: float = 0.0, *, use_osrm: bool = True) -> dict:
    network = network_data()["planning_assumptions"]
    calibration = get_calibration(session)
    if use_osrm:
        distance, distance_source = road_distance_km(origin, destination)
    else:
        distance = haversine_km(origin, destination) * 1.25
        distance_source = "approximate hub road distance (cached fallback)"
    if distance <= 0:
        distance = 250.0
        distance_source = "conservative 250 km fallback; endpoints not in network"
    multiplier = float(calibration.freight_multipliers.get(f"{origin.casefold()}->{destination.casefold()}", calibration.freight_multipliers.get("default", 1.0)))
    diesel_factor = max(0.5, min(2.5, config.DIESEL_PRICE_INR / 92.0))
    discount = max(0.0, min(0.65, carrier_discount or network["backhaul_discount_fraction"]))
    road_linehaul = network["road_inr_per_tonne_km"] * distance * diesel_factor * multiplier * (1-discount)
    toll_per_tonne = network["toll_inr_per_truck_km"] * distance / network["truck_capacity_tonnes"]
    road_per_tonne = road_linehaul + toll_per_tonne
    rail_per_tonne = network["rail_inr_per_tonne_km"] * distance * multiplier if quantity_tonnes >= network["mini_rake_capacity_tonnes"] else None
    mode, chosen = ("rail_mini_rake", rail_per_tonne) if rail_per_tonne is not None and rail_per_tonne < road_per_tonne else ("road_backhaul" if discount else "road", road_per_tonne)
    return {
        "origin": origin, "destination": destination, "distance_km": round(distance, 1),
        "distance_source": distance_source, "mode": mode,
        "freight_inr_per_tonne": round(float(chosen), 2),
        "road_freight_inr_per_tonne": round(road_per_tonne, 2),
        "rail_estimate_inr_per_tonne": round(rail_per_tonne, 2) if rail_per_tonne is not None else None,
        "freight_multiplier": multiplier, "diesel_factor": round(diesel_factor, 3),
        "backhaul_discount_fraction": round(discount, 3),
        "assumptions": "Illustrative route-cost model; confirm carrier quote, current tolls, FOIS tariff, capacity and transit time.",
    }
