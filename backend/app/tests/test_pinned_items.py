"""Story 10 end to end on the Firestore emulator: pinning items (events) to a trip day through the real routes. The
plan comes from the recommender with its fake places client (Collab, in test_collab_editing)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from typing import Any, Optional

import pytest

from app.repositories import trips as trips_repo
from app.repositories.member_records import write_member_added
from app.services import shared_view, trip_copies
from app.services.pinned_items import placeable
from app.tests.test_collab_editing import Collab
from recommendation_system.api import service as plan_service
from recommendation_system.config import get_recommender_config
from recommendation_system.scheduling.pinned import minutes, overlaps
from recommendation_system.storage import repository as plan_repo
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request
from trip_assistant.changes.models import TripFieldChanges

VENUE = {"name": "Palau de la Música", "lat": 41.3876, "lng": 2.1753, "placeId": "tm_venue_1"}


@pytest.fixture
def collab(emulator_db, api, unique_uid) -> Collab:
    return Collab(emulator_db, api, unique_uid[-8:])


def url(c: Collab, item_id: Optional[str] = None, version: Optional[int] = None) -> str:
    v = c.version if version is None else version
    return f"/trips/{c.trip_id}/pinned-items" + (f"/{item_id}" if item_id else "") + f"?expectedVersion={v}"


def event(day: str, start: str, end: Optional[str], title: str = "Concert") -> dict[str, Any]:
    """A Ticketmaster event; each title is its own event (its own id)."""
    ref = {"provider": "ticketmaster", "id": f"G5v1-{title}", "url": "https://example.com/e/1"}
    body: dict[str, Any] = {"title": title, "date": day, "startTime": start, "venue": VENUE, "sourceRef": ref}
    if end is not None:
        body["endTime"] = end
    return body


def day_doc(c: Collab, day: str) -> dict[str, Any]:
    return c.db.collection("trips").document(c.trip_id).collection("days").document(day).get().to_dict()


def trip_doc(c: Collab) -> dict[str, Any]:
    return c.db.collection("trips").document(c.trip_id).get().to_dict()


def everything(c: Collab) -> tuple[Any, ...]:
    """What a refused request must leave as it was: the days, the places' statuses, the trip doc and version."""
    days = {s.id: s.to_dict() for s in c.db.collection("trips").document(c.trip_id).collection("days").stream()}
    statuses = sorted((r.place_id, r.status) for r in plan_repo.load_recommendations(c.db, c.trip_id))
    return days, statuses, trip_doc(c).get("pinnedItems"), c.version


def plain_stop(c: Collab, day: str) -> dict[str, Any]:
    """A sight the planner put in the day (not a meal or a placeholder)."""
    return next(a for a in day_doc(c, day)["activities"] if a["placeId"] and not a["isMeal"])


def test_pinning_puts_its_stop_in_the_day_and_sends_what_it_overlaps_back_to_suggestions(collab):
    day = collab.days()[0]["date"]
    target = plain_stop(collab, day)
    before = collab.version
    res = collab.as_(collab.editor).post(url(collab), json=event(day, target["startTime"], target["endTime"]))
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["version"] == before + 1 == collab.version == collab.live_version  # other members are told
    item = body["item"]
    assert item["addedBy"] == collab.editor and item["flagged"] is False and item["venue"]["name"] == VENUE["name"]
    assert any(d["placeId"] == target["placeId"] and d["reason"] == "suggested" for d in body["displaced"])

    stored = day_doc(collab, day)["activities"]
    stop = next(a for a in stored if a["source"] == "pinned")
    assert (stop["pinnedId"], stop["placeId"], stop["name"], stop["startTime"], stop["endTime"]) == \
        (item["id"], None, "Concert", target["startTime"], target["endTime"])
    assert target["placeId"] not in [a["placeId"] for a in stored]
    assert plan_repo.load_recommendation(collab.db, collab.trip_id, target["placeId"]).status == "suggested"
    assert [i["id"] for i in trip_doc(collab)["pinnedItems"]] == [item["id"]]
    # Busy stops never overlap it.
    for a in stored:
        if a["source"] != "pinned":
            assert minutes(a["endTime"]) <= minutes(stop["startTime"]) or minutes(a["startTime"]) >= minutes(stop["endTime"])


