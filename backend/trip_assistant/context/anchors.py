"""Where to search around for "near ..." questions: a place on the itinerary, where the traveler is on a day at a
given time, or the trip's hotel (context/hotel.py)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from recommendation_system.domain.place import LatLng
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.context.hotel import hotel_point, trip_hotel
from trip_assistant.context.hours import minutes
from trip_assistant.context.snapshot import TripSnapshot


@dataclass(frozen=True)
class Anchor:
    label: str  # how to describe it in the answer: "Louvre Museum (day 2, 09:00)", "Paris (day 2)"
    location: LatLng
    day: Optional[int] = None
    place_id: Optional[str] = None


class AnchorNotFound(Exception):
    """Why no anchor could be found, worded for the model to pass on."""


def _loc(activity: Activity) -> Optional[LatLng]:
    return LatLng(activity.location.lat, activity.location.lng) if activity.location else None


def day_center(snapshot: TripSnapshot, day: Day) -> Optional[LatLng]:
    """The stop the day is spent at, else the middle of its located activities."""
    stop = snapshot.stop_for(day)
    if stop is not None and day.kind == "explore":
        return LatLng(stop.location.lat, stop.location.lng)
    points = [p for p in (_loc(a) for a in day.activities) if p is not None]
    if points:
        return LatLng(sum(p.lat for p in points) / len(points), sum(p.lng for p in points) / len(points))
    if stop is not None:
        return LatLng(stop.location.lat, stop.location.lng)
    return None


def _at_time(day: Day, time: str) -> Optional[Activity]:
    """The visit underway at `time`, else the last one started before it, else the day's first."""
    at = minutes(time)
    located = [a for a in day.activities if a.location]
    if not located:
        return None
    for activity in located:
        if minutes(activity.start_time) <= at < minutes(activity.end_time):
            return activity
    started = [a for a in located if minutes(a.start_time) <= at]
    return started[-1] if started else located[0]


def hotel_anchor(snapshot: TripSnapshot, day: Optional[int] = None) -> Anchor:
    hotel = trip_hotel(snapshot.trip)
    if hotel is None:
        raise AnchorNotFound("No hotel is saved on this trip. Offer to search near one of that day's planned stops.")
    point = hotel_point(hotel)
    if point is None:
        raise AnchorNotFound(f"{hotel.name} has no location saved, so nothing can be searched near it.")
    if day is not None and snapshot.day(day) is None:
        raise AnchorNotFound(f"This trip has no day {day}; it has days {snapshot.day_numbers}.")
    return Anchor(f"{hotel.name} (your hotel)", point, day)


def resolve_anchor(
    snapshot: TripSnapshot,
    places: Sequence[Recommendation] = (),
    *,
    place_id: Optional[str] = None,
    day: Optional[int] = None,
    time: Optional[str] = None,
) -> Anchor:
    if place_id:
        for d in snapshot.days:
            if day is not None and d.day_index + 1 != day:
                continue
            for activity in d.activities:
                if activity.place_id == place_id and (point := _loc(activity)):
                    number = d.day_index + 1
                    return Anchor(f"{activity.name} (day {number}, {activity.start_time})", point, number, place_id)
        for place in places:
            if place.place_id == place_id:
                return Anchor(place.name, LatLng(place.location.lat, place.location.lng), day, place_id)
        raise AnchorNotFound(f"No place with id {place_id} is on this trip.")
    if day is None:
        raise AnchorNotFound("Say which day, or which place on the itinerary, to search near.")
    plan_day = snapshot.day(day)
    if plan_day is None:
        raise AnchorNotFound(f"This trip has no day {day}; it has days {snapshot.day_numbers}.")
    if time is not None and (current := _at_time(plan_day, time)) and (point := _loc(current)):
        return Anchor(f"{current.name} (day {day}, {current.start_time})", point, day, current.place_id)
    center = day_center(snapshot, plan_day)
    if center is None:
        raise AnchorNotFound(f"Day {day} has no located places to search near.")
    return Anchor(f"{plan_day.stop_name} (day {day})", center, day)
