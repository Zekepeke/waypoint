"""Where a road trip sleeps: a stay for each stop it spends days or a night at, and one for each night on the road."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal, Optional, Sequence

from app.schemas.hotels import StayHotels
from recommendation_system.domain import LatLng
from recommendation_system.geo import haversine_km
from recommendation_system.schemas import Day, StopOut

StayKind = Literal["stop", "road"]


@dataclass(frozen=True)
class Stay:
    kind: StayKind
    name: str
    lat: Optional[float]  # None for a night on the road in a plan saved before the engine kept where its hotels are
    lng: Optional[float]
    check_in: date
    check_out: date
    stop_index: Optional[int] = None  # "stop" stays: which stop of the plan
    place_id: Optional[str] = None
    dates: tuple[date, ...] = field(default=())  # the days whose night is spent here

    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days


def _nights(check_in: date, check_out: date) -> tuple[date, ...]:
    return tuple(check_in + timedelta(days=i) for i in range((check_out - check_in).days))


def point_at_km(points: Sequence[tuple[float, float]], km: float, total_km: float) -> Optional[tuple[float, float]]:
    """(lat, lng) of the point `km` along a route whose road length is `total_km`: the polyline (a little shorter than
    the road) is scaled to it. None without a route to measure."""
    if len(points) < 2 or total_km <= 0:
        return None
    cum = [0.0]
    for (la, lo), (lb, ob) in zip(points, points[1:]):
        cum.append(cum[-1] + haversine_km(LatLng(la, lo), LatLng(lb, ob)))
    if cum[-1] <= 0:
        return None
    target = min(max(km / total_km, 0.0), 1.0) * cum[-1]
    hi = next((i for i, c in enumerate(cum) if c >= target), len(cum) - 1)
    hi = max(hi, 1)
    span = cum[hi] - cum[hi - 1]
    f = (target - cum[hi - 1]) / span if span > 0 else 0.0
    (la, lo), (lb, ob) = points[hi - 1], points[hi]
    return la + (lb - la) * f, lo + (ob - lo) * f


def destination_stays(days: Sequence[Day], stops: Sequence[StopOut]) -> list[Stay]:
    """A destination trip sleeps at each place it spends days: one stay for each unbroken run of days at a place (the
    main destination, visited at the start and again on the way home, is two). A run's nights are the days in it,
    except that the last night of the trip isn't slept: the flight home leaves that day."""
    ordered = sorted(days, key=lambda d: d.date)
    by_index = {s.index: s for s in stops}
    last_day = ordered[-1].date if ordered else None
    runs: list[list[Day]] = []
    for day in ordered:
        if day.kind != "explore" or day.stop_index is None:
            continue
        if runs and runs[-1][-1].stop_index == day.stop_index and day.date - runs[-1][-1].date == timedelta(days=1):
            runs[-1].append(day)
        else:
            runs.append([day])
    stays: list[Stay] = []
    for run in runs:
        check_in = run[0].date
        check_out = run[-1].date + timedelta(days=1)
        if run[-1].date == last_day:
            check_out = last_day  # the night after the last day isn't slept
        if check_out <= check_in:
            continue  # a single last day: nothing to book
        s = by_index[run[0].stop_index]
        stays.append(Stay("stop", s.name, s.location.lat, s.location.lng, check_in, check_out,
                          stop_index=s.index, place_id=s.place_id, dates=_nights(check_in, check_out)))
    return stays


def stays_from_plan(
    days: Sequence[Day], stops: Sequence[StopOut], route_points: Optional[Sequence[tuple[float, float]]] = None,
    trip_type: str = "road_trip",
) -> list[Stay]:
    """Every place the plan sleeps, in trip order:
    - a stop with days of its own (explore days): checking in the evening the drive arrives and out the morning
      after the last day;
    - a stop with no days (a same-day visit): the night after the drive that ends there;
    - a night on the road: any driving day that doesn't arrive at a stop. Where it is comes from the plan (the town
      whose hotels the planner found), else from the route itself: the point where that day's drive ends, so every
      night has a place to look for a hotel in, whether or not the planner knew of a town there.
    The start city isn't one (the traveler is home), nor is the last night of the trip's end."""
    if trip_type == "destination":
        return destination_stays(days, stops)
    ordered = sorted(days, key=lambda d: d.date)
    by_index = {s.index: s for s in stops}
    stays: list[Stay] = []
    total_km = max((d.route_to_km or 0.0 for d in ordered), default=0.0)

    for day in ordered:
        if day.kind == "transit" and day.stop_index is None and day is not ordered[-1]:
            when = day.date
            where = day.overnight_location
            lat, lng = (where.lat, where.lng) if where else (None, None)
            if lat is None and route_points and day.route_to_km is not None:
                found = point_at_km(route_points, day.route_to_km, total_km)
                if found is not None:
                    lat, lng = found
            if lat is None and not day.overnight:
                continue  # nowhere known to look for a hotel
            stays.append(Stay("road", day.overnight or "En route", lat, lng, when, when + timedelta(days=1),
                              dates=(when,)))

    for stop in stops:
        if stop.index == 0:
            continue
        explore = [d for d in ordered if d.kind == "explore" and d.stop_index == stop.index]
        arrival = next((d for d in ordered if d.kind == "transit" and d.stop_index == stop.index), None)
        if explore:
            first, last = explore[0].date, explore[-1].date
            arrives = arrival.date if arrival is not None and arrival.date == first - timedelta(days=1) else first
            check_in, check_out = arrives, last + timedelta(days=1)
        elif arrival is not None and arrival is not ordered[-1]:
            check_in, check_out = arrival.date, arrival.date + timedelta(days=1)
        else:
            continue
        s = by_index[stop.index]
        stays.append(Stay("stop", s.name, s.location.lat, s.location.lng, check_in, check_out,
                          stop_index=s.index, place_id=s.place_id, dates=_nights(check_in, check_out)))
    return sorted(stays, key=lambda st: (st.check_in, st.kind))


StayKey = tuple[str, str, str, str]


def stay_key(kind: str, check_in: str, check_out: str, name: str) -> StayKey:
    """What makes two stays the same place and nights: a regenerated plan that sleeps in the same town on the same
    dates keeps the hotels already found (and picked) for it."""
    return (kind, check_in, check_out, name.strip().lower())


def key_of_stay(stay: Stay) -> StayKey:
    return stay_key(stay.kind, stay.check_in.isoformat(), stay.check_out.isoformat(), stay.name)


def key_of_saved(saved: StayHotels) -> StayKey:
    return stay_key(saved.kind, saved.check_in_date, saved.check_out_date, saved.name)


def pick_hotel(saved: Sequence[StayHotels], check_in_date: str, kind: str, hotel_id: str) -> Optional[list[StayHotels]]:
    """The saved stays with the hotel `hotel_id` picked for the stay that starts on check_in_date, or None when
    there is no such stay or hotel."""
    out = [s.model_copy(deep=True) for s in saved]
    stay = next((s for s in out if s.check_in_date == check_in_date and s.kind == kind), None)
    option = next((o for o in stay.hotels.options if o.id == hotel_id), None) if stay else None
    if stay is None or option is None:
        return None
    stay.hotels.hotel = option
    return out
