"""What a trip costs, the one way every page counts it (Story S3-6).

The plan's estimate (recommendation_system/budget) is per traveler. Here it's priced with what the trip has picked
since it was planned: its flight's real fare, its side trips' fares, its hotels, and who's going and how they share
rooms (`live_costs`). Then it's added up for the group, with each room's price split among the people in it
(`estimate`), for the Budget page; and the per-traveler total is kept on the trip (costUsd) whenever a flight, hotel
or the rooms change (`refresh_cost_usd`), so trip cards don't drift from the trip page.

Hotel prices are for one room for the stay (services/hotels search a room for its guests), fares per traveler.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import logging
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories.trips import TRIPS
from app.schemas.budget import CostLine, MemberShare, RoomCost, TripCostEstimate
from app.schemas.flights import FlightRouteResponse, FlightRouteResult, SideTripFlights
from app.schemas.trips import Room, TripOut
from app.services.rooms import member_order, rooms_for_trip
from recommendation_system.budget.lodging import LiveCosts
from recommendation_system.schemas import BudgetSummary

logger = logging.getLogger(__name__)

FARE_PROVIDERS = ("ignav", "duffel")  # live fares; imported bookings ("booking") carry no price


def fare_of(flight: Optional[FlightRouteResult]) -> Optional[float]:
    """A flight's real fare per traveler, or None (an estimate, a booking without a price). lib/tripCosts.ts fareOf."""
    if flight is None or not flight.is_live or flight.provider not in FARE_PROVIDERS:
        return None
    return float(flight.price_usd) if flight.price_usd is not None and flight.price_usd > 0 else None


def _hotel_price(response: Any) -> Optional[float]:
    hotel = getattr(response, "hotel", None) if response is not None else None
    price = getattr(hotel, "total_price_usd", None) if hotel is not None else None
    return float(price) if price is not None and price > 0 else None


def live_costs(
    trip: TripOut, *, rooms: Optional[list[Room]] = None, flight_route: Optional[FlightRouteResponse] = None,
    side_flights: Optional[SideTripFlights] = None,
) -> LiveCosts:
    """What the trip has in place now, for pricing its plan. `rooms`, `flight_route` and `side_flights` stand in
    for the trip's own (rooms being saved; flights just searched before planning)."""
    arranged = rooms if rooms is not None else rooms_for_trip(trip)
    travelers = max(1, len(trip.trip_members))
    prefs = trip.preferences
    home: Optional[float] = None
    side: list[Optional[float]] = []
    if getattr(prefs, "suggest_transport", True):
        route = flight_route or trip.flight_route
        home = fare_of(route.flight) if route is not None else None
        legs = side_flights or trip.side_trip_flights
        if legs is not None and legs.mode == "flight" and legs.legs:
            side = [fare_of(leg.flight) for leg in legs.legs]
    room_stay: Optional[float] = None
    unpriced = 0
    if getattr(prefs, "suggest_hotels", True):
        if trip.stay_hotels:
            priced = 0.0
            for stay in trip.stay_hotels:
                price = _hotel_price(stay.hotels)
                if price is None:
                    unpriced += stay.nights
                else:
                    priced += price
            room_stay = priced if priced > 0 else None
        else:
            room_stay = _hotel_price(trip.hotel_options)
    return LiveCosts(travelers=travelers, rooms=max(1, len(arranged)), home_fare_usd=home, side_fares_usd=side,
                     room_stay_usd=room_stay, unpriced_nights=unpriced if room_stay is not None else 0)


def request_fields(trip: TripOut, flight_route: Optional[FlightRouteResponse] = None,
                   side_flights: Optional[SideTripFlights] = None) -> dict[str, Any]:
    """The plan request's view of who's going and what's priced (GenerateRequest's travelers, rooms and real
    prices), so the plan is fitted to each traveler's real share."""
    live = live_costs(trip, flight_route=flight_route, side_flights=side_flights)
    return {
        "travelers": live.travelers,
        "rooms": live.rooms,
        "real_side_trip_fares_usd": live.side_fares_usd,
        "real_room_stay_usd": live.room_stay_usd,
        "unpriced_nights": live.unpriced_nights,
    }


def _line(key: str, label: str, per_person: float, travelers: int, estimated: bool, note: str = "") -> CostLine:
    return CostLine(key=key, label=label, per_person_usd=round(per_person, 2),  # type: ignore[arg-type]
                    group_usd=round(per_person * travelers, 2), estimated=estimated, note=note)