@pytest.mark.parametrize("make, code, message", [
    (lambda c, d: event("2026-12-25", "20:00", "22:00"), "outside_trip_dates",
     "2026-12-25 isn't one of this trip's days (2026-11-02 to 2026-11-04)."),
    (lambda c, d: event(d, "20:00", None), "invalid_time", "Give a start and an end time (HH:MM)."),
    (lambda c, d: event(d, "22:00", "20:00"), "invalid_time", "Concert ends at 20:00, before it starts at 22:00."),
    (lambda c, d: event(d, "25:00", "26:00"), "invalid_time", "Give a start and an end time (HH:MM)."),
], ids=["outside_trip_dates", "missing_end", "end_before_start", "not_a_time"])
def test_an_item_that_cant_be_added_as_asked_is_a_422_and_nothing_is_saved(collab, make, code, message):
    day = collab.days()[0]["date"]
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab), json=make(collab, day))
    assert res.status_code == 422, res.text
    assert res.json()["error"] == {"code": code, "message": message, "field": res.json()["error"].get("field")}
    assert everything(collab) == before


def test_an_item_that_overlaps_another_pinned_one_names_it(collab):
    day = collab.days()[0]["date"]
    assert collab.as_(collab.editor).post(url(collab), json=event(day, "20:00", "22:00", "Opera")).status_code == 201
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab), json=event(day, "21:00", "23:00", "Jazz night"))
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "pinned_overlap"
    assert res.json()["error"]["message"] == "This overlaps Opera (20:00-22:00). Remove it first."
    assert everything(collab) == before
    # Two shows at the same venue are fine when they don't overlap.
    assert collab.as_(collab.editor).post(url(collab), json=event(day, "22:00", "23:30", "Late show")).status_code == 201


def test_pinning_the_same_event_again_says_it_is_already_in_the_plan(collab):
    day = collab.days()[0]["date"]
    assert collab.as_(collab.editor).post(url(collab), json=event(day, "20:00", "22:00", "Opera")).status_code == 201
    before = everything(collab)
    for start, end in (("20:00", "22:00"), ("10:00", "11:00")):  # at the same time (it overlaps itself) or not
        res = collab.as_(collab.editor).post(url(collab), json=event(day, start, end, "Opera"))
        assert res.status_code == 400, res.text
        assert res.json()["error"] == {"code": "already_pinned", "message": "This event is already in your plan.", "field": None}
    assert everything(collab) == before


def test_an_item_that_overlaps_a_must_visit_is_refused(collab):
    day = collab.days()[0]["date"]
    doc = day_doc(collab, day)
    must = next(a for a in doc["activities"] if a["placeId"] and not a["isMeal"])
    must["mustVisit"] = True
    collab.db.collection("trips").document(collab.trip_id).collection("days").document(day).set(doc)
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab), json=event(day, must["startTime"], must["endTime"]))
    assert res.status_code == 422
    assert res.json()["error"] == {"code": "must_visit_overlap", "field": None,
                                   "message": f"This overlaps your must-visit {must['name']}. Move or remove it first."}
    assert everything(collab) == before


def test_a_stale_version_is_a_409_and_nothing_is_saved(collab):
    day = collab.days()[0]["date"]
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab, version=collab.version - 1), json=event(day, "20:00", "22:00"))
    assert res.status_code == 409 and res.json()["error"]["code"] == "trip_conflict"
    assert everything(collab) == before

    item = collab.as_(collab.editor).post(url(collab), json=event(day, "20:00", "22:00")).json()["item"]
    before = everything(collab)
    res = collab.as_(collab.editor).delete(url(collab, item["id"], version=collab.version - 1))
    assert res.status_code == 409 and res.json()["error"]["code"] == "trip_conflict"
    assert everything(collab) == before


