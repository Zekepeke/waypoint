"""Book on a trip's flight (POST /trips/{tripId}/flights/{flightId}/booking-link): Ignav's booking-links lookup by the
flight's ignav_id, then by its details, then a Google Flights search, and the endpoint around it."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app import dependencies, rate_limit
from app.firebase import get_db
from app.main import app
from app.schemas.flights import (
    AirportLocation,
    FlightRouteResponse,
    FlightRouteResult,
    FlightSegment,
    SideTripFlights,
    SideTripLeg,
)
from app.schemas.users import UserOut
from app.services.flights import booking_links
from app.services.flights.booking_links import TripFlight, carrier_and_number, choose_link, manual_lookup
from app.services.flights.ignav import IgnavBookingLink, IgnavBookingOption, IgnavClient, parse_booking_options
from app.services.trip_ended import ended_trip_id

ORD = AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.9)
GUA = AirportLocation(iata="GUA", name="La Aurora", latitude=14.58, longitude=-90.53)
MIA = AirportLocation(iata="MIA", name="Miami", latitude=25.79, longitude=-80.29)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    booking_links.clear_cache()


def segment(orig: AirportLocation, dest: AirportLocation, number: str, code: Optional[str], at: str) -> FlightSegment:
    return FlightSegment(origin=orig, destination=dest, airline="Airline", airline_code=code, flight_number=number,
                         departing_at=at, arriving_at=at, duration="2h")


def flight(provider: str = "ignav", fid: str = "5e4fcd2f1dc340649eb19f6ee2afb57a", *,
           segments: Optional[list[FlightSegment]] = None, return_segments: Optional[list[FlightSegment]] = None,
           estimated: bool = False) -> FlightRouteResult:
    segs = segments if segments is not None else [segment(ORD, MIA, "AA 1234", "AA", "2027-02-10T08:00:00"),
                                                  segment(MIA, GUA, "AA 931", "AA", "2027-02-10T13:00:00")]
    return FlightRouteResult(id=fid, origin_airport=ORD, destination_airport=GUA, airline="American Airlines",
                             flight_number="AA 1234", price_usd=510.0, duration_text="7h", stops=len(segs) - 1,
                             segments=segs, return_segments=return_segments or [], provider=provider,
                             estimated=estimated, is_live=not estimated)


def link(url: str, name: str, kind: str = "airline", specificity: Optional[str] = "exact_flight") -> dict[str, Any]:
    out: dict[str, Any] = {"provider_name": name, "provider_type": kind, "url": url}
    if specificity:
        out["specificity"] = specificity
    return out


def answer(*options: tuple[list[str], list[dict[str, Any]]]) -> dict[str, Any]:
    return {"itinerary": {"price": {"amount": 510, "currency": "USD", "status": "verified"}},
            "booking_options": [{"legs": legs, "links": links} for legs, links in options]}


class Ignav:
    """A mock Ignav: answers each booking-links call with the next of `answers` (a dict is a 200 body, an int an
    error status, an exception is raised), and keeps the request bodies."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.bodies: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/fares/booking-links"
        assert request.headers["x-api-key"] == "k"
        self.bodies.append(json.loads(request.content))
        nxt = self.answers.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        if isinstance(nxt, int):
            code = "ignav_id_not_found" if "ignav_id" in self.bodies[-1] else "itinerary_not_found"
            return httpx.Response(nxt, json={"error": {"code": code, "message": "not found"}})
        return httpx.Response(200, json=nxt)

    def client(self, key: str = "k") -> IgnavClient:
        return IgnavClient(api_key=key, http_client=httpx.AsyncClient(transport=httpx.MockTransport(self.handler)))


def one_way(f: FlightRouteResult) -> TripFlight:
    return TripFlight(f, round_trip=False, depart_date="2027-02-10")


def round_trip(f: FlightRouteResult) -> TripFlight:
    return TripFlight(f, round_trip=True, depart_date="2027-02-10", return_date="2027-02-17")


def booking_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("flight_booking ")]


# ---- the lookup chain ----