def estimate(trip: TripOut, summary: Optional[BudgetSummary], rooms: Optional[list[Room]] = None) -> TripCostEstimate:
    """The trip's cost for its group and for each member: everything per traveler (fares, food, tickets, getting
    around) times the travelers, plus every room for the stay, each room's price split among the people in it.
    `summary`: the plan's current budget priced with live_costs (None: no plan with costs yet)."""
    arranged = rooms if rooms is not None else rooms_for_trip(trip)
    order = member_order(trip.trip_members)
    travelers = max(1, len(order))
    budget_pp = trip.preferences.budget
    group_budget = round(budget_pp * travelers, 2) if budget_pp else None
    if summary is None:
        return TripCostEstimate(
            travelers=travelers, budget_per_person_usd=budget_pp, group_budget_usd=group_budget, status="no_plan",
            rooms=[RoomCost(id=r.id, name=r.name, member_ids=r.member_ids) for r in arranged],
            members=[MemberShare(user_id=uid, username=trip.trip_members[uid].username, share_usd=0.0,
                                 room_id=next((r.id for r in arranged if uid in r.member_ids), None)) for uid in order],
            message="Costs show once the trip has a plan.")

    side = summary.transport.side_trips_usd
    home = summary.transport.usd - side
    if summary.transport.kind == "none" and summary.transport_estimate is not None:
        home, side = summary.transport_estimate.usd - summary.transport_estimate.side_trips_usd, \
            summary.transport_estimate.side_trips_usd
    live = live_costs(trip, rooms=arranged)
    lines: list[CostLine] = []
    if home > 0:
        lines.append(_line("flights", "Getting there and back", home, travelers, live.home_fare_usd is None,
                           summary.transport.note))
    if side > 0:
        has_fares = any(f is not None for f in live.side_fares_usd)
        lines.append(_line("side_trips", "Getting to the extra destinations", side, travelers, not has_fares))
    room_stay = summary.lodging_room_usd
    lodging_group = (summary.lodging_group_usd if summary.lodging_group_usd is not None
                     else (summary.lodging_usd or 0.0) * travelers)
    lines.append(CostLine(key="lodging", label="Places to stay", per_person_usd=round(lodging_group / travelers, 2),
                          group_usd=round(lodging_group, 2), estimated=not summary.lodging_included,
                          note=(f"{len(arranged)} room{'s' if len(arranged) != 1 else ''}, each split among the "
                                "people in it")))
    lines.append(_line("food", "Food", summary.meals_usd, travelers, True))
    lines.append(_line("activities", "Tickets and activities", summary.activities_usd, travelers, True))
    if summary.local_transit_usd > 0:
        lines.append(_line("transit", "Getting around", summary.local_transit_usd, travelers, True))

    everything_else = sum(l.per_person_usd for l in lines if l.key != "lodging")
    room_costs: list[RoomCost] = []
    shares: dict[str, tuple[Optional[str], float]] = {}
    for room in arranged:
        each = round(room_stay / len(room.member_ids), 2) if room_stay is not None else None
        room_costs.append(RoomCost(id=room.id, name=room.name, member_ids=room.member_ids,
                                   stay_usd=round(room_stay, 2) if room_stay is not None else None,
                                   per_member_usd=each))
        for uid in room.member_ids:
            shares[uid] = (room.id, each or 0.0)
    members = [MemberShare(user_id=uid, username=trip.trip_members[uid].username, room_id=shares.get(uid, (None, 0))[0],
                           lodging_usd=shares.get(uid, (None, 0.0))[1],
                           share_usd=round(everything_else + shares.get(uid, (None, 0.0))[1], 2))
               for uid in order]
    group_total = round(sum(l.group_usd for l in lines), 2)
    per_person = round(group_total / travelers, 2)
    status = "no_budget" if group_budget is None else ("within" if group_total <= group_budget + 0.5 else "over")
    if group_budget is None:
        message = f"About ${group_total:,.0f} for the group, ${per_person:,.0f} each on average."
    elif status == "within":
        message = (f"About ${group_total:,.0f} of the group's ${group_budget:,.0f} "
                   f"(${budget_pp:,.0f} each), ${group_budget - group_total:,.0f} to spare.")
    else:
        message = (f"About ${group_total:,.0f}, ${group_total - group_budget:,.0f} over the group's "
                   f"${group_budget:,.0f} (${budget_pp:,.0f} each).")
    return TripCostEstimate(
        travelers=travelers, budget_per_person_usd=budget_pp, group_budget_usd=group_budget, status=status,
        per_person_usd=per_person, group_usd=group_total, lines=lines, rooms=room_costs, members=members,
        lodging_included=summary.lodging_included, message=message)


def current_summary(db: FirestoreClient, trip: TripOut, rooms: Optional[list[Room]] = None) -> Optional[BudgetSummary]:
    """The trip's plan priced as it stands, with its picks (None: no plan with costs)."""
    from recommendation_system.api.service import current_budget
    from recommendation_system.storage import repository as plan_repo

    # The plan's summary and its days are read together (two round trips at once instead of one after the other).
    with ThreadPoolExecutor(max_workers=2) as pool:
        days_job = pool.submit(plan_repo.load_days, db, trip.id)
        latest = plan_repo.load_latest(db, trip.id)
        if not latest:
            days_job.cancel()
            return None
        days = days_job.result()
    return current_budget(latest, days, live_costs(trip, rooms=rooms))


def refresh_cost_usd(db: FirestoreClient, trip_id: str) -> None:
    """Store the trip's per-traveler total (costUsd) as it stands after a flight, hotel or the rooms changed.
    Derived data, not an edit: no version bump. Best effort (run in the background, services/background.py)."""
    from app.repositories.trips import get_trip
    from recommendation_system.budget.summary import total_cost_usd

    trip = get_trip(db, trip_id)
    if trip is None:
        return
    total = total_cost_usd(current_summary(db, trip))
    if total is not None and total != trip.cost_usd:
        db.collection(TRIPS).document(trip_id).set({"costUsd": total}, merge=True)
        from app.services import browse_index

        browse_index.trip_changed(db, trip_id)  # its card shows it


def cost_changed(db: FirestoreClient, trip_id: str) -> None:
    """A flight, hotel or the rooms changed: store the trip's total again after the response (one job for changes
    made together)."""
    from app.services import background

    background.submit(refresh_cost_usd, db, trip_id, key=f"trip-cost:{trip_id}", delay=2.0)