def add_viewer(c: Collab) -> str:
    """A member with the read-only viewer role (the backend has it; the app invites people as editors)."""
    viewer = f"viewer-{c.trip_id[-8:]}"
    c.db.collection("users").document(viewer).set({
        "username": f"v_{c.trip_id[-10:]}".replace("-", "_"), "email": f"{viewer}@example.com",
        "authProvider": "password", "photoUrl": None, "createdAt": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    now = datetime.now(timezone.utc)
    batch = c.db.batch()
    write_member_added(batch, c.db.collection("trips").document(c.trip_id), viewer,
                       {"userId": viewer, "username": "vi", "role": "viewer", "joinedAt": now,
                        "sharingLocation": False, "lastLatitude": None, "lastLongitude": None}, now)
    batch.commit()
    return viewer


def test_only_owners_and_editors_can_pin_and_remove(collab):
    day = collab.days()[0]["date"]
    viewer = add_viewer(collab)
    for uid in (collab.owner, collab.editor):
        added = collab.as_(uid).post(url(collab), json=event(day, "21:00", "22:30", f"Show by {uid}"))
        assert added.status_code == 201, added.text
        item_id = added.json()["item"]["id"]

        before = everything(collab)
        for outsider in (viewer, collab.stranger):
            res = collab.as_(outsider).delete(url(collab, item_id))
            assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member", res.text
            res = collab.as_(outsider).post(url(collab), json=event(day, "08:00", "08:30", "Breakfast show"))
            assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member", res.text
        assert everything(collab) == before

        assert collab.as_(uid).delete(url(collab, item_id)).status_code == 200
    assert trip_doc(collab)["pinnedItems"] == []


def test_two_items_at_one_venue_at_different_times_are_both_kept_and_the_venue_leaves_the_day(collab):
    day = collab.days()[0]["date"]
    sight = plain_stop(collab, day)
    venue = {"name": sight["name"], "lat": sight["location"]["lat"], "lng": sight["location"]["lng"]}
    assert minutes(sight["endTime"]) <= minutes("19:00")  # it leaves for being the venue, not for overlapping
    shows = []
    for title, start, end in (("Early show", "19:00", "20:30"), ("Late show", "21:00", "22:30")):
        res = collab.as_(collab.editor).post(url(collab), json={**event(day, start, end, title), "venue": venue})
        assert res.status_code == 201, res.text
        shows.append(res.json()["item"]["id"])

    stored = day_doc(collab, day)["activities"]
    assert [(a["pinnedId"], a["startTime"], a["endTime"]) for a in stored if a["source"] == "pinned"] == [
        (shows[0], "19:00", "20:30"), (shows[1], "21:00", "22:30")]
    assert sight["placeId"] not in [a["placeId"] for a in stored]  # already there for the shows
    assert not [a for a in stored if a["source"] != "pinned" and a["name"] == sight["name"]]


def test_pinning_takes_the_venue_out_of_the_trips_other_days_too(collab):
    first, second = collab.days()[0]["date"], collab.days()[1]["date"]
    sight = plain_stop(collab, second)
    venue = {"name": sight["name"], "lat": sight["location"]["lat"], "lng": sight["location"]["lng"]}
    res = collab.as_(collab.editor).post(url(collab), json={**event(first, "21:00", "22:30"), "venue": venue})
    assert res.status_code == 201, res.text
    assert any(d["placeId"] == sight["placeId"] and d["reason"] == "suggested" for d in res.json()["displaced"])
    assert sight["placeId"] not in [a["placeId"] for a in day_doc(collab, second)["activities"]]
    statuses = {r.place_id: r.status for r in plan_repo.load_recommendations(collab.db, collab.trip_id)}
    assert statuses[sight["placeId"]] == "suggested"


def test_removing_an_item_takes_out_it_and_its_stop_and_nothing_else(collab):
    day = collab.days()[0]["date"]
    added = collab.as_(collab.editor).post(url(collab), json=event(day, "21:00", "22:30")).json()
    after_pin = day_doc(collab, day)["activities"]
    statuses = sorted((r.place_id, r.status) for r in plan_repo.load_recommendations(collab.db, collab.trip_id))
    other_days = {d["date"]: d for d in collab.days() if d["date"] != day}

    res = collab.as_(collab.editor).delete(url(collab, added["item"]["id"]))
    assert res.status_code == 200, res.text
    assert res.json()["version"] == collab.version
    assert day_doc(collab, day)["activities"] == [a for a in after_pin if a["source"] != "pinned"]
    assert sorted((r.place_id, r.status) for r in plan_repo.load_recommendations(collab.db, collab.trip_id)) == statuses
    assert {d["date"]: d for d in collab.days() if d["date"] != day} == other_days
    assert trip_doc(collab)["pinnedItems"] == []
    missing = collab.as_(collab.editor).delete(url(collab, added["item"]["id"]))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "pinned_item_not_found"


def _edit_body(c: Collab) -> dict[str, Any]:
    """The plan as the client sends it back: each visit's place (or pinned item), name and times."""
    return {"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "pinnedId": a.pinned_id, "name": a.name, "isMeal": a.is_meal,
         "startTime": a.start_time, "endTime": a.end_time} for a in d.activities]}
        for d in plan_repo.load_days(c.db, c.trip_id)]}


