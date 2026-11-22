"""Saving and removing imported bookings (Sprint 3 Story 8): each booking's slot in its day, what it's saved as, and
end to end on the Firestore emulator through the real routes (the plan from the recommender with its fake places
client, as in test_pinned_items). The routes' roles without the emulator are in trip_assistant's
test_booking_import."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

import pytest

from app.errors import AlreadyPinned, PinnedInvalidTime
from app.schemas.bookings import BookingCreate
from app.schemas.pinned_items import PinnedItem, PinnedItemAdded, PinnedItemCreate
from app.services import bookings, pinned_items
from app.services.pinned_items import _made_way, restore_made_way
from app.tests.test_collab_editing import Collab
from app.tests.test_pinned_items import day_doc, everything, plain_stop, trip_doc
from recommendation_system.config import get_recommender_config
from recommendation_system.storage import repository as plan_repo
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.pinned import FixedBlock, minutes, place_pinned
from recommendation_system.schemas import Activity, Day, LatLngOut

PLACE = {"name": "Le Comptoir du Relais", "address": "9 Carrefour de l'Odéon, Paris", "lat": 41.3876,
         "lng": 2.1753, "placeId": "osm_comptoir"}


def booking(**fields: Any) -> BookingCreate:
    body: dict[str, Any] = {"type": "restaurant", "title": "Dinner at Le Comptoir", "date": "2026-11-03",
                            "startTime": "19:30", "endTime": "21:00", "confirmationNumber": "LCR-48213",
                            "venue": PLACE, "notes": "Table for 2", **fields}
    return BookingCreate.model_validate(body)


# ---- each booking's slot ----


def test_a_restaurant_or_tour_is_its_booked_times() -> None:
    assert bookings.slot(booking()) == ("19:30", "21:00", [])
    assert bookings.slot(booking(type="tour", startTime="9:00", endTime="11:30")) == ("09:00", "11:30", [])


def test_a_same_day_flight_is_departure_to_arrival() -> None:
    assert bookings.slot(booking(type="flight", startTime="07:10", endTime="09:05")) == ("07:10", "09:05", [])


def test_an_overnight_flight_fills_its_departure_day_and_says_when_it_lands() -> None:
    start, end, notes = bookings.slot(booking(type="flight", title="AF 22", startTime="22:40", endDate="2026-11-04",
                                              endTime="06:15"))
    assert (start, end) == ("22:40", "23:59")
    assert notes == ["AF 22 lands on Wed Nov 4 at 06:15: only its departure day is planned around it."]


def test_a_hotel_is_its_check_in_not_the_whole_evening() -> None:
    hotel = booking(type="hotel", title="Hôtel Odéon", startTime="15:00", endDate="2026-11-05", endTime="11:00")
    assert bookings.slot(hotel) == ("15:00", "15:30", [])
    assert bookings.slot(booking(type="hotel", startTime="23:45", endTime=None)) == ("23:45", "23:59", [])


@pytest.mark.parametrize(("fields", "says"), [
    ({"startTime": None}, "Give the start time"),
    ({"startTime": "7.30pm"}, "Give the start time"),
    ({"endTime": None}, "Give the end time"),
    ({"endTime": "19:00"}, "ends at 19:00, before it starts at 19:30"),
    ({"endDate": "2026-11-04"}, "A restaurant booking starts and ends on the same day"),
    ({"type": "flight", "endDate": "2026-11-02"}, "The arrival date is before the departure date"),
    ({"type": "hotel", "startTime": None}, "Give the check-in time"),
])
def test_times_that_cant_be_a_slot_are_refused(fields: dict[str, Any], says: str) -> None:
    with pytest.raises(PinnedInvalidTime, match=says):
        bookings.slot(booking(**fields))


# ---- what it's saved as ----


class _Recorder:
    """Stands in for add_pinned_item: records what it was asked to pin."""

    def __init__(self, error: Optional[Exception] = None) -> None:
        self.created: list[PinnedItemCreate] = []
        self.error = error

    def __call__(self, db: object, trip_id: str, body: PinnedItemCreate, **_: object) -> PinnedItemAdded:
        self.created.append(body)
        if self.error:
            raise self.error
        item = PinnedItem(id="p1", added_by="u1", added_at="2026-11-01T00:00:00Z", **body.model_dump())
        return PinnedItemAdded(item=item, version=2, warnings=["Moved lunch to 12:30."])


def _save(monkeypatch: pytest.MonkeyPatch, body: BookingCreate, recorder: _Recorder) -> PinnedItemAdded:
    monkeypatch.setattr(bookings.pinned_items, "add_pinned_item", recorder)
    return bookings.save_booking(object(), "trip-1", body, caller_uid="u1", expected_version=1,  # type: ignore[arg-type]
                                 config=get_recommender_config())


def test_a_booking_is_pinned_as_a_booking_with_its_details(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    _save(monkeypatch, booking(), recorder)
    [item] = recorder.created
    assert item.kind == "booking"
    assert (item.date, item.start_time, item.end_time) == (date(2026, 11, 3), "19:30", "21:00")
    assert item.venue.model_dump() == {"name": PLACE["name"], "lat": PLACE["lat"], "lng": PLACE["lng"],
                                       "place_id": "osm_comptoir"}
    assert item.booking is not None
    assert item.booking.model_dump() == {"type": "restaurant", "confirmation_number": "LCR-48213",
                                         "address": PLACE["address"], "notes": "Table for 2", "end_date": None,
                                         "end_time": "21:00", "flight": None}
    assert item.source_ref is not None and item.source_ref.provider == "booking"


def test_a_round_trips_two_flights_on_one_number_are_two_bookings(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    _save(monkeypatch, booking(type="flight", date="2026-11-02", startTime="07:10", endTime="09:05"), recorder)
    _save(monkeypatch, booking(type="flight", date="2026-11-04", startTime="13:20", endTime="15:45"), recorder)
    first, second = (c.source_ref for c in recorder.created)
    assert first is not None and second is not None and first.id != second.id


def test_without_a_confirmation_number_there_is_nothing_to_dedupe_by(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    _save(monkeypatch, booking(confirmationNumber=None), recorder)
    assert recorder.created[0].source_ref is None


def test_saving_one_twice_says_it_is_already_in_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(AlreadyPinned, match="This booking is already in your plan."):
        _save(monkeypatch, booking(), _Recorder(AlreadyPinned()))


def test_an_overnight_flights_note_comes_before_what_moved(monkeypatch: pytest.MonkeyPatch) -> None:
    added = _save(monkeypatch, booking(type="flight", title="AF 22", startTime="22:40", endDate="2026-11-04",
                                       endTime="06:15"), _Recorder())
    assert added.warnings == ["AF 22 lands on Wed Nov 4 at 06:15: only its departure day is planned around it.",
                              "Moved lunch to 12:30."]


# ---- removing one puts back what it made way for (restore_made_way) ----

DAY = date(2026, 11, 3)


def _stop(place_id: Optional[str], name: str, start: str, end: str, *, meal: bool = False,
          at: tuple[float, float] = (48.86, 2.34)) -> Activity:
    return Activity(place_id=place_id, name=name, category="restaurant" if meal else "museum", start_time=start,
                    end_time=end, is_meal=meal, location=LatLngOut(lat=at[0], lng=at[1]))


def _plan_day(*activities: Activity, pillar: Optional[str] = None) -> Day:
    return Day(date=DAY, day_index=1, kind="explore", stop_name="Paris", activities=list(activities),
               pillar_place_id=pillar, pillar_name="Musée d'Orsay" if pillar else None)


ORSAY = _stop("p_orsay", "Musée d'Orsay", "09:30", "12:00")
LUNCH = _stop("p_lunch", "Lunch at Chez Janou", "12:30", "13:30", meal=True)
RODIN = _stop("p_rodin", "Musée Rodin", "14:00", "16:00")
DINNER = _stop("p_dinner", "Dinner at Septime", "19:00", "20:30", meal=True)


def _booked(day: Day, start: str, end: str) -> tuple[Day, PinnedItem]:
    """`day` with a booking pinned from start to end, and the booking as saved (what it made way for)."""
    block = FixedBlock(pinned_id="b1", title="Seine cruise", day=DAY, start=minutes(start), end=minutes(end),
                       location=LatLng(48.858, 2.294), venue_name="Bateaux Parisiens")
    placement = place_pinned(day, block, get_recommender_config())
    item = PinnedItem(id="b1", title="Seine cruise", date=DAY, start_time=start, end_time=end, kind="booking",
                      venue={"name": "Bateaux Parisiens", "lat": 48.858, "lng": 2.294}, added_by="u1",
                      added_at="2026-11-01T00:00:00Z", made_way=[_made_way(day, d) for d in placement.displaced])
    return placement.day, item


def _unbooked(day: Day) -> Day:
    return day.model_copy(update={"activities": [a for a in day.activities if a.pinned_id != "b1"]})


def _times(day: Day) -> list[tuple[Optional[str], str, str]]:
    return [(a.place_id, a.start_time, a.end_time) for a in day.activities]


def test_removing_a_booking_gives_the_day_back_as_it_was() -> None:
    before = _plan_day(ORSAY, LUNCH, RODIN, DINNER, pillar="p_orsay")
    booked_day, item = _booked(before, "11:00", "14:30")  # over Orsay's end, lunch and Rodin's start
    assert [(e.activity.place_id, e.reason, e.was_pillar) for e in item.made_way] == [
        ("p_orsay", "suggested", True), ("p_rodin", "suggested", False), ("p_lunch", "meal_dropped", False)]
    assert booked_day.pillar_place_id is None  # Orsay made way

    days, restored, scheduled = restore_made_way(item, {DAY: _unbooked(booked_day)}, {}, get_recommender_config())
    [day] = days
    assert _times(day) == _times(before)
    assert day.pillar_place_id == "p_orsay"
    assert all(r.restored for r in restored)
    assert scheduled == {"p_orsay": DAY, "p_rodin": DAY, "p_lunch": DAY}


def test_a_moved_meal_goes_back_to_its_time() -> None:
    before = _plan_day(ORSAY, LUNCH)
    booked_day, item = _booked(before, "12:15", "13:45")  # lunch only: it moves to after the cruise
    [moved] = item.made_way
    assert (moved.reason, moved.moved_start, moved.moved_end) == ("meal_moved", "13:45", "14:45")
    days, restored, scheduled = restore_made_way(item, {DAY: _unbooked(booked_day)}, {}, get_recommender_config())
    assert _times(days[0]) == _times(before)
    assert restored[0].restored and scheduled == {}  # a moved meal never left the plan


def test_a_stop_whose_time_is_taken_now_stays_in_the_suggestions() -> None:
    booked_day, item = _booked(_plan_day(ORSAY, RODIN), "14:00", "16:00")
    later = _unbooked(booked_day)
    later = later.model_copy(update={"activities": [*later.activities, _stop("p_picasso", "Musée Picasso",
                                                                              "15:00", "16:30")]})
    days, [rodin], scheduled = restore_made_way(item, {DAY: later}, {}, get_recommender_config())
    assert days == [] and scheduled == {}
    assert not rodin.restored and rodin.why_not == "Its time (14:00) is taken now."


def test_a_stop_added_elsewhere_since_or_excluded_since_isnt_put_back() -> None:
    booked_day, item = _booked(_plan_day(ORSAY, RODIN), "14:00", "16:00")
    other = Day(date=date(2026, 11, 4), day_index=2, kind="explore", stop_name="Paris",
                activities=[_stop("p_rodin", "Musée Rodin", "10:00", "12:00")])
    _, [rodin], _ = restore_made_way(item, {DAY: _unbooked(booked_day), other.date: other}, {},
                                     get_recommender_config())
    assert rodin.why_not == "It's already in the plan."
    _, [rodin], _ = restore_made_way(item, {DAY: _unbooked(booked_day)}, {"p_rodin": "excluded"},
                                     get_recommender_config())
    assert rodin.why_not == "It isn't offered anymore."


def test_travel_times_are_worked_out_again_for_the_restored_day() -> None:
    far = _stop("p_far", "Basilique de Saint-Denis", "14:00", "16:00", at=(48.9356, 2.3594))
    booked_day, item = _booked(_plan_day(ORSAY, far), "14:00", "16:00")
    [day], _, _ = restore_made_way(item, {DAY: _unbooked(booked_day)}, {}, get_recommender_config())
    assert day.activities[1].place_id == "p_far" and day.activities[1].travel_minutes_from_previous > 0


# ---- end to end on the emulator ----


@pytest.fixture
def collab(emulator_db, api, unique_uid) -> Collab:
    return Collab(emulator_db, api, unique_uid[-8:])


def url(c: Collab, item_id: Optional[str] = None, version: Optional[int] = None) -> str:
    v = c.version if version is None else version
    return f"/trips/{c.trip_id}/bookings" + (f"/{item_id}" if item_id else "") + f"?expectedVersion={v}"


def body(day: str, start: str, end: str, **fields: Any) -> dict[str, Any]:
    return {"type": "tour", "title": "Sagrada Família tour", "date": day, "startTime": start, "endTime": end,
            "confirmationNumber": "SF-2291", "venue": PLACE, **fields}


def test_saving_a_booking_puts_it_in_its_day_and_moves_what_it_overlaps(collab):
    day = collab.days()[0]["date"]
    target = plain_stop(collab, day)
    before = collab.version
    res = collab.as_(collab.editor).post(url(collab), json=body(day, target["startTime"], target["endTime"]))
    assert res.status_code == 201, res.text
    added = res.json()
    assert added["version"] == before + 1 == collab.version
    assert added["item"]["kind"] == "booking"
    assert added["item"]["booking"]["confirmationNumber"] == "SF-2291"
    assert any(d["placeId"] == target["placeId"] and d["reason"] == "suggested" for d in added["displaced"])

    stop = next(a for a in day_doc(collab, day)["activities"] if a["source"] == "pinned")
    assert stop["pinnedId"] == added["item"]["id"]
    assert (stop["startTime"], stop["endTime"]) == (target["startTime"], target["endTime"])
    assert stop["address"] == PLACE["address"]
    assert trip_doc(collab)["pinnedItems"][0]["booking"]["type"] == "tour"


def test_a_booking_outside_the_trip_saves_nothing(collab):
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab), json=body("2030-01-01", "10:00", "12:00"))
    assert res.status_code == 422 and res.json()["error"]["code"] == "outside_trip_dates"
    assert everything(collab) == before


def test_the_same_booking_twice_is_refused(collab):
    day = collab.days()[0]["date"]
    assert collab.as_(collab.owner).post(url(collab), json=body(day, "21:00", "22:00")).status_code == 201
    res = collab.as_(collab.owner).post(url(collab), json=body(day, "21:00", "22:00"))
    assert res.status_code == 400 and res.json()["error"]["message"] == "This booking is already in your plan."


def test_removing_a_booking_puts_back_what_it_made_way_for(collab):
    day = collab.days()[0]["date"]
    target = plain_stop(collab, day)
    saved = collab.as_(collab.editor).post(url(collab), json=body(day, target["startTime"], target["endTime"]))
    assert saved.status_code == 201, saved.text
    assert saved.json()["item"]["madeWay"]  # what it displaced is kept on it

    res = collab.as_(collab.editor).delete(url(collab, saved.json()["item"]["id"]))
    assert res.status_code == 200, res.text
    removed = res.json()
    assert removed["version"] == collab.version
    assert any(r["placeId"] == target["placeId"] and r["restored"] for r in removed["restored"])
    assert not trip_doc(collab).get("pinnedItems")

    activities = day_doc(collab, day)["activities"]
    assert all(a["source"] != "pinned" for a in activities)
    back = next(a for a in activities if a["placeId"] == target["placeId"])
    assert (back["startTime"], back["endTime"]) == (target["startTime"], target["endTime"])
    status = next(r.status for r in plan_repo.load_recommendations(collab.db, collab.trip_id)
                  if r.place_id == target["placeId"])
    assert status == "scheduled"


def test_after_the_plan_is_made_again_removing_a_booking_puts_nothing_back(collab, monkeypatch):
    day = collab.days()[0]["date"]
    target = plain_stop(collab, day)
    item_id = collab.as_(collab.editor).post(url(collab), json=body(day, target["startTime"], target["endTime"])
                                             ).json()["item"]["id"]
    monkeypatch.setattr(plan_repo, "generated_at", lambda *args, **kwargs: "2026-12-01T00:00:00+00:00")
    removed = collab.as_(collab.editor).delete(url(collab, item_id)).json()
    assert removed["restored"] and not any(r["restored"] for r in removed["restored"])
    assert removed["restored"][0]["whyNot"].startswith("The plan was made again")
    assert all(a["placeId"] != target["placeId"] for a in day_doc(collab, day)["activities"])


def test_the_bookings_route_doesnt_remove_a_pinned_event(collab):
    day = collab.days()[0]["date"]
    event = {"title": "Concert", "date": day, "startTime": "21:00", "endTime": "22:30", "venue": PLACE}
    event_id = collab.as_(collab.owner).post(f"/trips/{collab.trip_id}/pinned-items?expectedVersion={collab.version}",
                                             json=event).json()["item"]["id"]
    res = collab.as_(collab.owner).delete(url(collab, event_id))
    assert res.status_code == 404 and res.json()["error"]["code"] == "pinned_item_not_found"
    assert len(trip_doc(collab)["pinnedItems"]) == 1


def test_someone_outside_the_trip_cant_save_or_remove(collab):
    day = collab.days()[0]["date"]
    assert collab.as_(collab.stranger).post(url(collab), json=body(day, "21:00", "22:00")).status_code in (403, 404)
    item_id = collab.as_(collab.owner).post(url(collab), json=body(day, "21:00", "22:00")).json()["item"]["id"]
    assert collab.as_(collab.stranger).delete(url(collab, item_id)).status_code in (403, 404)
    assert len(trip_doc(collab)["pinnedItems"]) == 1


def test_a_stale_version_saves_nothing(collab):
    day = collab.days()[0]["date"]
    before = everything(collab)
    res = collab.as_(collab.editor).post(url(collab, version=collab.version - 1), json=body(day, "21:00", "22:00"))
    assert res.status_code == 409 and res.json()["error"]["code"] == "trip_conflict"
    assert everything(collab) == before


def test_a_flight_landing_on_the_first_day_is_the_trips_flight_until_removed(collab):
    first = collab.days()[0]["date"]
    suggested = {"hasFlight": True, "provider": "duffel", "picked": False, "options": [],
                 "flight": {"id": "JFK_BCN_UA1", "originAirport": {"iata": "JFK", "name": "JFK", "latitude": 40.64,
                                                                   "longitude": -73.78},
                            "destinationAirport": {"iata": "BCN", "name": "El Prat", "latitude": 41.29,
                                                   "longitude": 2.07},
                            "airline": "United", "flightNumber": "UA 1", "durationText": "8h", "stops": 0,
                            "provider": "duffel"}}
    collab.db.collection("trips").document(collab.trip_id).update({"flightRoute": suggested})
    airport = {"name": "Barcelona El Prat Airport (BCN)", "lat": 41.2974, "lng": 2.0833}
    flight = body(first, "07:10", "08:05", type="flight", title="IB 3012 Madrid to Barcelona", venue=airport,
                  confirmationNumber="QX7Z2P",
                  flight={"fromAirport": "MAD", "toAirport": "BCN", "airline": "Iberia", "flightNumber": "IB 3012"})
    saved = collab.as_(collab.editor).post(url(collab), json=flight)
    assert saved.status_code == 201, saved.text
    assert saved.json()["replacedFlight"] and saved.json()["item"]["replacesFlight"]

    shown = collab.as_(collab.editor).get(f"/trips/{collab.trip_id}/flight-route").json()
    assert shown["provider"] == "booking" and shown["flight"]["flightNumber"] == "IB 3012"
    assert shown["flight"]["originAirport"]["iata"] == "MAD"
    assert trip_doc(collab)["suggestedFlightRoute"]["flight"]["id"] == "JFK_BCN_UA1"

    removed = collab.as_(collab.editor).delete(url(collab, saved.json()["item"]["id"]))
    assert removed.status_code == 200 and removed.json()["flightRestored"]
    after = trip_doc(collab)
    assert after["flightRoute"]["flight"]["id"] == "JFK_BCN_UA1" and "suggestedFlightRoute" not in after


# ---- a booked flight clears its day before it lands or after it leaves ----


def _flight_item(day: str, **fields: Any) -> PinnedItem:
    return PinnedItem.model_validate({
        "id": "f1", "title": "SSA 118", "date": day, "startTime": "14:40", "endTime": "15:25",
        "venue": {"name": "LaGuardia Airport (LGA)", "lat": 40.77, "lng": -73.87}, "kind": "booking",
        "booking": {"type": "flight"}, "addedBy": "u1", "addedAt": "2026-11-01T00:00:00Z", **fields})


@pytest.mark.parametrize(("day", "kind", "clears"), [
    ("2026-11-02", "flight", "before"),  # lands on the first day: the trip starts with it
    ("2026-11-05", "flight", "after"),  # leaves on the last
    ("2026-11-03", "flight", None),  # mid-trip: only its own time
    ("2026-11-02", "tour", None),
])
def test_which_flights_clear_their_day(day: str, kind: str, clears: Optional[str]) -> None:
    item = _flight_item(day, booking={"type": kind})
    assert pinned_items.flight_clears(item, date(2026, 11, 2), date(2026, 11, 5)) == clears
    assert pinned_items.block_of(item, date(2026, 11, 2), date(2026, 11, 5)).clears == clears
    assert pinned_items.block_of(item).clears is None  # without the trip's dates


def test_an_arriving_flight_clears_the_morning_and_puts_it_back_when_removed(collab):
    first = collab.days()[0]["date"]
    morning = [a for a in day_doc(collab, first)["activities"] if a["placeId"] and a["endTime"] <= "13:00"]
    assert morning
    airport = {"name": "Barcelona El Prat Airport (BCN)", "lat": 41.2974, "lng": 2.0833}
    flight = body(first, "13:10", "14:05", type="flight", title="IB 3012", venue=airport, confirmationNumber="QX7Z2P")
    saved = collab.as_(collab.editor).post(url(collab), json=flight)
    assert saved.status_code == 201, saved.text
    gone = {d["placeId"] for d in saved.json()["displaced"]}
    assert {a["placeId"] for a in morning if not a["isMeal"]} <= gone

    activities = day_doc(collab, first)["activities"]
    assert activities[0]["source"] == "pinned"
    assert all(a["startTime"] >= "14:50" for a in activities[1:])  # 45 minutes off the plane

    # An event before it lands is refused: the traveler isn't there yet.
    event = {"title": "Concert", "date": first, "startTime": "10:00", "endTime": "11:00", "venue": PLACE}
    refused = collab.as_(collab.owner).post(
        f"/trips/{collab.trip_id}/pinned-items?expectedVersion={collab.version}", json=event)
    assert refused.status_code == 422 and "nothing can go before it" in refused.json()["error"]["message"]

    removed = collab.as_(collab.editor).delete(url(collab, saved.json()["item"]["id"])).json()
    back = {r["placeId"] for r in removed["restored"] if r["restored"]}
    assert {a["placeId"] for a in morning if not a["isMeal"]} <= back
