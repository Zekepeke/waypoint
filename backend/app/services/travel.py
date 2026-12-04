"""Traveling mode (Sprint 3, Story 5): a trip is planned, then started, then lived day by day until it's completed.

  planning   -> traveling   POST /trips/{id}/start (owners and editors): opens on day 1
  traveling  -> traveling   POST /trips/{id}/travel/days/{day}/finish (any member): that day is locked, the next opens
  traveling  -> completed   finishing the last day (or the owner's POST /trips/{id}/end, ending it early)

The state lives on the trip doc, written as versioned edits (repositories/trip_versions.py) so two members finishing
the same day can't both go through: `finishedAt` (when it was started; the name predates traveling mode, and the
album, journal and copies already key off it), `currentDay`, `completedDays` and `endedAt` (completed: from then on
app/services/trip_ended.py refuses changes). TripOut.status reads the three states off those fields.

While it's traveling, members check off the current day's activities: on the group's plan (shared: anyone on the
trip sees it done, with who and when) or on their own plan of that day (personal plans, Story 14: only they see it).
Finished days are locked and later days aren't open yet. Members give the trip's places 1-5 stars and, if they like, a
written review: a place they've checked off, or any place on the group's plan (the end-of-trip wrap-up asks for
stars on every place). Each place's average across the group picks the group's favorite in Trip Wrapped. Reviews can
still be written, edited and deleted after the trip is completed.

Each member also rates the whole trip (trip reviews) and picks their one favorite activity of it, and has to rate
it before they end it: any member ending it early, or whoever finishes its last day (409 TRIP_REVIEW_NEEDED until
they have). Ending the trip ends it for everyone on it, and from then on nothing about it changes, its ratings,
reviews and favorites included (409 TRIP_ENDED; app/services/trip_ended.py), so every member's Trip Wrapped is made
from the same trip. Storage is repositories/travel.py.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import (
    DayLocked,
    DayNotCurrent,
    NotCheckedOff,
    PlaceReviewNotFound,
    TripActivityNotFound,
    TripAlreadyStarted,
    TripEnded,
    TripNotFound,
    TripNotTraveling,
    TripReviewNeeded,
)
from app.repositories import personal_plans as personal_plans_repo, travel as repo, trip_versions as versions
from app.repositories import trips as trips_repo
from app.schemas.travel import (
    CheckoffOut,
    CheckoffScope,
    PlaceRating,
    PlaceReviewIn,
    PlaceReviewOut,
    FavoriteTally,
    PlaceReviewsOut,
    TravelStateOut,
    TripReviewIn,
    TripReviewOut,
    TripReviewsOut,
)
from app.schemas.trips import TripOut
from app.schemas.users import UserOut


def total_days(trip: TripOut) -> int:
    """How many days the trip has, first and last included (as its album and calendar count them)."""
    return max(1, (trip.end_date - trip.start_date).days + 1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def started_fields(uid: str, now: datetime) -> dict[str, Any]:
    """What starting the trip writes: it's traveling, on day 1, no day finished yet."""
    return {"finishedAt": now, "finishedBy": uid, "currentDay": 1, "completedDays": {}}


def planning_fields() -> dict[str, Any]:
    """What taking a started trip back to planning writes: its days start over when it's started again."""
    return {"finishedAt": None, "finishedBy": None, "currentDay": None, "completedDays": {}}


def _reload(db: FirestoreClient, trip_id: str) -> TripOut:
    updated = trips_repo.get_trip(db, trip_id)
    if updated is None:
        raise TripNotFound()
    return updated


def start_trip(db: FirestoreClient, trip: TripOut, caller: UserOut, expected_version: int) -> TripOut:
    """Start the trip (owners and editors; the route checks the role): it opens on day 1. 409
    TRIP_ALREADY_STARTED once it's traveling, TRIP_ENDED once it's completed."""

    def apply(_t: Any, _ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("endedAt"):
            raise TripEnded()
        if data.get("finishedAt"):
            raise TripAlreadyStarted()  # started meanwhile, by someone else
        return started_fields(caller.uid, _now())

    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply, label="Started the trip")
    from app.services import trip_publishing

    trip_publishing.publish_quietly(db, trip.id)  # listed? Browse Trips keeps the plan as planned, apart from it
    return _reload(db, trip.id)


