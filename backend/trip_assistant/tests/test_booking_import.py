"""Reading a booking confirmation for import (Sprint 3 Story 8): the assistant's file reading with a booking prompt,
pasted email text, each place matched to a real one, and the route's roles and errors. Nothing is saved.

Kept beside the assistant's tests for their harness (the real app, the model scripted)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from app.main import app
from app.routers.bookings import get_trip_place_search
from app.schemas.bookings import BookingVenue, FoundBooking
from app.config import get_settings
from app.services import booking_import as service
from app.services.booking_import import _bookings, locate, match
from recommendation_system.schemas.common import LatLngOut
from recommendation_system.schemas.must_visit import MustVisitOption
from trip_assistant.llm.types import LLMBusy
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import EDITOR, OUTSIDER, TRIP_ID, VIEWER, Harness
from trip_assistant.tests.test_attachments import make_pdf, make_png

URL = f"/trips/{TRIP_ID}/bookings/read"

DINNER = {
    "type": "restaurant", "title": "Dinner at Le Comptoir", "date": "2026-11-03", "start": "19:30", "end": "21:15",
    "confirmation_number": "LCR-48213", "place": "Le Comptoir du Relais",
    "address": "9 Carrefour de l'Odeon, 75006 Paris", "notes": "Table for 2",
}


def option(name: str, address: str, place_id: str = "osm_1") -> MustVisitOption:
    return MustVisitOption(place_id=place_id, name=name, address=address, location=LatLngOut(lat=48.85, lng=2.34),
                           hint="In Paris")


COMPTOIR = option("Le Comptoir du Relais", "9 Carrefour de l'Odéon, Paris", "osm_comptoir")


def as_answer(*bookings: dict[str, object]) -> str:
    import json
    return json.dumps({"bookings": list(bookings)})


@pytest.fixture
def searches(harness: Harness) -> list[str]:
    """The place searches the route made; each finds Le Comptoir du Relais."""
    made: list[str] = []

    async def search(trip: object, query: str) -> Sequence[MustVisitOption]:
        made.append(query)
        return [COMPTOIR]

    app.dependency_overrides[get_trip_place_search] = lambda: search
    return made


# ---- what's read ----


def test_reads_each_field_the_review_shows() -> None:
    [booking] = _bookings(as_answer(DINNER), fx.trip())
    assert booking.type == "restaurant"
    assert booking.title == "Dinner at Le Comptoir"
    assert str(booking.date) == "2026-11-03"
    assert (booking.start_time, booking.end_time) == ("19:30", "21:15")
    assert booking.confirmation_number == "LCR-48213"
    assert booking.venue == BookingVenue(name="Le Comptoir du Relais", address="9 Carrefour de l'Odeon, 75006 Paris")
    assert booking.notes == "Table for 2"


def test_a_bad_field_is_dropped_not_guessed() -> None:
    [booking] = _bookings(as_answer({**DINNER, "date": "Tuesday", "start": "7.30pm", "type": "concert",
                                     "confirmation_number": "See https://example.com/booking"}), fx.trip())
    assert booking.date is None and booking.start_time is None
    assert booking.type is None  # not one of the four: the traveler picks it
    assert booking.confirmation_number is None
    assert booking.title == "Dinner at Le Comptoir"


def test_entries_without_a_title_are_skipped() -> None:
    assert _bookings(as_answer({**DINNER, "title": ""}, DINNER), fx.trip())[0].title == "Dinner at Le Comptoir"
    assert _bookings('{"bookings": "none"}', fx.trip()) == []
    assert _bookings("not json", fx.trip()) == []


def test_an_end_date_on_the_same_day_is_left_out() -> None:
    [booking] = _bookings(as_answer({**DINNER, "end_date": "2026-11-03"}), fx.trip())
    assert booking.end_date is None


def test_a_flight_on_the_first_day_is_at_the_airport_it_lands_at() -> None:
    flight = {"type": "flight", "title": "AF 7 New York to Paris", "date": "2026-11-02", "start": "07:10",
              "end": "09:05", "from_airport": "JFK", "to_airport": "cdg", "confirmation_number": "QX7Z2P"}
    [booking] = _bookings(as_answer(flight), fx.trip())
    assert booking.venue is not None and booking.venue.name == "Charles de Gaulle Airport (CDG)"
    assert booking.venue.lat == pytest.approx(49.0097)
    assert booking.notes == "JFK to CDG"


def test_a_later_flight_is_at_the_airport_it_leaves_from() -> None:
    flight = {"type": "flight", "title": "AF 22 Paris to New York", "date": "2026-11-04", "start": "13:20",
              "end": "15:45", "from_airport": "CDG", "to_airport": "JFK", "notes": "Seat 32A"}
    [booking] = _bookings(as_answer(flight), fx.trip())
    assert booking.venue is not None and booking.venue.name == "Charles de Gaulle Airport (CDG)"
    assert booking.notes == "CDG to JFK. Seat 32A"


def test_an_unknown_airport_is_named_for_the_traveler_to_find() -> None:
    flight = {"type": "flight", "title": "Flight", "date": "2026-11-04", "from_airport": "ZZQ"}
    [booking] = _bookings(as_answer(flight), fx.trip())
    assert booking.venue == BookingVenue(name="ZZQ Airport")


# ---- matching the place ----


def test_the_place_at_the_booked_address_wins_over_a_name_match() -> None:
    same_name = option("Le Comptoir du Relais", "12 Rue de Rivoli, Paris", "osm_other")
    venue = BookingVenue(name="Le Comptoir du Relais", address="9 Carrefour de l'Odeon, 75006 Paris")
    assert match(venue, [same_name, COMPTOIR]) == COMPTOIR


def test_a_single_exact_name_is_matched_when_no_address_rules_it_out() -> None:
    assert match(BookingVenue(name="le comptoir du relais"), [COMPTOIR]) == COMPTOIR
    elsewhere = BookingVenue(name="Le Comptoir du Relais", address="40 Rue Saint-Honoré, Paris")
    assert match(elsewhere, [COMPTOIR]) is None


def test_two_places_with_the_name_and_no_address_are_left_to_the_traveler() -> None:
    twin = option("Le Comptoir du Relais", "1 Rue de Buci, Paris", "osm_twin")
    assert match(BookingVenue(name="Le Comptoir du Relais"), [COMPTOIR, twin]) is None


def test_locate_fills_coordinates_and_keeps_going_when_a_search_fails() -> None:
    bookings = [FoundBooking(title="A", venue=BookingVenue(name="Broken")),
                FoundBooking(title="B", venue=BookingVenue(name="Le Comptoir du Relais"))]

    async def find(query: str) -> Sequence[MustVisitOption]:
        if query == "Broken":
            raise RuntimeError("search down")
        return [COMPTOIR]

    located = asyncio.run(locate(bookings, find))
    assert located[0].venue == BookingVenue(name="Broken")
    assert located[1].venue is not None and located[1].venue.place_id == "osm_comptoir"


# ---- the route ----


def test_pasted_email_is_read_with_the_booking_prompt(harness: Harness, searches: list[str]) -> None:
    harness.as_user(EDITOR)
    harness.reader.answers = [{"bookings": [DINNER]}]
    response = harness.client.post(URL, json={"text": "Your table at Le Comptoir du Relais, Tue 3 Nov 7:30pm"})
    assert response.status_code == 200, response.text

    [booking] = response.json()["bookings"]
    assert booking["confirmationNumber"] == "LCR-48213"
    assert booking["venue"] == {"name": "Le Comptoir du Relais", "address": "9 Carrefour de l'Odéon, Paris",
                                "lat": 48.85, "lng": 2.34, "placeId": "osm_comptoir"}
    [call] = harness.reader.calls
    assert "confirmation_number" in call.system and "The confirmation email:" in call.text
    assert "2026-11-02 to 2026-11-04" in call.text  # the trip's dates, for a date without a year
    assert searches == ["Le Comptoir du Relais"]


def test_a_pdf_is_read_from_its_text(harness: Harness, searches: list[str]) -> None:
    harness.reader.answers = [{"bookings": [DINNER]}]
    pdf = make_pdf(["Reservation confirmed: Le Comptoir du Relais", "Tuesday 3 November 19:30, table for 2"])
    response = harness.client.post(URL, files={"file": ("booking.pdf", pdf, "application/pdf")})
    assert response.status_code == 200, response.text
    assert response.json()["bookings"][0]["title"] == "Dinner at Le Comptoir"
    assert "Le Comptoir du Relais" in harness.reader.calls[0].text


def test_a_screenshot_is_read_as_an_image(harness: Harness, searches: list[str]) -> None:
    harness.reader.answers = [{"bookings": [DINNER]}]
    response = harness.client.post(URL, files={"file": ("shot.png", make_png(), "image/png")})
    assert response.status_code == 200, response.text
    assert harness.reader.calls[0].image_data_url is not None


def test_nothing_found_is_an_empty_list(harness: Harness, searches: list[str]) -> None:
    harness.reader.answers = [{"bookings": []}]
    response = harness.client.post(URL, json={"text": "Thanks for subscribing to our newsletter"})
    assert response.status_code == 200
    assert response.json() == {"bookings": [], "note": None}


@pytest.mark.parametrize("uid", [VIEWER, OUTSIDER])
def test_only_owners_and_editors_can_import(harness: Harness, searches: list[str], uid: str) -> None:
    harness.as_user(uid)
    response = harness.client.post(URL, json={"text": "Your table at Le Comptoir"})
    assert response.status_code in (403, 404)
    assert harness.reader.calls == []


def test_a_file_that_isnt_a_confirmation_is_refused(harness: Harness, searches: list[str]) -> None:
    response = harness.client.post(URL, files={"file": ("notes.pdf", b"just some text", "application/pdf")})
    assert response.status_code == 415
    calendar = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
    response = harness.client.post(URL, files={"file": ("event.ics", calendar, "text/calendar")})
    assert response.status_code == 415
    assert "PDF or a screenshot" in response.json()["error"]["message"]
    assert harness.reader.calls == []


def test_a_damaged_pdf_is_unreadable(harness: Harness, searches: list[str]) -> None:
    response = harness.client.post(URL, files={"file": ("broken.pdf", b"%PDF-1.4\nnot really", "application/pdf")})
    assert response.status_code == 422
    assert harness.reader.calls == []


def test_a_busy_model_is_a_retryable_error(harness: Harness, searches: list[str]) -> None:
    harness.reader.answers = [LLMBusy(), LLMBusy()]  # the fallback model too
    response = harness.client.post(URL, json={"text": "Your table at Le Comptoir"})
    assert response.status_code == 503
    assert "try again" in response.json()["error"]["message"].lower()


def test_text_is_read_on_the_fallback_model_when_the_extract_model_is_limited(
    harness: Harness, searches: list[str],
) -> None:
    harness.reader.answers = [LLMBusy(12), {"bookings": [DINNER]}]
    response = harness.client.post(URL, json={"text": "Your table at Le Comptoir du Relais, Tue 3 Nov 7:30pm"})
    assert response.status_code == 200, response.text
    assert response.json()["bookings"][0]["confirmationNumber"] == "LCR-48213"
    first, second = harness.reader.calls
    settings = get_settings()
    assert (first.model, second.model) == (settings.groq_extract_model, settings.groq_fallback_model)
    assert second.max_tokens == service.FALLBACK_MAX_TOKENS and second.text == first.text


def test_a_screenshot_waits_for_the_extract_model_and_says_how_long(harness: Harness, searches: list[str]) -> None:
    harness.reader.answers = [LLMBusy(17.3)]
    response = harness.client.post(URL, files={"file": ("shot.png", make_png(), "image/png")})
    assert response.status_code == 503
    assert response.json()["error"]["message"] == (
        "Too many confirmations were read in the last minute. Try again in about 15 seconds.")
    assert len(harness.reader.calls) == 1  # no other model reads images


@pytest.mark.parametrize(("wait", "says"), [(None, service.BUSY), (2, "about 5 seconds"), (58, "a minute"),
                                            (90, "a minute")])
def test_the_wait_is_rounded_for_people(wait: object, says: str) -> None:
    assert says in service._busy(LLMBusy(wait))  # type: ignore[arg-type]


def test_empty_text_is_refused(harness: Harness, searches: list[str]) -> None:
    assert harness.client.post(URL, json={"text": "   "}).status_code == 422
    assert harness.client.post(URL, content=b"not json", headers={"content-type": "text/plain"}).status_code == 422
    assert harness.reader.calls == []


# ---- saving and removing: who may (the saving itself is in app/tests/test_bookings.py, on the emulator) ----

SAVE = {"type": "restaurant", "title": "Dinner at Le Comptoir", "date": "2026-11-03", "startTime": "19:30",
        "endTime": "21:00", "confirmationNumber": "LCR-48213",
        "venue": {"name": "Le Comptoir du Relais", "lat": 48.85, "lng": 2.34}}


@pytest.fixture
def saved(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stands in for the Firestore writes: records each save and remove that got past the route's checks."""
    from app.schemas.pinned_items import PinnedItem, PinnedItemAdded, PinnedItemRemoved
    from app.services import bookings

    calls: list[str] = []

    def save(db: object, trip_id: str, body: object, **_: object) -> PinnedItemAdded:
        calls.append("save")
        item = PinnedItem(id="p1", title="Dinner", date="2026-11-03", start_time="19:30", end_time="21:00",
                          venue={"name": "Le Comptoir du Relais", "lat": 48.85, "lng": 2.34}, kind="booking",
                          added_by="u1", added_at="2026-11-01T00:00:00Z")
        return PinnedItemAdded(item=item, version=2)

    def remove(db: object, trip_id: str, item_id: str, **_: object) -> PinnedItemRemoved:
        calls.append(f"remove {item_id}")
        return PinnedItemRemoved(version=3)

    monkeypatch.setattr(bookings, "save_booking", save)
    monkeypatch.setattr(bookings, "remove_booking", remove)
    return calls


