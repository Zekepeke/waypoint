"""A member's private plan for a trip day (Story 14).

Everything is for the caller's own uid, which the routes take from the auth token. These functions only read the
group's days and places; they never write anything but the caller's own personalPlans doc, and never call the
exclusion, regeneration, must-visit or version code. So a personal plan can't change the group itinerary, the trip's
version or live/state.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import PersonalPlanNotFound, PlanDayNotFound, PlanEditInvalid
from app.repositories import personal_plans as repo
from app.schemas.personal_plans import PersonalPlanOut, PersonalPlansOut, PersonalPlanUpdate
from recommendation_system.api import service as recommender_service
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.edits import activity_from_recommendation, closed_reason
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas import Activity, Day
from recommendation_system.storage import repository as plan_repo


def _out(doc: dict[str, Any], group: Day) -> PersonalPlanOut:
    stored_stop = doc.get("stopName") or group.stop_name
    return PersonalPlanOut(
        day_id=date.fromisoformat(doc["dayId"]),
        stop_name=stored_stop,
        group_stop_name=group.stop_name,
        stop_changed=stored_stop != group.stop_name,
        activities=[Activity.model_validate(a) for a in doc.get("activities") or []],
        updated_at=doc["updatedAt"],
    )


def list_my_plans(db: FirestoreClient, trip_id: str, uid: str) -> PersonalPlansOut:
    """The caller's plans for days the trip still has. A plan whose day is gone is ignored, not an error (it comes
    back if the date does)."""
    docs = repo.list_for_user(db, trip_id, uid)
    if not docs:
        return PersonalPlansOut(plans=[])
    days = {d.date.isoformat(): d for d in plan_repo.load_days(db, trip_id)}
    return PersonalPlansOut(plans=[_out(d, days[d["dayId"]]) for d in docs if d.get("dayId") in days])


@firestore.transactional
def _create(transaction: firestore.Transaction, db: FirestoreClient, trip_id: str, uid: str,
            day: date) -> tuple[dict[str, Any], Day]:
    group = repo.load_group_day(db, trip_id, day, transaction)
    if group is None:
        raise PlanDayNotFound()
    ref = repo.plan_ref(db, trip_id, uid, day)
    snap = ref.get(transaction=transaction)
    if snap.exists:  # already made (a second tab, a retry): keep it as it is
        return snap.to_dict() or {}, group
    doc = repo.to_doc(uid, day, group.stop_name, group.activities, repo.now())
    transaction.set(ref, doc)
    return doc, group


def create_my_plan(db: FirestoreClient, trip_id: str, uid: str, day: date) -> PersonalPlanOut:
    """Start the caller's plan for a day as a copy of the group's. Later group changes don't reach it."""
    recommender_service.wait_for_pending_save_sync(trip_id)  # a plan just generated is read once it is saved
    doc, group = _create(db.transaction(max_attempts=5), db, trip_id, uid, day)
    return _out(doc, group)


def update_my_plan(
    db: FirestoreClient, trip_id: str, uid: str, day: date, body: PersonalPlanUpdate, config: RecommenderConfig
) -> PersonalPlanOut:
    """Replace the caller's visits for the day. A visit must already be in their plan or in the group's day, or be
    one of the trip's scored places; what is shown about it is rebuilt here, never taken from the client."""
    recommender_service.wait_for_pending_save_sync(trip_id)
    group = repo.load_group_day(db, trip_id, day)
    if group is None:
        raise PlanDayNotFound()
    stored = repo.get(db, trip_id, uid, day)
    if stored is None:
        raise PersonalPlanNotFound()

    current = [Activity.model_validate(a) for a in stored.get("activities") or []]
    known = {a.place_id: a for a in [*group.activities, *current] if a.place_id}  # their own version wins
    placeholders = {a.name: a for a in [*group.activities, *current] if not a.place_id}
    wanted = {v.place_id for v in body.activities if v.place_id and v.place_id not in known}
    scored = {r.place_id: r for r in plan_repo.load_recommendations_by_id(db, trip_id, wanted)} if wanted else {}
    slots = {a.place_id: (a.start_time, a.end_time) for a in current if a.place_id}

    seen: set[str] = set()
    visits: list[Activity] = []
    for visit in body.activities:
        if visit.place_id is not None:
            if visit.place_id in seen:
                raise PlanEditInvalid(f"{visit.name} is in your plan twice. Remove one of them.")
            seen.add(visit.place_id)
            if visit.place_id in known:
                base = known[visit.place_id]
            elif visit.place_id in scored:
                base = activity_from_recommendation(scored[visit.place_id], config)
            else:
                raise PlanEditInvalid(f"{visit.name} isn't one of this trip's places. Pick it from the suggestions.")
        else:
            if visit.name not in placeholders:
                raise PlanEditInvalid(f"{visit.name} isn't part of this plan.")
            base = placeholders[visit.name]
        if visits and visit.start_time < visits[-1].start_time:
            raise PlanEditInvalid(f"{visit.name} starts before the visit ahead of it. Visits must be in time order.")
        unchanged_slot = visit.place_id is not None and slots.get(visit.place_id) == (visit.start_time, visit.end_time)
        if not unchanged_slot:
            reason = closed_reason(base, day, visit.start_time, visit.end_time)
            if reason:
                raise PlanEditInvalid(reason)
        here = visits[-1].location if visits else None
        there = base.location
        travel = travel_minutes(LatLng(here.lat, here.lng), LatLng(there.lat, there.lng), config) if here and there else 0
        visits.append(base.model_copy(update={
            "start_time": visit.start_time,
            "end_time": visit.end_time,
            "travel_minutes_from_previous": travel,
            "weather": base.weather if unchanged_slot else None,  # a forecast for the old time no longer fits
        }))

    doc = repo.to_doc(uid, day, stored.get("stopName") or group.stop_name, visits, repo.now())
    repo.plan_ref(db, trip_id, uid, day).set(doc)
    return _out(doc, group)


def delete_my_plan(db: FirestoreClient, trip_id: str, uid: str, day: date) -> None:
    """Reset: the caller sees the group plan for the day again. Deleting a plan that isn't there is fine."""
    repo.delete(db, trip_id, uid, day)