def finish_day(db: FirestoreClient, trip: TripOut, caller: UserOut, day: int, expected_version: int) -> TripOut:
    """Finish the trip's current day (any member): it's locked and the trip moves on to the next one, or, on its
    last day, is completed. 409 DAY_NOT_CURRENT for any other day (someone else finished it first, or the page is
    behind), TRIP_NOT_TRAVELING before the trip has started."""
    last = total_days(trip)
    if day >= last and trip.status == "traveling" and day == (trip.current_day or 1):
        require_trip_review(db, trip, caller)  # finishing the last day ends the trip

    def apply(_t: Any, _ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("endedAt"):
            raise TripEnded()
        if not data.get("finishedAt"):
            raise TripNotTraveling()
        current = data.get("currentDay") or 1
        if day != current:
            raise DayNotCurrent()
        now = _now()
        completed = dict(data.get("completedDays") or {})
        completed[str(day)] = {"at": now, "by": caller.uid}
        if day >= last:
            return {"completedDays": completed, "currentDay": day, "endedAt": now, "endedBy": caller.uid}
        return {"completedDays": completed, "currentDay": day + 1}

    label = "Finished the trip" if day >= last else f"Finished day {day}"
    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply, label=label)
    return _reload(db, trip.id)


# --- Check-offs ---

def activity_key(activity: dict[str, Any], day: int, index: int) -> str:
    """An activity's key, as the planner keys its stops (frontend lib/tripAdapter.ts): its place id, else its pinned
    item's ("pin-{id}"), else its place in the day ("act-{day}-{n}", n from 1)."""
    if activity.get("placeId"):
        return str(activity["placeId"])
    if activity.get("pinnedId"):
        return f"pin-{activity['pinnedId']}"
    return f"act-{day}-{index + 1}"


def _day_date(trip: TripOut, day: int) -> date:
    return trip.start_date + timedelta(days=day - 1)


def _activities(db: FirestoreClient, trip: TripOut, uid: str, day: int, scope: CheckoffScope) -> dict[str, str]:
    """The day's activities, {key: name}: the group's plan, or the member's own plan of that day."""
    when = _day_date(trip, day)
    if scope == "mine":
        own = personal_plans_repo.get(db, trip.id, uid, when)
        activities = list((own or {}).get("activities") or [])
    else:
        group = personal_plans_repo.load_group_day(db, trip.id, when)
        activities = [a.model_dump(by_alias=True) for a in group.activities] if group else []
    return {activity_key(a, day, i): str(a.get("name") or "Activity") for i, a in enumerate(activities)}


def _stored_scope(scope: CheckoffScope, uid: str) -> str:
    return repo.GROUP if scope == "group" else uid


def _check_day_open(trip: TripOut, day: int) -> None:
    """Only the current day of a trip that's traveling takes check-offs: finished days are locked, later ones wait."""
    if trip.status == "completed":
        raise TripEnded()
    if trip.status != "traveling":
        raise TripNotTraveling()
    if day != (trip.current_day or 1):
        message = ("That day is finished, so it's locked." if str(day) in trip.completed_days
                   else "That day hasn't started yet. Finish the current day first.")
        raise DayLocked(message)


def _checkoff_out(doc: dict[str, Any], trip: TripOut) -> CheckoffOut:
    by = str(doc.get("checkedBy") or "")
    member = trip.trip_members.get(by)
    return CheckoffOut(
        scope="group" if doc.get("scope") == repo.GROUP else "mine",
        day=int(doc.get("day") or 0),
        activity_key=str(doc.get("activityKey") or ""),
        name=str(doc.get("name") or ""),
        checked_at=doc["checkedAt"],
        checked_by=by,
        checked_by_username=(member.username if member and member.username else doc.get("checkedByUsername")),
    )


def _visible_checkoffs(db: FirestoreClient, trip: TripOut, uid: str) -> list[dict[str, Any]]:
    """The group's check-offs and this member's own: never another member's private ones."""
    docs = [d for d in repo.list_checkoffs(db, trip.id) if d.get("scope") in (repo.GROUP, uid) and d.get("checkedAt")]
    return sorted(docs, key=lambda d: (int(d.get("day") or 0), d["checkedAt"]))


def get_state(db: FirestoreClient, trip: TripOut, uid: str) -> TravelStateOut:
    return TravelStateOut(
        status=trip.status,
        current_day=trip.current_day,
        total_days=total_days(trip),
        completed_days=trip.completed_days,
        checkoffs=[_checkoff_out(d, trip) for d in _visible_checkoffs(db, trip, uid)],
        version=trip.version,
    )