def test_a_client_cant_move_drop_or_fake_a_pinned_stop(collab):
    day = collab.days()[0]["date"]
    collab.as_(collab.editor).post(url(collab), json=event(day, "21:00", "22:30"))
    plan = "/trips/{}/plan/days?expectedVersion={}"

    unchanged = _edit_body(collab)
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=unchanged)
    assert res.status_code == 200, res.text  # sent back as it is: kept
    assert any(a["source"] == "pinned" for a in day_doc(collab, day)["activities"])

    unnamed = _edit_body(collab)  # a client that doesn't name it by its item isn't matched by name
    for a in unnamed["days"][0]["activities"]:
        a.pop("pinnedId")
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=unnamed)
    assert res.status_code == 422 and res.json()["error"]["message"] == "Concert isn't part of this plan."

    moved = _edit_body(collab)
    stop = next(a for a in moved["days"][0]["activities"] if a["name"] == "Concert")
    stop["startTime"], stop["endTime"] = "21:30", "23:00"
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=moved)
    assert res.status_code == 422
    assert res.json()["error"]["message"] == "That would move the pinned item Concert. Remove it first."

    dropped = _edit_body(collab)
    dropped["days"][0]["activities"] = [a for a in dropped["days"][0]["activities"] if a["name"] != "Concert"]
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=dropped)
    assert res.status_code == 422
    assert res.json()["error"]["message"] == ("That would remove the pinned item Concert. Remove it from the trip's "
                                              "pinned items instead.")

    faked = _edit_body(collab)
    normal = next(a for a in faked["days"][1]["activities"] if a["placeId"] and not a["isMeal"])
    normal["source"] = "pinned"
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=faked)
    assert res.status_code == 200, res.text
    saved = next(a for a in day_doc(collab, faked["days"][1]["date"])["activities"] if a["placeId"] == normal["placeId"])
    assert saved["source"] == "planner" and saved.get("pinnedId") is None

    made_up = _edit_body(collab)
    made_up["days"][1]["activities"].append({"pinnedId": "not_an_item", "name": "Free tickets",
                                             "startTime": "23:00", "endTime": "23:30"})
    res = collab.as_(collab.editor).put(plan.format(collab.trip_id, collab.version), json=made_up)
    assert res.status_code == 422 and res.json()["error"]["message"] == "Free tickets isn't part of this plan."


def test_changing_dates_flags_items_outside_them_and_unflags_them_back_never_deleting(collab):
    last = collab.days()[-1]["date"]  # 2026-11-04
    item = collab.as_(collab.editor).post(url(collab), json=event(last, "20:00", "22:00")).json()["item"]
    dates = "/trips/{}/dates?expectedVersion={}"
    res = collab.as_(collab.editor).put(dates.format(collab.trip_id, collab.version),
                                        json={"startDate": "2026-11-02", "endDate": "2026-11-03"})
    assert res.status_code == 200, res.text
    assert [(i["id"], i["flagged"]) for i in res.json()["pinnedItems"]] == [(item["id"], True)]
    assert trip_doc(collab)["pinnedItems"][0]["flagged"] is True
    res = collab.as_(collab.editor).put(dates.format(collab.trip_id, collab.version),
                                        json={"startDate": "2026-11-02", "endDate": "2026-11-04"})
    assert [(i["id"], i["flagged"]) for i in res.json()["pinnedItems"]] == [(item["id"], False)]


