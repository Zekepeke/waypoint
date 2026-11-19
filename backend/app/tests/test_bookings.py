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
from app.services import bookings
from app.tests.test_collab_editing import Collab
from app.tests.test_pinned_items import day_doc, everything, plain_stop, trip_doc
from recommendation_system.config import get_recommender_config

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
                                         "end_time": "21:00"}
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


def test_removing_a_booking_takes_out_it_and_its_stop(collab):
    day = collab.days()[0]["date"]
    item_id = collab.as_(collab.editor).post(url(collab), json=body(day, "21:00", "22:00")).json()["item"]["id"]
    res = collab.as_(collab.editor).delete(url(collab, item_id))
    assert res.status_code == 200, res.text
    assert res.json()["version"] == collab.version
    assert not trip_doc(collab).get("pinnedItems")
    assert all(a["source"] != "pinned" for a in day_doc(collab, day)["activities"])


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