def check_off(db: FirestoreClient, trip: TripOut, caller: UserOut, day: int, key: str,
              scope: CheckoffScope) -> TravelStateOut:
    """Check an activity of the current day off, with the time and who did it. Checking off one already checked
    keeps the first time. 404 ACTIVITY_NOT_FOUND if it isn't on that day's plan (the group's, or the caller's own)."""
    _check_day_open(trip, day)
    names = _activities(db, trip, caller.uid, day, scope)
    if key not in names:
        raise TripActivityNotFound()
    stored = _stored_scope(scope, caller.uid)
    if repo.get_checkoff(db, trip.id, stored, day, key) is None:
        repo.set_checkoff(db, trip.id, stored, day, key, {
            "scope": stored, "day": day, "activityKey": key, "name": names[key],
            "checkedAt": _now(), "checkedBy": caller.uid, "checkedByUsername": caller.username,
        })
    return get_state(db, trip, caller.uid)


def uncheck(db: FirestoreClient, trip: TripOut, caller: UserOut, day: int, key: str,
            scope: CheckoffScope) -> TravelStateOut:
    """Undo a check-off on the current day (anyone on the trip, for the group's plan). Not an error if it wasn't
    checked off."""
    _check_day_open(trip, day)
    repo.delete_checkoff(db, trip.id, _stored_scope(scope, caller.uid), day, key)
    return get_state(db, trip, caller.uid)


# --- Reviews ---

def _review_out(doc: dict[str, Any], trip: TripOut) -> PlaceReviewOut:
    uid = str(doc.get("uid") or "")
    member = trip.trip_members.get(uid)
    return PlaceReviewOut(
        activity_key=str(doc.get("activityKey") or ""),
        place_name=str(doc.get("placeName") or ""),
        day=doc.get("day"),
        uid=uid,
        username=(member.username if member and member.username else doc.get("username")),
        stars=int(doc["stars"]),
        text=str(doc.get("text") or ""),
        created_at=doc["createdAt"],
        updated_at=doc.get("updatedAt") or doc["createdAt"],
    )


def list_reviews(db: FirestoreClient, trip: TripOut) -> PlaceReviewsOut:
    """Every review on the trip, newest first, and each place's average stars and count."""
    reviews = [_review_out(d, trip) for d in repo.list_reviews(db, trip.id) if d.get("stars") and d.get("createdAt")]
    reviews.sort(key=lambda r: r.updated_at, reverse=True)
    totals: dict[str, list[int]] = {}
    for review in reviews:
        totals.setdefault(review.activity_key, []).append(review.stars)
    places = {key: PlaceRating(average=round(sum(stars) / len(stars), 2), count=len(stars))
              for key, stars in totals.items()}
    return PlaceReviewsOut(reviews=reviews, places=places)


def _checked_off(db: FirestoreClient, trip_id: str, uid: str, key: str) -> Optional[dict[str, Any]]:
    """The caller's latest check-off of this place, on the group's plan or their own; None if it isn't checked off."""
    docs = [d for d in repo.list_checkoffs(db, trip_id)
            if d.get("activityKey") == key and d.get("scope") in (repo.GROUP, uid)]
    return max(docs, key=lambda d: int(d.get("day") or 0)) if docs else None


def _planned_place(db: FirestoreClient, trip: TripOut, key: str) -> Optional[dict[str, Any]]:
    """The place on the group's plan with this key, as {name, day} (its first day); None if no day of the plan has it."""
    for day in range(1, total_days(trip) + 1):
        group = personal_plans_repo.load_group_day(db, trip.id, _day_date(trip, day))
        activities = [a.model_dump(by_alias=True) for a in group.activities] if group else []
        for index, activity in enumerate(activities):
            if activity_key(activity, day, index) == key:
                return {"name": str(activity.get("name") or "Activity"), "day": day}
    return None


def _refuse_once_ended(trip: TripOut) -> None:
    """An ended trip is final for everyone on it: 409 TRIP_ENDED (also refused before the route, by trip_ended.py)."""
    if trip.ended_at is not None:
        raise TripEnded()


def save_review(db: FirestoreClient, trip: TripOut, caller: UserOut, key: str, body: PlaceReviewIn) -> PlaceReviewsOut:
    """Write or edit the caller's rating of a place: one they've checked off (on the group's plan or their own), or
    any place on the group's plan. 409 NOT_CHECKED_OFF for a place on neither (another member's own plan), TRIP_ENDED
    once the trip has ended."""
    _refuse_once_ended(trip)
    place = _checked_off(db, trip.id, caller.uid, key) or _planned_place(db, trip, key)
    if place is None:
        raise NotCheckedOff()
    existing = repo.get_review(db, trip.id, key, caller.uid)
    now = _now()
    repo.set_review(db, trip.id, key, caller.uid, {
        "activityKey": key, "placeName": place.get("name") or "", "day": place.get("day"),
        "uid": caller.uid, "username": caller.username, "stars": body.stars, "text": body.text,
        "createdAt": (existing or {}).get("createdAt") or now, "updatedAt": now,
    })
    return list_reviews(db, trip)