def test_planning_again_keeps_the_pinned_stop_and_out_of_date_items_get_none(collab):
    days = collab.days()
    first, last = days[0]["date"], days[-1]["date"]
    kept = collab.as_(collab.editor).post(url(collab), json=event(first, "21:00", "22:30")).json()["item"]
    collab.as_(collab.editor).post(url(collab), json=event(last, "21:00", "22:30", "Late show"))
    trips_repo.set_dates(collab.db, collab.trip_id, date(2026, 11, 2), date(2026, 11, 3), collab.version, collab.owner)

    trip = trips_repo.get_trip(collab.db, collab.trip_id)
    config = get_recommender_config()
    request = make_request(startDate="2026-11-02", endDate="2026-11-03")
    asyncio.run(plan_service.generate_for_trip(collab.db, collab.trip_id, request, FakePlacesClient(config), config,
                                               updated_by=collab.owner, pinned=placeable(trip.pinned_items)))
    pinned = [(d.date.isoformat(), a.pinned_id) for d in plan_repo.load_days(collab.db, collab.trip_id)
              for a in d.activities if a.source == "pinned"]
    assert pinned == [(first, kept["id"])]
    assert len(trips_repo.get_trip(collab.db, collab.trip_id).pinned_items) == 2  # the flagged one is kept


def test_a_visitor_sees_no_pinned_items_or_stops_and_a_copy_doesnt_get_them(collab):
    day = collab.days()[0]["date"]
    collab.as_(collab.editor).post(url(collab), json=event(day, "21:00", "22:30"))
    trip = trips_repo.get_trip(collab.db, collab.trip_id)
    plan = asyncio.run(plan_service.get_plan_for_trip(collab.db, collab.trip_id))
    assert trip.pinned_items and any(a.source == "pinned" for d in plan.days for a in d.activities)

    assert shared_view.for_visitor(trip, trip).pinned_items == []
    seen = shared_view.for_visitor(plan, trip)
    assert not any(a.source == "pinned" for d in seen.days for a in d.activities)
    assert sum(len(d.activities) for d in seen.days) == sum(len(d.activities) for d in plan.days) - 1

    from app.repositories import users as users_repo

    copier = users_repo.get_user(collab.db, collab.stranger)
    copy, plan_copied = trip_copies.copy_trip(collab.db, copier, trip, start_date=date(2027, 1, 4),
                                              end_date=date(2027, 1, 6), suggest_hotels=False, suggest_transport=False)
    assert plan_copied and copy.pinned_items == []
    copied = plan_repo.load_days(collab.db, copy.id)
    assert copied and not any(a.source == "pinned" for d in copied for a in d.activities)


def test_undoing_an_assistant_date_change_puts_the_pinned_items_back_as_they_were():
    """Undo restores the trip fields a change wrote (field_paths): /dates writes pinnedItems' flags too."""
    paths = TripFieldChanges(start_date=date(2026, 11, 2), end_date=date(2026, 11, 3)).field_paths()
    assert {"startDate", "endDate", "pinnedItems"} <= set(paths)
    assert "pinnedItems" not in TripFieldChanges(budget=900).field_paths()


def test_the_generate_route_puts_the_trips_pinned_items_back_in_the_new_plan(collab):
    from app.main import app
    from recommendation_system.api.dependencies import get_places_client

    days = [d["date"] for d in collab.days()]
    # One in the evening and one in the middle of the day, where the planner would otherwise put sights and lunch.
    items = [collab.as_(collab.editor).post(url(collab), json=event(day, start, end, title)).json()["item"]
             for day, start, end, title in ((days[0], "21:00", "22:30", "Concert"),
                                            (days[1], "12:00", "14:00", "Matinee"))]

    async def fake_places() -> Any:
        yield FakePlacesClient(get_recommender_config())

    app.dependency_overrides[get_places_client] = fake_places
    body = make_request(refreshSearch=True).model_dump(by_alias=True, mode="json", exclude={"must_visit"})
    res = collab.as_(collab.editor).post(f"/trips/{collab.trip_id}/generate?expectedVersion={collab.version}", json=body)
    assert res.status_code == 200, res.text
    plan = plan_repo.load_days(collab.db, collab.trip_id)
    assert [(d.date.isoformat(), a.pinned_id, a.start_time, a.end_time) for d in plan for a in d.activities
            if a.source == "pinned"] == [(i["date"], i["id"], i["startTime"], i["endTime"]) for i in items]
    for d in plan:  # no stop or meal overlaps a pinned one
        for pin in (a for a in d.activities if a.source == "pinned"):
            for a in d.activities:
                if a.source != "pinned" and a.start_time and a.end_time:
                    assert not overlaps(minutes(a.start_time), minutes(a.end_time),
                                        minutes(pin.start_time), minutes(pin.end_time)), (d.date, a.name, pin.name)


