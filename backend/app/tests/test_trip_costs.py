"""What a trip costs its group (Sprint 3, Story 6): who shares a room, the plan priced with the trip's flights and
hotels, each room's price split among the people in it, and the per-traveler total kept on the trip."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.errors import InvalidRooms
from app.schemas.trips import Room, TripOut
from app.services import background, rooms, trip_costs
from app.tests.test_trip_album import FakeDb, _client
from app.tests.test_trip_travel import _clear_overrides, db  # noqa: F401  (fixtures)
from recommendation_system.budget import lodging_for, summarize
from recommendation_system.schemas import Activity, Day, TransportCost

T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _member(uid: str, role: str = "editor", minutes: int = 0) -> dict[str, Any]:
    return {"userId": uid, "username": f"{uid}_u", "role": role, "joinedAt": T0 + timedelta(minutes=minutes)}


def _with_members(db: FakeDb, *uids: str) -> None:
    doc = db.store["trips/t1"]
    doc["tripMembers"] = {"owner": _member("owner", "owner")}
    for i, uid in enumerate(uids, 1):
        doc["tripMembers"][uid] = _member(uid, minutes=i)
    doc["memberIds"] = list(doc["tripMembers"])


def _trip(db: FakeDb) -> TripOut:
    return TripOut.model_validate({**db.store["trips/t1"], "id": "t1"})


# --- Rooms ---

def test_people_are_paired_up_in_the_order_they_joined(db):
    _with_members(db, "b", "c", "d", "e")
    arranged = rooms.rooms_for_trip(_trip(db))
    assert [r.member_ids for r in arranged] == [["owner", "b"], ["c", "d"], ["e"]]
    assert [r.name for r in arranged] == ["Room 1", "Room 2", "Room 3"]
    assert rooms.room_guests(_trip(db)) == 2


def test_an_arrangement_drops_people_who_left_and_places_new_ones():
    stored = [Room(id="r1", name="Suite", member_ids=["owner", "gone"]), Room(id="r2", member_ids=["gone2"])]
    arranged = rooms.effective_rooms(stored, ["owner", "new1", "new2"])
    assert [(r.id, r.member_ids) for r in arranged] == [("r1", ["owner", "new1"]), ("room-2", ["new2"])]
    assert arranged[0].name == "Suite"


def test_an_editors_arrangement_must_give_everyone_exactly_one_room():
    members = ["owner", "b", "c"]
    ok = rooms.check_rooms([Room(id="a", member_ids=["owner"]), Room(id="b", name=" Twin ", member_ids=["b", "c"])],
                           members)
    assert [r.name for r in ok] == ["Room 1", "Twin"]
    for bad in ([Room(id="a", member_ids=["owner", "b"])],  # c has no room
                [Room(id="a", member_ids=["owner", "b", "c"]), Room(id="b", member_ids=["c"])],  # c twice
                [Room(id="a", member_ids=["owner", "b", "c", "x"])],  # x isn't on the trip
                [Room(id="a", member_ids=["owner", "b", "c"]), Room(id="b", member_ids=[])],  # an empty room
                [Room(id="a", member_ids=["owner"]), Room(id="a", member_ids=["b", "c"])]):  # same id
        with pytest.raises(InvalidRooms):
            rooms.check_rooms(bad, members)


# --- What's priced ---

def _hotel(total: float, **extra: Any) -> dict[str, Any]:
    return {"id": "h1", "name": "Hotel", "tier": "recommended", "pricePerNightUsd": total / 4, "totalPriceUsd": total,
            "location": {"latitude": 38.7, "longitude": -9.1}, "provider": "booking.com", **extra}


def _flight(price: float, provider: str = "duffel", live: bool = True) -> dict[str, Any]:
    airport = {"iata": "LIS", "name": "Lisbon", "city": "Lisbon", "latitude": 38.7, "longitude": -9.1}
    return {"originAirport": airport, "destinationAirport": airport, "airline": "TAP", "flightNumber": "TP1",
            "priceUsd": price, "isLive": live, "provider": provider, "durationText": "2h", "stops": 0}


def test_live_costs_read_the_trips_fare_hotel_and_rooms(db):
    _with_members(db, "b", "c")
    doc = db.store["trips/t1"]
    doc["flightRoute"] = {"hasFlight": True, "flight": _flight(520)}
    doc["hotelOptions"] = {"hasHotels": True, "hotel": _hotel(640), "options": [_hotel(640)]}
    live = trip_costs.live_costs(_trip(db))
    assert (live.travelers, live.rooms, live.home_fare_usd, live.room_stay_usd) == (3, 2, 520, 640)


def test_an_imported_booking_or_an_estimate_isnt_a_fare(db):
    doc = db.store["trips/t1"]
    doc["flightRoute"] = {"hasFlight": True, "flight": _flight(0, provider="booking", live=False)}
    assert trip_costs.live_costs(_trip(db)).home_fare_usd is None
    doc["preferences"]["suggestTransport"] = False
    doc["flightRoute"] = {"hasFlight": True, "flight": _flight(520)}
    assert trip_costs.live_costs(_trip(db)).home_fare_usd is None  # travel isn't suggested: nothing priced


def test_stays_without_a_hotel_price_are_counted_as_nights_to_estimate(db):
    def stay(day: str, nights: int, hotel: Any) -> dict[str, Any]:
        return {"kind": "stop", "name": "Porto", "latitude": 41.1, "longitude": -8.6, "checkInDate": day,
                "checkOutDate": day, "nights": nights, "hotels": {"hasHotels": hotel is not None, "hotel": hotel}}

    db.store["trips/t1"]["stayHotels"] = [stay("2026-06-01", 2, _hotel(300)), stay("2026-06-03", 2, None)]
    live = trip_costs.live_costs(_trip(db))
    assert (live.room_stay_usd, live.unpriced_nights) == (300, 2)


# --- The group's estimate ---

def _days(n: int = 5) -> list[Day]:
    return [Day(date=f"2026-06-0{i + 1}", day_index=i, kind="explore", stop_name="Lisbon",
                activities=[Activity(place_id=f"p{i}", name=f"P{i}", category="museum", start_time="10:00",
                                     end_time="11:00", estimated_cost_usd=20.0),
                            Activity(name="Dinner", category="meal", start_time="19:00", end_time="20:00",
                                     is_meal=True, estimated_cost_usd=30.0)])
            for i in range(n)]


def test_the_estimate_splits_each_room_among_the_people_in_it(db):
    _with_members(db, "b", "c")  # owner+b share a room, c alone
    trip = _trip(db)
    lodging = lodging_for(None, 4, 3, 2, room_stay_usd=600)
    summary = summarize(_days(), TransportCost(kind="flight", usd=500), 1000, 10, lodging=lodging, travelers=3,
                        rooms=2)
    est = trip_costs.estimate(trip, summary)
    lines = {l.key: l for l in est.lines}
    assert lines["lodging"].group_usd == 1200 and not lines["lodging"].estimated
    assert lines["flights"].group_usd == 1500 and lines["food"].per_person_usd == 150
    shares = {m.user_id: m for m in est.members}
    # Everything else per traveler: $500 flight + $100 tickets + $150 food + $50 getting around = $800.
    assert shares["owner"].lodging_usd == 300 and shares["owner"].share_usd == 1100
    assert shares["c"].lodging_usd == 600 and shares["c"].share_usd == 1400  # alone in a room
    assert est.group_usd == pytest.approx(sum(m.share_usd for m in est.members))
    assert est.group_budget_usd == 3000 and est.status == "over"
    assert [r.per_member_usd for r in est.rooms] == [300, 600]


def test_no_plan_yet_still_lists_the_rooms(db):
    _with_members(db, "b")
    est = trip_costs.estimate(_trip(db), None)
    assert est.status == "no_plan" and [r.member_ids for r in est.rooms] == [["owner", "b"]]


# --- Through the API ---

def _priced_plan(db: FakeDb, budget: float = 3000.0) -> None:
    for day in _days():
        db.store[f"trips/t1/days/{day.date.isoformat()}"] = day.model_dump(by_alias=True, mode="json")
    stored = summarize(_days(), TransportCost(kind="flight", usd=500), budget, 10,
                       lodging=lodging_for(100, 4, 1, 1), travelers=1, rooms=1)
    db.store["trips/t1/generation/latest"] = {
        "status": "complete", "transitPerDayUsd": 10.0,
        "budget": stored.model_copy(update={"lodging_per_night_usd": 100}).model_dump(by_alias=True, mode="json")}


def test_members_see_the_groups_estimate_and_their_share(db):
    _with_members(db, "b", "c")
    _priced_plan(db)
    res = _client(db, "c").get("/trips/t1/cost-estimate")
    assert res.status_code == 200, res.text
    est = res.json()
    assert est["travelers"] == 3 and len(est["rooms"]) == 2
    # $100 a night estimated, 4 nights, 2 rooms: $800 for the group.
    assert next(l for l in est["lines"] if l["key"] == "lodging")["groupUsd"] == 800
    alone = next(m for m in est["members"] if m["userId"] == "c")
    assert alone["lodgingUsd"] == 400


def test_someone_not_on_the_trip_cant_see_its_costs(db):
    _priced_plan(db)
    res = _client(db, "stranger").get("/trips/t1/cost-estimate")
    assert res.status_code in (403, 404)


def test_an_editor_arranges_the_rooms_and_the_split_follows(db, monkeypatch):
    _with_members(db, "b", "c")
    _priced_plan(db)
    jobs: list[str] = []
    monkeypatch.setattr(background, "submit", lambda fn, *args, **kw: jobs.append(kw.get("key", "")))
    body = {"rooms": [{"id": "r1", "name": "Big room", "memberIds": ["owner", "b", "c"]}]}
    res = _client(db, "b").put("/trips/t1/rooms?expectedVersion=0", json=body)
    assert res.status_code == 200, res.text
    est = res.json()
    assert est["tripVersion"] == 1 and [r["memberIds"] for r in est["rooms"]] == [["owner", "b", "c"]]
    assert next(l for l in est["lines"] if l["key"] == "lodging")["groupUsd"] == 400  # one room now
    assert db.store["trips/t1"]["rooms"][0]["memberIds"] == ["owner", "b", "c"]
    assert jobs == ["trip-cost:t1"]  # the trip's card total is stored again


def test_rooms_that_leave_someone_out_are_refused(db):
    _with_members(db, "b")
    res = _client(db, "owner").put("/trips/t1/rooms?expectedVersion=0",
                                   json={"rooms": [{"id": "r1", "memberIds": ["owner"]}]})
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_ROOMS"


def test_a_viewer_cant_arrange_the_rooms(db):
    db.store["trips/t1"]["tripMembers"]["friend"]["role"] = "viewer"
    res = _client(db, "friend").put("/trips/t1/rooms?expectedVersion=0",
                                    json={"rooms": [{"id": "r1", "memberIds": ["owner", "friend"]}]})
    assert res.status_code == 403


def test_the_trips_total_is_stored_again_after_its_hotel_changes(db):
    _with_members(db, "b")
    _priced_plan(db)
    db.store["trips/t1"]["hotelOptions"] = {"hasHotels": True, "hotel": _hotel(600), "options": [_hotel(600)]}
    db.store["trips/t1"]["costUsd"] = 1.0
    trip_costs.refresh_cost_usd(db, "t1")
    # $500 flight + $100 tickets + $150 food + $50 transit + half of the $600 room.
    assert db.store["trips/t1"]["costUsd"] == 500 + 100 + 150 + 50 + 300
