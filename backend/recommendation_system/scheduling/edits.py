"""The traveler's own edits to a generated plan (PUT /trips/{tripId}/plan/days).

The client sends every day's visits in their new order with their times: places moved, added (from the trip's
own scored places, e.g. a suggested swap), removed or retimed. Only that comes from the client. What's shown
about each place is rebuilt here, from the visit already in the plan or else from its stored recommendation,
so an edit can't put a made-up place or description into a shared trip. Travel times are worked out again
from the new order, and each place's status follows the plan: added places become "scheduled", removed ones
go back to "suggested" so they're offered again.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from app.errors import PlanEditInvalid
from recommendation_system.budget import meal_cost, meal_kind_at
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.scheduling.timing import sunday_weekday, travel_minutes
from recommendation_system.schemas import Activity, Day, LatLngOut, Recommendation
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.schemas.plan_edit import PlanEditRequest, PlannedVisitIn


def _clock_minutes(time_str: str) -> int:
    hours, minutes = time_str.split(":")
    return int(hours) * 60 + int(minutes)


def _is_open_on_weekday(periods: list[dict], weekday: int, start_min: int, end_min: int) -> bool:
    for period in periods:
        opened = period.get("open")
        if not opened:
            continue
        closed = period.get("close")
        if closed is None:
            return True
        if opened.get("day") != weekday:
            continue
        o = opened.get("hour", 0) * 60 + opened.get("minute", 0)
        c = closed.get("hour", 0) * 60 + closed.get("minute", 0)
        if closed.get("day") != weekday or c <= o:
            c += 24 * 60
        if o <= start_min and end_min <= c:
            return True
    return False


def closed_reason(base: Activity, day_date: date, start_time: str, end_time: str) -> Optional[str]:
    """Why `base` isn't open on `day_date` throughout `[start_time, end_time]`, or None when it is (or its hours
    aren't known)."""
    if not base.opening_hours:
        return None

    periods = parse_opening_hours(base.opening_hours)
    if periods is None:
        return None

    weekday = sunday_weekday(day_date)
    weekday_name = day_date.strftime("%A")
    start_min = _clock_minutes(start_time)
    end_min = _clock_minutes(end_time)

    if len(periods) == 0:
        return f"{base.name} is permanently closed ({base.opening_hours})."

    if not _is_open_on_weekday(periods, weekday, start_min, end_min):
        open_on_day = any(
            p.get("open", {}).get("day") == weekday or p.get("close") is None
            for p in periods
        )
        if not open_on_day:
            return f"{base.name} is closed on {weekday_name}s (Hours: {base.opening_hours})."
        return f"{base.name} is not open from {start_time} to {end_time} on {weekday_name} (Hours: {base.opening_hours})."
    return None


def activity_from_recommendation(rec: Recommendation, config: RecommenderConfig) -> Activity:
    """A scored place as a visit a traveler added to the plan (times are set by the caller). Every caller is one of the
    traveler's own adds (an edit, a swap, a personal plan, the assistant), so the visit's source is "user"; the planner
    makes its visits in timing.py."""
    return Activity(
        source="user",
        place_id=rec.place_id,
        name=rec.name,
        category=rec.category,
        start_time="00:00",
        end_time="00:00",
        is_meal=rec.category in set(config.meals.categories),
        score=rec.score,
        reasons=rec.reasons,
        location=rec.location,
        rating=rec.rating,
        user_rating_count=rec.user_rating_count,
        image_url=rec.image_url,
        image_credit=rec.image_credit,
        image_credit_url=rec.image_credit_url,
        photo_checked=rec.photo_checked,
        must_visit=rec.must_visit,
        types=list(rec.types),
        primary_type=rec.primary_type,
        address=rec.address,
        website=rec.website,
        phone=rec.phone,
        opening_hours=rec.opening_hours,
        hours_source=rec.hours_source,
        summary=rec.summary,
        about=rec.about,
        wikipedia_url=rec.wikipedia_url,
        estimated_cost_usd=rec.estimated_cost_usd,
        cost_note=rec.cost_note,
    )


def _repriced(visit: Activity, rec: Optional[Recommendation], config: RecommenderConfig) -> Activity:
    """A meal spot costs what the meal it's now at costs (dinner more than breakfast). Entry doesn't change."""
    if not visit.is_meal or rec is None or rec.estimated_cost_usd is None:
        return visit
    cost = meal_cost(candidate_from_recommendation(rec).place, meal_kind_at(visit.start_time), rec.country_code, config)
    return visit.model_copy(update={"estimated_cost_usd": cost.usd, "cost_note": cost.note})


def _point(location: Optional[LatLngOut]) -> Optional[LatLng]:
    return LatLng(location.lat, location.lng) if location is not None else None


def _pinned_stop_for(visit: PlannedVisitIn, on: date, pinned: dict[str, tuple[date, Activity]],
                     seen: set[str]) -> Optional[str]:
    """The pinned stop a visit stands for: the one it names, or for a client that doesn't send pinnedId, one with its
    name (that day's at the same times first). None for any other visit."""
    if visit.pinned_id is not None:
        return visit.pinned_id
    if visit.place_id is not None:
        return None
    named = [(pid, d, a) for pid, (d, a) in pinned.items() if a.name == visit.name and pid not in seen]
    named.sort(key=lambda m: (m[1] != on, (m[2].start_time, m[2].end_time) != (visit.start_time, visit.end_time)))
    return named[0][0] if named else None