@pytest.mark.anyio
async def test_by_ignav_id_prefers_the_airlines_exact_flight_link(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    ignav = Ignav(answer((["outbound"], [
        link("https://www.expedia.com/x", "Expedia", "third_party"),
        link("https://www.aa.com/search", "American Airlines", specificity="search_results"),
        link("https://www.aa.com/booking/exact", "American Airlines"),
    ])))
    got = await booking_links.booking_link(one_way(flight()), ignav.client())

    assert (got.url, got.provider, got.fallback, got.partial) == (
        "https://www.aa.com/booking/exact", "American Airlines", False, False)
    assert ignav.bodies == [{"ignav_id": "5e4fcd2f1dc340649eb19f6ee2afb57a"}]  # nothing else: Ignav refuses mixing
    assert booking_lines(caplog) == ["flight_booking path=id flight=ORD->GUA"]


@pytest.mark.anyio
async def test_a_url_without_a_scheme_gets_https() -> None:
    ignav = Ignav(answer((["outbound"], [link("aa.com/booking/abc", "American Airlines")])))
    got = await booking_links.booking_link(one_way(flight()), ignav.client())
    assert got.url == "https://aa.com/booking/abc"


# A real booking-links answer (ORD->LAX DL 680 on 2027-01-20, looked up on 2026-12-08), trimmed to two of its five
# fares. Unlike Ignav's docs, its links carry no "specificity", and each one is a fare ("fare_name", "price").
REAL_ANSWER = Path(__file__).parent / "data" / "ignav_booking_links_ord_lax.json"


@pytest.mark.anyio
async def test_a_real_ignav_answer_opens_the_airlines_first_fare() -> None:
    real = json.loads(REAL_ANSWER.read_text())
    options = parse_booking_options(real)
    assert [(o.legs, len(o.links)) for o in options] == [(("outbound",), 2)]
    first = options[0].links[0]
    assert (first.provider_name, first.provider_type, first.specificity) == ("Delta", "airline", None)
    assert first.url == real["booking_options"][0]["links"][0]["url"]  # already https, kept as is

    delta = flight(fid="bc2898c773abd75e257c8c7795c84088",
                   segments=[segment(ORD, GUA, "DL 680", "DL", "2027-01-20T14:23:00")])
    got = await booking_links.booking_link(one_way(delta), Ignav(real).client())
    assert (got.url, got.provider, got.fallback, got.partial) == (first.url, "Delta", False, False)
    assert got.url.startswith("https://www.delta.com/flight-search/search?") and "DL:680:JAN:20:2027" in got.url


@pytest.mark.anyio
async def test_a_stale_ignav_id_retries_once_with_the_flights_details(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    ignav = Ignav(404, answer((["outbound"], [link("https://www.aa.com/b", "American Airlines")])))
    got = await booking_links.booking_link(one_way(flight()), ignav.client())

    assert (got.url, got.fallback, got.partial) == ("https://www.aa.com/b", False, False)
    assert ignav.bodies[1] == {  # the first segment's flight, from the first airport to the last
        "origin": "ORD", "destination": "GUA", "departure_date": "2027-02-10",
        "outbound_carrier_code": "AA", "outbound_flight_number": "1234", "adults": 1, "market": "US",
    }
    assert booking_lines(caplog) == ["flight_booking path=manual flight=ORD->GUA reason=id:404:ignav_id_not_found"]


@pytest.mark.anyio
async def test_no_links_either_way_falls_back_to_google_flights_and_isnt_kept(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    ignav = Ignav(httpx.ConnectError("connection refused"), 404, 404, answer((["outbound"], [link("aa.com/b", "AA")])))
    client = ignav.client()
    got = await booking_links.booking_link(one_way(flight()), client)

    assert got.fallback is True and got.provider == "Google Flights" and got.partial is False
    assert got.url == "https://www.google.com/travel/flights?q=Flights%20to%20GUA%20from%20ORD%20on%202027-02-10"
    assert booking_lines(caplog) == [
        "flight_booking path=fallback flight=ORD->GUA reason=id:network,manual:404:itinerary_not_found"]

    # A fallback isn't kept: the next tap asks Ignav again (and this time finds a link).
    again = await booking_links.booking_link(one_way(flight()), client)
    assert len(ignav.bodies) == 4 and again.fallback is False


@pytest.mark.anyio
async def test_an_empty_answer_counts_as_no_links() -> None:
    ignav = Ignav({"booking_options": []}, {"booking_options": [{"legs": ["outbound"], "links": []}]})
    got = await booking_links.booking_link(one_way(flight()), ignav.client())
    assert got.fallback is True and len(ignav.bodies) == 2


@pytest.mark.anyio
async def test_a_link_found_is_kept_for_ten_minutes(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    ignav = Ignav(answer((["outbound"], [link("https://www.aa.com/b", "American Airlines")])))
    client = ignav.client()
    first = await booking_links.booking_link(one_way(flight()), client)
    second = await booking_links.booking_link(one_way(flight()), client)

    assert first == second and len(ignav.bodies) == 1
    assert booking_lines(caplog)[-1] == "flight_booking path=cache flight=ORD->GUA"
    assert booking_links.CACHE_TTL_S == 600


@pytest.mark.anyio
async def test_without_a_key_it_goes_straight_to_google_flights(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    ignav = Ignav()
    got = await booking_links.booking_link(one_way(flight()), ignav.client(key=""))
    assert got.fallback is True and ignav.bodies == []
    assert booking_lines(caplog) == ["flight_booking path=fallback flight=ORD->GUA reason=not_configured"]


@pytest.mark.anyio
async def test_a_duffel_flight_is_looked_up_by_its_details_first() -> None:
    ignav = Ignav(answer((["outbound"], [link("https://www.aa.com/b", "American Airlines")])))
    got = await booking_links.booking_link(one_way(flight("duffel", "off_0000AbC")), ignav.client())
    assert got.fallback is False
    assert "ignav_id" not in ignav.bodies[0] and ignav.bodies[0]["outbound_flight_number"] == "1234"


@pytest.mark.anyio
async def test_a_flight_without_a_flight_number_has_nothing_to_look_up_by(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.flights.calls")
    f = flight("duffel", "off_1", segments=[segment(ORD, GUA, "Flight", None, "2027-02-10T08:00:00")])
    got = await booking_links.booking_link(one_way(f), Ignav().client())
    assert got.fallback is True
    assert booking_lines(caplog) == ["flight_booking path=fallback flight=ORD->GUA reason=manual:missing_details"]


# ---- round trips ----


@pytest.mark.anyio
async def test_a_round_trip_uses_the_booking_that_covers_both_flights() -> None:
    ignav = Ignav(answer(
        (["outbound"], [link("https://www.aa.com/out", "American Airlines")]),
        (["inbound"], [link("https://www.aa.com/in", "American Airlines")]),
        (["outbound", "inbound"], [link("https://www.expedia.com/both", "Expedia", "third_party")]),
    ))
    got = await booking_links.booking_link(round_trip(flight()), ignav.client())
    assert (got.url, got.provider, got.partial) == ("https://www.expedia.com/both", "Expedia", False)


@pytest.mark.anyio
async def test_a_round_trip_sold_as_two_bookings_opens_the_outbound_one_marked_partial() -> None:
    ignav = Ignav(answer(
        (["inbound"], [link("https://www.united.com/in", "United")]),
        (["outbound"], [link("https://www.aa.com/out", "American Airlines")]),
    ))
    got = await booking_links.booking_link(round_trip(flight()), ignav.client())
    assert (got.url, got.partial) == ("https://www.aa.com/out", True)


@pytest.mark.anyio
async def test_a_round_trip_looked_up_without_its_flight_home_is_partial() -> None:
    # Ignav's flights keep no return segments: the manual lookup can only describe the flight out.
    ignav = Ignav(404, answer((["outbound"], [link("https://www.aa.com/out", "American Airlines")])))
    got = await booking_links.booking_link(round_trip(flight()), ignav.client())
    assert "return_date" not in ignav.bodies[1]
    assert (got.url, got.partial) == ("https://www.aa.com/out", True)


@pytest.mark.anyio
async def test_a_duffel_round_trip_is_looked_up_with_its_flight_home() -> None:
    back = [segment(GUA, ORD, "AA932", "AA", "2027-02-17T15:00:00")]
    f = flight("duffel", "off_2", return_segments=back)
    ignav = Ignav(answer((["outbound", "inbound"], [link("https://www.aa.com/both", "American Airlines")])))
    got = await booking_links.booking_link(round_trip(f), ignav.client())

    assert got.partial is False
    body = ignav.bodies[0]
    assert (body["return_date"], body["inbound_carrier_code"], body["inbound_flight_number"]) == (
        "2027-02-17", "AA", "932")


# ---- pieces ----


def test_parse_booking_options_reads_booking_options_links() -> None:
    options = parse_booking_options(answer(
        (["outbound"], [link("aa.com/x", "American Airlines"), {"provider_name": "No URL"}]),
        (["inbound"], [{"provider_name": "Nothing"}]),  # left out: no usable link
    ))
    assert options == [IgnavBookingOption(legs=("outbound",), links=(
        IgnavBookingLink("https://aa.com/x", "American Airlines", "airline", "exact_flight"),))]


def test_choose_link_keeps_ignavs_order_among_equals() -> None:
    a = IgnavBookingLink("https://a", "A", "third_party")
    b = IgnavBookingLink("https://b", "B", "third_party")
    assert choose_link([IgnavBookingOption(("outbound",), (a, b))]) == (a, False)


@pytest.mark.parametrize("number, code, expected", [
    ("UA 987", "UA", ("UA", "987")),
    ("UA987", "UA", ("UA", "987")),
    ("987", "UA", ("UA", "987")),
    ("B6 1023", None, ("B6", "1023")),
    ("Flight", "UA", None),
    ("987", None, None),  # no carrier anywhere
])
def test_carrier_and_number(number: str, code: Optional[str], expected: Optional[tuple[str, str]]) -> None:
    assert carrier_and_number(segment(ORD, GUA, number, code, "2027-02-10T08:00:00")) == expected


def test_manual_lookup_takes_the_trip_date_when_the_segment_has_no_time() -> None:
    f = flight(segments=[segment(ORD, GUA, "AA 1", "AA", "")])
    manual = manual_lookup(TripFlight(f, round_trip=False, depart_date="2027-03-01"))
    assert manual is not None and manual.departure_date == "2027-03-01"


def test_a_made_up_ignav_book_url_is_dropped_on_read() -> None:
    stored = flight().model_dump(by_alias=True) | {"bookingUrl": "https://ignav.com/book/abc"}
    assert FlightRouteResult.model_validate(stored).booking_url is None
    kept = flight().model_dump(by_alias=True) | {"bookingUrl": "https://www.google.com/travel/flights?q=x"}
    assert FlightRouteResult.model_validate(kept).booking_url == "https://www.google.com/travel/flights?q=x"


def test_an_ended_trip_still_looks_booking_links_up() -> None:
    assert ended_trip_id("POST", "/trips/t1/flights/abc/booking-link") is None


# ---- the endpoint ----


def profile(uid: str) -> UserOut:
    return UserOut(uid=uid, username=uid, email=f"{uid}@example.com", auth_provider="password", photo_url=None,
                   created_at=datetime.now(timezone.utc))


def trip_with(main: Optional[FlightRouteResult] = None, side: Optional[FlightRouteResult] = None) -> MagicMock:
    trip = MagicMock()
    trip.id = "trip-1"
    trip.start_date, trip.end_date = date(2027, 2, 10), date(2027, 2, 17)
    trip.trip_members = {"uid-1": MagicMock(role="viewer")}
    trip.flight_route = FlightRouteResponse(has_flight=True, flight=main, options=[main]) if main else None
    trip.side_trip_flights = SideTripFlights(legs=[SideTripLeg(
        index=0, kind="one_way", origin="Guatemala City", destination="Antigua", depart_date="2027-02-13",
        has_flight=True, flight=side, options=[side])]) if side else None
    return trip


def call(trip: MagicMock, flight_id: str, ignav: Ignav, uid: str = "uid-1") -> httpx.Response:
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[dependencies.optional_profile] = lambda: profile(uid)
    app.dependency_overrides[booking_links.get_booking_client] = ignav.client
    try:
        with patch("app.dependencies.access.load_trip_for_role", return_value=trip):
            return TestClient(app).post(f"/trips/trip-1/flights/{flight_id}/booking-link")
    finally:
        app.dependency_overrides.clear()


def test_a_member_gets_the_link_for_the_trips_flight() -> None:
    ignav = Ignav(answer((["outbound", "inbound"], [link("aa.com/both", "American Airlines")])))
    res = call(trip_with(main=flight()), "5e4fcd2f1dc340649eb19f6ee2afb57a", ignav)
    assert res.status_code == 200
    assert res.json() == {"url": "https://aa.com/both", "provider": "American Airlines", "fallback": False,
                          "partial": False}


def test_a_side_trip_flight_is_found_too() -> None:
    side = flight("duffel", "off_side", segments=[segment(GUA, MIA, "AA 5", "AA", "2027-02-13T09:00:00")])
    ignav = Ignav(answer((["outbound"], [link("https://www.aa.com/side", "American Airlines")])))
    res = call(trip_with(main=flight(), side=side), "off_side", ignav)
    assert res.status_code == 200 and res.json()["url"] == "https://www.aa.com/side"


def test_a_flight_not_on_the_trip_is_404() -> None:
    res = call(trip_with(main=flight()), "someone-elses", Ignav())
    assert res.status_code == 404 and res.json()["error"]["code"] == "FLIGHT_NOT_FOUND"


def test_an_estimated_flight_has_nothing_to_book() -> None:
    res = call(trip_with(main=flight(fid="ORD_GUA_WP1", estimated=True)), "ORD_GUA_WP1", Ignav())
    assert res.status_code == 404 and res.json()["error"]["code"] == "FLIGHT_NOT_FOUND"


def test_someone_not_on_the_trip_never_gets_its_real_flight() -> None:
    # Visitors see the trip's flights generic (shared_view), so they can't look its real one up either.
    ignav = Ignav()
    res = call(trip_with(main=flight()), "5e4fcd2f1dc340649eb19f6ee2afb57a", ignav, uid="stranger")
    assert res.status_code == 404 and ignav.bodies == []


def test_booking_links_are_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "booking_links_per_minute", 1)
    trip = trip_with(main=flight())
    ignav = Ignav(answer((["outbound"], [link("https://www.aa.com/b", "American Airlines")])))
    assert call(trip, "5e4fcd2f1dc340649eb19f6ee2afb57a", ignav).status_code == 200
    res = call(trip, "5e4fcd2f1dc340649eb19f6ee2afb57a", ignav)
    assert res.status_code == 429
    rate_limit.booking_link_window.reset()

