"""Firestore documents for the premade trips, built from data.py. Pure: nothing here touches the database."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from app.premade.constants import SYSTEM_OWNER_EMAIL, SYSTEM_OWNER_UID, SYSTEM_OWNER_USERNAME
from app.premade.data import DayPlan, PremadeTrip, Visit
from recommendation_system.config import get_recommender_config

FIRST_VISIT_AT = 9 * 60 + 30  # 09:30
GAP_MIN = 30
MAX_ROUTE_POINTS = 16


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def day_dates(trip: PremadeTrip) -> list[date]:
    return [trip.start + timedelta(days=i) for i in range(len(trip.days))]


def trip_end(trip: PremadeTrip) -> date:
    return trip.start + timedelta(days=len(trip.days) - 1)


def activity_docs(plan: DayPlan) -> list[dict[str, Any]]:
    """The day's visits one after another from 09:30, each as long as its category usually takes, with a gap
    between them. Only what data.py knows is stored: no hours, prices, ratings or addresses."""
    config = get_recommender_config()
    clock = FIRST_VISIT_AT
    docs: list[dict[str, Any]] = []
    for visit in plan.visits:
        length = visit.minutes if visit.minutes is not None else config.duration_of(visit.category)
        docs.append({
            "name": visit.name,
            "category": visit.category,
            "startTime": _clock(clock),
            "endTime": _clock(clock + length),
            "isMeal": False,
            "travelMinutesFromPrevious": 0,
            "location": {"lat": visit.lat, "lng": visit.lng},
            "reasons": [],
            "mustVisit": False,
            "userRatingCount": 0,
            "photoChecked": False,
            "types": [],
        })
        clock += length + GAP_MIN
    return docs


def day_docs(trip: PremadeTrip) -> dict[str, dict[str, Any]]:
    """Day documents by their id (the date), as recommendation_system/storage/repository.py keeps them."""
    docs: dict[str, dict[str, Any]] = {}
    for index, (when, plan) in enumerate(zip(day_dates(trip), trip.days)):
        docs[when.isoformat()] = {
            "date": when.isoformat(),
            "dayIndex": index,
            "kind": "explore",
            "stopIndex": plan.stop,
            "stopName": plan.title,
            "driveMinutes": 0,
            "activities": activity_docs(plan),
        }
    return docs


def stop_docs(trip: PremadeTrip) -> list[dict[str, Any]]:
    days_at = [sum(1 for d in trip.days if d.stop == i) for i in range(len(trip.stops))]
    return [
        {
            "index": i,
            "query": stop.name,
            "name": stop.name,
            "location": {"lat": stop.lat, "lng": stop.lng},
            "radiusKm": 0.0,  # not a search area: nothing was searched
            "bubbles": 0,
            "days": days_at[i],
            "attractiveness": 0.0,
        }
        for i, stop in enumerate(trip.stops)
    ]


def generation_doc(trip: PremadeTrip, now: datetime) -> dict[str, Any]:
    """generation/latest: marks the plan complete, so the trip page shows it instead of generating one."""
    return {
        "status": "complete",
        "generatedAt": now,
        "updatedAt": now,
        "stops": stop_docs(trip),
        "legs": [],
        "warnings": [],
    }


def trip_doc(trip: PremadeTrip, now: datetime) -> dict[str, Any]:
    """The trip: public (anyone with the link can view it), not listed in Browse Trips, owned by the system account."""
    road = trip.trip_type == "road_trip"
    first, last = trip.stops[0], trip.stops[-1]
    member = {
        "userId": SYSTEM_OWNER_UID,
        "username": SYSTEM_OWNER_USERNAME,
        "email": SYSTEM_OWNER_EMAIL,
        "photoUrl": None,
        "role": "owner",
        "joinedAt": now,
        "sharingLocation": False,
        "lastLatitude": None,
        "lastLongitude": None,
    }
    doc: dict[str, Any] = {
        "id": trip.trip_id,
        "name": trip.name,
        "tripType": trip.trip_type,
        "startDate": trip.start.isoformat(),
        "endDate": trip_end(trip).isoformat(),
        "isRoundTrip": False,
        "roundTrip": False,
        "visibility": "public",
        "isPublic": True,
        "isSharedOnHomepage": False,  # not in Browse Trips or the shelf's community cards
        "sharedUserIds": [],
        "memberIds": [SYSTEM_OWNER_UID],
        "tripMembers": {SYSTEM_OWNER_UID: member},
        "destinationSummary": trip.summary,
        "stops": [{"placeId": f"seed_{trip.slug}_{i}", "name": s.name, "types": []} for i, s in enumerate(trip.stops)],
        "primaryDestination": None if road else first.name,
        "additionalStops": [],
        "additionalStopPlaceIds": [],
        "startingCity": first.name if road else None,
        "endingCity": last.name if road else None,
        "stopsAlongWay": [s.name for s in trip.stops[1:-1]] if road else [],
        "stopsAlongWayPlaceIds": [f"seed_{trip.slug}_{i}" for i in range(1, len(trip.stops) - 1)] if road else [],
        "verifiedStops": [],
        "mustVisit": [],
        "excludedLocations": [],
        "excludedStyles": [],
        "excludedAccommodations": [],
        "preferences": {
            "pace": trip.pace,
            "styles": list(trip.styles),
            "tripStyles": list(trip.styles),
            # A public trip is read through the API by strangers: nothing on it may start a hotel or flight search.
            "suggestHotels": False,
            "suggestTransport": False,
        },
        "imageUrl": trip.image_url,
        "imageCredit": trip.image_credit,
        "imageCreditUrl": trip.image_credit_url,
        "createdAt": now,
        "updatedAt": now,
        "version": 0,
        "updatedBy": SYSTEM_OWNER_UID,
        "shareLink": None,
        "packingList": [],
    }
    if road:
        doc["primaryDestinationPlaceId"] = None
        doc["startingCityPlaceId"] = "seed_%s_0" % trip.slug
        doc["endingCityPlaceId"] = "seed_%s_%d" % (trip.slug, len(trip.stops) - 1)
    return doc


def member_doc(now: datetime) -> dict[str, Any]:
    return {
        "userId": SYSTEM_OWNER_UID,
        "username": SYSTEM_OWNER_USERNAME,
        "role": "owner",
        "joinedAt": now,
        "sharingLocation": False,
        "lastLatitude": None,
        "lastLongitude": None,
    }


def visit_count(trip: PremadeTrip) -> int:
    return sum(len(d.visits) for d in trip.days)


def route_points(trip: PremadeTrip) -> list[dict[str, float]]:
    """The trip's path for its card: the visits in order, thinned to at most MAX_ROUTE_POINTS (first and last kept)."""
    visits: list[Visit] = [v for d in trip.days for v in d.visits]
    if len(visits) > MAX_ROUTE_POINTS:
        step = (len(visits) - 1) / (MAX_ROUTE_POINTS - 1)
        visits = [visits[round(i * step)] for i in range(MAX_ROUTE_POINTS)]
    return [{"lat": v.lat, "lng": v.lng} for v in visits]


def summary_entry(trip: PremadeTrip) -> dict[str, Any]:
    """What the landing page's card shows of a trip, worked out from the same data the trip's documents come from."""
    return {
        "id": trip.trip_id,
        "name": trip.name,
        "tripType": trip.trip_type,
        "destinationSummary": trip.summary,
        "days": len(trip.days),
        "stops": visit_count(trip),
        "route": route_points(trip),
    }


def featured_doc(trips: tuple[PremadeTrip, ...], now: datetime) -> dict[str, Any]:
    return {"trips": [summary_entry(t) for t in trips], "updatedAt": now}


def user_doc(now: datetime) -> dict[str, Any]:
    return {
        "username": SYSTEM_OWNER_USERNAME,
        "email": SYSTEM_OWNER_EMAIL,
        "authProvider": "password",
        "photoUrl": None,
        "createdAt": now,
        "system": True,
    }