def test_on_a_driving_day_a_venue_far_from_the_drive_is_refused_and_one_on_the_route_is_accepted(collab):
    from recommendation_system.tests.helpers import road_trip_request

    # The trip becomes a Dallas -> Grand Canyon -> Yosemite road trip, planned for its dates.
    trips_repo.set_dates(collab.db, collab.trip_id, date(2026, 11, 2), date(2026, 11, 11), collab.version, collab.owner)
    config = get_recommender_config()
    asyncio.run(plan_service.generate_for_trip(collab.db, collab.trip_id, road_trip_request(),
                                               FakePlacesClient(config), config, updated_by=collab.owner))
    days = plan_repo.load_days(collab.db, collab.trip_id)
    drive = [d for d in days if d.kind == "transit" and any(a.place_id and not a.is_meal for a in d.activities)][-1]
    stop = [a for a in drive.activities if a.place_id and not a.is_meal][-1]
    later = f"{minutes(stop.end_time) // 60 + 1:02d}:00"
    until = f"{minutes(stop.end_time) // 60 + 2:02d}:00"

    dallas = {"name": "AT&T Performing Arts Center", "lat": 32.7904, "lng": -96.7988}
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab), json={**event(drive.date.isoformat(), later, until),
                                                            "venue": dallas})
    assert res.status_code == 422, res.text
    error = res.json()["error"]
    assert error["code"] == "venue_unreachable"
    assert error["message"].startswith("You'll be about ") and error["message"].endswith(
        " km away from AT&T Performing Arts Center that day.")
    assert everything(collab) == before

    on_route = {"name": "Roadside hall", "lat": stop.location.lat + 0.01, "lng": stop.location.lng}
    res = collab.as_(collab.editor).post(url(collab), json={**event(drive.date.isoformat(), later, until),
                                                            "venue": on_route})
    assert res.status_code == 201, res.text
    assert res.json()["warnings"] == [f"Concert at {later} is on a travel day: leave time for the drive around it."]


def test_the_assistant_edits_around_a_pinned_stop_and_cant_move_it():
    import json as _json
    from unittest.mock import MagicMock

    from recommendation_system.schemas import Activity, LatLngOut
    from trip_assistant.context.snapshot import build_snapshot
    from trip_assistant.llm.types import ToolCall
    from trip_assistant.tests import trip_fixtures as fx
    from trip_assistant.tools.read import READ_TOOLS
    from trip_assistant.tools.registry import ToolContext, ToolRegistry
    from trip_assistant.tools.write import WRITE_TOOLS

    days = fx.days()
    concert = Activity(source="pinned", pinned_id="pin1", name="Concert", category="event", start_time="20:00",
                       end_time="22:00", location=LatLngOut(lat=48.87, lng=2.33))
    days[0] = days[0].model_copy(update={"activities": [*days[0].activities, concert]})
    registry = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)

    def propose(ops: list[dict[str, Any]]) -> dict[str, Any]:
        ctx = ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(),
                          snapshot=build_snapshot(fx.trip(), days, fx.latest()), today=date(2026, 10, 30),
                          preloaded_places=fx.recommendations())
        result = asyncio.run(registry.dispatch(ToolCall("c1", "propose_plan_change", _json.dumps({"ops": ops})), ctx))
        return _json.loads(result.content)

    assert propose([{"op": "add", "new_place": "Sainte-Chapelle", "day": 2}])["ok"] is True
    moved = propose([{"op": "move", "stop": "Concert", "day": 2, "start": "20:00"}])
    assert moved["ok"] is False
    assert any("pinned item Concert" in p for p in moved.get("problems", [])), moved
