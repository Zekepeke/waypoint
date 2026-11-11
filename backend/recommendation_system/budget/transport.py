"""Getting to the trip and back, estimated from distance (no fares: Duffel isn't integrated yet).

Destination trips fly from the departure city: a round-trip economy fare of budget.flight_base_usd plus
budget.flight_usd_per_km per great-circle km one way (about $330 for 1,500 km, $1,000 for 7,000 km). A departure
closer than budget.flight_min_km is a train, bus or car ride instead. Road trips pay fuel for every km driven.
"""

from __future__ import annotations

import logging
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import ResolvedStop, SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest, TransportCost

logger = logging.getLogger(__name__)


async def resolve_departure(
    request: GenerateRequest, client: PlacesClient, config: RecommenderConfig,
) -> Optional[ResolvedStop]:
    """Where a destination trip flies from (one cached place lookup), or None: road trips start at their first
    stop, and a departure that can't be loaded only leaves the flight out of the estimate."""
    if request.trip_type != "destination" or request.departure is None:
        return None
    try:
        return await client.place_area(request.departure.place_id, -1, request.departure.name)
    except Exception as exc:  # the trip plans fine without it; only the flight estimate is lost
        logger.warning("Couldn't load departure city %s: %r", request.departure.place_id, exc)
        return None


def _nearest_ten(usd: float) -> float:
    return float(round(usd / 10) * 10)


def side_trip_cost(request: GenerateRequest, pool: SearchPool, config: RecommenderConfig) -> tuple[float, str]:
    """(USD, what it covers) for a destination trip's extra destinations, from the legs of hub -> extras -> hub:
    one extra is a round-trip flight; several are one-way flights (about 55% of a round trip's fare each); and
    driven side trips are fuel. Estimates from distance, not fares."""
    if request.trip_type == "road_trip" or len(pool.stops) < 2 or not pool.legs:
        return 0.0, ""
    b = config.budget
    if request.additional_mode == "road":
        km = sum(leg.distance_km for leg in pool.legs)
        return _nearest_ten(km * b.fuel_usd_per_km), f"fuel for about {km:,.0f} km of driving to the extra destinations"
    fare = lambda km: b.flight_base_usd + b.flight_usd_per_km * km
    if len(pool.stops) == 2:  # one extra: a single round-trip fare, hub <-> extra
        return _nearest_ten(fare(pool.legs[0].distance_km)), "a round-trip flight to the extra destination"
    return (_nearest_ten(sum(0.55 * fare(leg.distance_km) for leg in pool.legs)),
            "one-way flights between the extra destinations and back")


def transport_cost(
    request: GenerateRequest, pool: SearchPool, departure: Optional[ResolvedStop], config: RecommenderConfig,
) -> TransportCost:
    """Getting there and back, plus any side trips to a destination trip's extra destinations."""
    main = _main_transport_cost(request, pool, departure, config)
    if not _suggests_transport(request):
        return main  # no flights suggested or priced, the side trips' included
    extra, what = side_trip_cost(request, pool, config)
    if extra <= 0:
        return main
    if main.kind == "none":  # no flight home to price, but the side trips still cost
        return main.model_copy(update={"usd": extra, "side_trips_usd": extra,
                                       "note": f"{main.note} Side trips: {what}.".strip()})
    return main.model_copy(update={"usd": main.usd + extra, "side_trips_usd": extra,
                                   "note": f"{main.note}; plus {what}"})


def transport_estimate(
    request: GenerateRequest, pool: SearchPool, departure: Optional[ResolvedStop], config: RecommenderConfig,
) -> Optional[TransportCost]:
    """Getting there priced as if the trip suggested travel, for a trip that doesn't, so its cost still counts it
    (None when it does: then transport_cost has it). From distance, like the rest."""
    if _suggests_transport(request):
        return None
    on = request.model_copy(update={
        "suggest_transport": True,
        "real_flight_cost_usd": None,
        "preferences": request.preferences.model_copy(update={"suggest_transport": True}),
    })
    estimate = transport_cost(on, pool, departure, config)
    return estimate if estimate.kind != "none" else None


def lodging_per_night(pool: SearchPool, config: RecommenderConfig) -> float:
    """A night's mid-range lodging for one where the trip goes (its first stop's price level), to the nearest $5."""
    index = config.budget.index_of(pool.stops[0].country_code if pool.stops else None)
    return float(round(config.budget.lodging_per_night_usd * index / 5) * 5)


def _suggests_transport(request: GenerateRequest) -> bool:
    return bool(getattr(request.preferences, "suggest_transport", True) and getattr(request, "suggest_transport", True))


def _main_transport_cost(
    request: GenerateRequest, pool: SearchPool, departure: Optional[ResolvedStop], config: RecommenderConfig,
) -> TransportCost:
    if not _suggests_transport(request):
        return TransportCost(kind="none", note="Travel suggestions disabled for this trip.")
    b = config.budget
    if request.trip_type == "road_trip":
        km = sum(leg.distance_km for leg in pool.legs)
        return TransportCost(kind="fuel", usd=_nearest_ten(km * b.fuel_usd_per_km), distance_km=round(km),
                             origin=pool.stops[0].name if pool.stops else None,
                             destination=pool.stops[-1].name if pool.stops else None,
                             note=f"Fuel for about {km:,.0f} km of driving")
    destination = pool.stops[0] if pool.stops else None
    if destination is None:
        return TransportCost(kind="none", note="No destination to travel to.")
    if departure is None:
        note = ("Couldn't locate your departure city, so getting there isn't included."
                if request.departure is not None else "Add a departure city to include your flight.")
        return TransportCost(kind="none", destination=destination.name, note=note)
    km = geo.haversine_km(departure.location, destination.location)
    if request.real_flight_cost_usd is not None and request.real_flight_cost_usd > 0:
        return TransportCost(
            kind="flight",
            usd=float(request.real_flight_cost_usd),
            distance_km=round(km),
            origin=departure.name if departure else None,
            destination=destination.name,
            note=f"Real flight price, about {km:,.0f} km each way",
        )
    if km < b.flight_min_km:
        return TransportCost(kind="ground", usd=_nearest_ten(2 * km * b.ground_usd_per_km), distance_km=round(km),
                             origin=departure.name, destination=destination.name,
                             note=f"Round trip by train, bus or car, about {km:,.0f} km each way")
    return TransportCost(kind="flight", usd=_nearest_ten(b.flight_base_usd + b.flight_usd_per_km * km),
                         distance_km=round(km), origin=departure.name, destination=destination.name,
                         note=f"Round-trip economy flight, about {km:,.0f} km each way")


def local_transit_per_day(request: GenerateRequest, pool: SearchPool, config: RecommenderConfig) -> float:
    """Getting around a destination each day (transit, the odd taxi). Road trips drive: that's the fuel."""
    if request.trip_type == "road_trip" or not pool.stops:
        return 0.0
    return float(round(config.budget.local_transit_per_day * config.budget.index_of(pool.stops[0].country_code)))