def delete_review(db: FirestoreClient, trip: TripOut, caller: UserOut, key: str) -> PlaceReviewsOut:
    """Delete the caller's own review of a place (only their own: the review is looked up by their uid). 404
    PLACE_REVIEW_NOT_FOUND if they haven't reviewed it, TRIP_ENDED once the trip has ended."""
    _refuse_once_ended(trip)
    if repo.get_review(db, trip.id, key, caller.uid) is None:
        raise PlaceReviewNotFound()
    repo.delete_review(db, trip.id, key, caller.uid)
    return list_reviews(db, trip)


# --- Trip reviews: each member's rating of the whole trip ---

def _trip_review_out(doc: dict[str, Any], trip: TripOut) -> TripReviewOut:
    uid = str(doc.get("uid") or "")
    member = trip.trip_members.get(uid)
    return TripReviewOut(
        uid=uid,
        username=(member.username if member and member.username else doc.get("username")),
        stars=int(doc["stars"]),
        text=str(doc.get("text") or ""),
        favorite_key=doc.get("favoriteKey") or None,
        favorite_name=doc.get("favoriteName") or None,
        favorite_day=doc.get("favoriteDay"),
        created_at=doc["createdAt"],
        updated_at=doc.get("updatedAt") or doc["createdAt"],
    )


def list_trip_reviews(db: FirestoreClient, trip: TripOut, uid: str) -> TripReviewsOut:
    """Every member's rating of the trip, newest first, the group's average, and the caller's own."""
    reviews = [_trip_review_out(d, trip) for d in repo.list_trip_reviews(db, trip.id)
               if d.get("stars") and d.get("createdAt")]
    reviews.sort(key=lambda r: r.updated_at, reverse=True)
    average = round(sum(r.stars for r in reviews) / len(reviews), 2) if reviews else None
    mine = next((r for r in reviews if r.uid == uid), None)
    favorites: dict[str, FavoriteTally] = {}
    for r in sorted(reviews, key=lambda r: r.created_at):
        if not r.favorite_key:
            continue
        tally = favorites.setdefault(r.favorite_key, FavoriteTally(name=r.favorite_name or "", day=r.favorite_day, count=0))
        tally.count += 1
        tally.uids.append(r.uid)
    return TripReviewsOut(reviews=reviews, mine=mine, average=average, count=len(reviews), favorites=favorites)


def save_trip_review(db: FirestoreClient, trip: TripOut, caller: UserOut, body: TripReviewIn) -> TripReviewsOut:
    """Write or edit the caller's rating of the trip and their one favorite activity of it (a place they could rate:
    on the group's plan, or one they checked off; 409 NOT_CHECKED_OFF otherwise). While the trip is on: 409
    TRIP_NOT_TRAVELING while it's still being planned, TRIP_ENDED once it has ended."""
    _refuse_once_ended(trip)
    if trip.status == "planning":
        raise TripNotTraveling()
    favorite: Optional[dict[str, Any]] = None
    if body.favorite_key:
        favorite = _checked_off(db, trip.id, caller.uid, body.favorite_key) or _planned_place(db, trip, body.favorite_key)
        if favorite is None:
            raise NotCheckedOff("Pick your favorite from the trip's activities.")
    existing = repo.get_trip_review(db, trip.id, caller.uid)
    now = _now()
    repo.set_trip_review(db, trip.id, caller.uid, {
        "uid": caller.uid, "username": caller.username, "stars": body.stars, "text": body.text,
        "favoriteKey": body.favorite_key if favorite else None,
        "favoriteName": (favorite or {}).get("name") or None,
        "favoriteDay": (favorite or {}).get("day"),
        "createdAt": (existing or {}).get("createdAt") or now, "updatedAt": now,
    })
    return list_trip_reviews(db, trip, caller.uid)


def require_trip_review(db: FirestoreClient, trip: TripOut, caller: UserOut) -> None:
    """Whoever ends the trip rates it first: 409 TRIP_REVIEW_NEEDED until they have."""
    if repo.get_trip_review(db, trip.id, caller.uid) is None:
        raise TripReviewNeeded()