def apply_plan_edits(
    days: list[Day], recs: list[Recommendation], edit: PlanEditRequest, config: RecommenderConfig,
    *, check_hours: bool = True,
) -> tuple[list[Day], list[Recommendation]]:
    """(the edited days, the recommendations whose status or scheduled date changed). Raises PlanEditInvalid
    when the edit doesn't fit the stored plan: a day it doesn't have, a place that isn't one of the trip's, the
    same place twice, visits out of time order, a pinned stop moved, retimed or left out (only removing its pinned
    item takes it out: services/pinned_items.py), or (with `check_hours`) a visit scheduled when the place is closed.
    The assistant's changes pass check_hours=False: the traveler asked for them, so a closed place is a warning on
    the change's card (trip_assistant/changes/verify.py), not a refusal."""
    stored = {d.date: d for d in days}
    if len(edit.days) != len(stored) or {d.date for d in edit.days} != set(stored):
        raise PlanEditInvalid("This trip's plan changed since the page loaded. Reload the page to see it.")

    planned = {a.place_id: (d.date, a) for d in days for a in d.activities if a.place_id}
    placeholders = {a.name: a for d in days for a in d.activities if not a.place_id and a.source != "pinned"}
    pinned = {a.pinned_id: (d.date, a) for d in days for a in d.activities if a.source == "pinned" and a.pinned_id}
    scored = {r.place_id: r for r in recs}

    placed: dict[str, date] = {}
    pinned_kept: set[str] = set()
    edited: list[Day] = []
    for day_edit in edit.days:
        day = stored[day_edit.date]
        visits: list[Activity] = []
        for visit in day_edit.activities:
            pinned_id = _pinned_stop_for(visit, day.date, pinned, pinned_kept)
            if pinned_id is not None:
                if pinned_id not in pinned or pinned_id in pinned_kept:
                    raise PlanEditInvalid(f"{visit.name} isn't part of this plan.")
                on, stop = pinned[pinned_id]
                if on != day.date or (stop.start_time, stop.end_time) != (visit.start_time, visit.end_time):
                    raise PlanEditInvalid(f"That would move the pinned item {stop.name}. Remove it first.")
                if visits and stop.start_time < visits[-1].start_time:
                    raise PlanEditInvalid(f"{stop.name} starts before the visit ahead of it. Visits must be in time order.")
                pinned_kept.add(pinned_id)
                here, there = _point(visits[-1].location) if visits else None, _point(stop.location)
                visits.append(stop.model_copy(update={
                    "travel_minutes_from_previous": travel_minutes(here, there, config) if here and there else 0}))
                continue
            if visit.place_id is not None:
                if visit.place_id in placed:
                    raise PlanEditInvalid(f"{visit.name} is in the plan twice. Remove one of them.")
                placed[visit.place_id] = day.date
                before = planned.get(visit.place_id)
                if before is not None:
                    base, was_on = before[1], before[0]
                elif visit.place_id in scored:
                    base, was_on = activity_from_recommendation(scored[visit.place_id], config), None
                else:
                    raise PlanEditInvalid(f"{visit.name} isn't one of this trip's places. Pick it from the suggestions.")
            else:
                if visit.name not in placeholders:
                    raise PlanEditInvalid(f"{visit.name} isn't part of this plan.")
                base, was_on = placeholders[visit.name], day.date
            if visits and visit.start_time < visits[-1].start_time:
                raise PlanEditInvalid(f"{visit.name} starts before the visit ahead of it. Visits must be in time order.")
            unchanged_slot = was_on == day.date and base.start_time == visit.start_time and base.end_time == visit.end_time
            if check_hours and not unchanged_slot:
                reason = closed_reason(base, day.date, visit.start_time, visit.end_time)
                if reason:
                    raise PlanEditInvalid(reason)
            here, there = _point(visits[-1].location) if visits else None, _point(base.location)
            visits.append(_repriced(base.model_copy(update={
                "start_time": visit.start_time,
                "end_time": visit.end_time,
                "travel_minutes_from_previous": travel_minutes(here, there, config) if here and there else 0,
                # An hourly forecast is for the visit's old time; it's filled in again for the new one.
                "weather": base.weather if unchanged_slot else None,
            }), scored.get(visit.place_id) if visit.place_id else None, config))
        kept_pillar = any(v.place_id == day.pillar_place_id for v in visits)
        edited.append(day.model_copy(update={
            "activities": visits,
            "pillar_place_id": day.pillar_place_id if kept_pillar else None,
            "pillar_name": day.pillar_name if kept_pillar else None,
        }))

    left_out = [stop for pid, (_, stop) in pinned.items() if pid not in pinned_kept]
    if left_out:
        raise PlanEditInvalid(f"That would remove the pinned item {left_out[0].name}. Remove it from the trip's pinned "
                              "items instead.")

    changed: list[Recommendation] = []
    for rec in recs:
        on = placed.get(rec.place_id)
        if on is not None and (rec.status != "scheduled" or rec.scheduled_date != on):
            changed.append(rec.model_copy(update={"status": "scheduled", "scheduled_date": on}))
        elif on is None and rec.status == "scheduled":
            changed.append(rec.model_copy(update={"status": "suggested", "scheduled_date": None}))
    return edited, changed
