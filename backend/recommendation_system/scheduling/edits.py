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
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas import Activity, Day, LatLngOut, Recommendation
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.schemas.plan_edit import PlanEditRequest


def activity_from_recommendation(rec: Recommendation, config: RecommenderConfig) -> Activity:
    """A scored place as a visit in the plan (times are set by the caller)."""
    return Activity(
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


def apply_plan_edits(
    days: list[Day], recs: list[Recommendation], edit: PlanEditRequest, config: RecommenderConfig,
) -> tuple[list[Day], list[Recommendation]]:
    """(the edited days, the recommendations whose status or scheduled date changed). Raises PlanEditInvalid
    when the edit doesn't fit the stored plan: a day it doesn't have, a place that isn't one of the trip's, the
    same place twice, or visits out of time order."""
    stored = {d.date: d for d in days}
    if len(edit.days) != len(stored) or {d.date for d in edit.days} != set(stored):
        raise PlanEditInvalid("This trip's plan changed since the page loaded. Reload the page to see it.")

    planned = {a.place_id: (d.date, a) for d in days for a in d.activities if a.place_id}
    placeholders = {a.name: a for d in days for a in d.activities if not a.place_id}
    scored = {r.place_id: r for r in recs}

    placed: dict[str, date] = {}
    edited: list[Day] = []
    for day_edit in edit.days:
        day = stored[day_edit.date]
        visits: list[Activity] = []
        for visit in day_edit.activities:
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
            here, there = _point(visits[-1].location) if visits else None, _point(base.location)
            unchanged_slot = was_on == day.date and base.start_time == visit.start_time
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

    changed: list[Recommendation] = []
    for rec in recs:
        on = placed.get(rec.place_id)
        if on is not None and (rec.status != "scheduled" or rec.scheduled_date != on):
            changed.append(rec.model_copy(update={"status": "scheduled", "scheduled_date": on}))
        elif on is None and rec.status == "scheduled":
            changed.append(rec.model_copy(update={"status": "suggested", "scheduled_date": None}))
    return edited, changed