def test_owners_and_editors_can_save_and_remove(harness: Harness, saved: list[str]) -> None:
    harness.as_user(EDITOR)
    response = harness.client.post(f"/trips/{TRIP_ID}/bookings?expectedVersion=1", json=SAVE)
    assert response.status_code == 201, response.text
    assert response.json()["item"]["kind"] == "booking"
    assert harness.client.delete(f"/trips/{TRIP_ID}/bookings/p1?expectedVersion=2").status_code == 200
    assert saved == ["save", "remove p1"]


@pytest.mark.parametrize("uid", [VIEWER, OUTSIDER])
def test_viewers_and_outsiders_cant_save_or_remove(harness: Harness, saved: list[str], uid: str) -> None:
    harness.as_user(uid)
    assert harness.client.post(f"/trips/{TRIP_ID}/bookings?expectedVersion=1", json=SAVE).status_code in (403, 404)
    assert harness.client.delete(f"/trips/{TRIP_ID}/bookings/p1?expectedVersion=1").status_code in (403, 404)
    assert saved == []


def test_saving_and_removing_need_the_version_the_page_saw(harness: Harness, saved: list[str]) -> None:
    assert harness.client.post(f"/trips/{TRIP_ID}/bookings", json=SAVE).status_code == 400
    assert harness.client.delete(f"/trips/{TRIP_ID}/bookings/p1").status_code == 400
    assert saved == []


def test_a_booking_without_a_located_place_is_refused(harness: Harness, saved: list[str]) -> None:
    unlocated = {**SAVE, "venue": {"name": "Le Comptoir du Relais"}}
    assert harness.client.post(f"/trips/{TRIP_ID}/bookings?expectedVersion=1", json=unlocated).status_code == 422
    assert saved == []
