"""Events near a trip day (Story 10): the Ticketmaster normalizer on the sample response, and GET
/trips/{tripId}/events on the Firestore emulator with a mock Ticketmaster (no key, an error, the cache, the fixture)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Iterator

import httpx
import pytest

from app.config import get_settings
from app.main import app
from app.repositories.member_records import write_member_added
from app.routers.events import get_events_http
from app.services.events import service, ticketmaster
from app.tests.test_collab_editing import Collab
from recommendation_system.domain import LatLng
from recommendation_system.geo import haversine_km

DAY = date(2026, 11, 3)


def sample() -> dict[str, Any]:
    return json.loads(service.FIXTURE_PATH.read_text())


# ---- the normalizer -----------------------------------------------------------------------------------------------


def test_the_sample_response_normalizes_to_six_events_by_start_time():
    events = ticketmaster.normalize(sample(), date(2026, 12, 15))
    assert [(e.name, e.local_time, e.classification) for e in events] == [
        ("Family Magic Show", "11:00", "family"),
        ("The Glass Menagerie", "14:00", "arts"),
        ("Evening Symphony: Dvořák & Brahms", "19:30", "music"),
        ("City FC vs. Harbor United", "20:00", "sports"),
        ("Late Night Jazz Session", "21:30", "music"),
        ("Riverside Food & Music Festival", None, "other"),  # no start time: last
    ]
    symphony = events[2]
    assert symphony.id == "Z7r9jZ1A7fxSample1" and symphony.url == "https://www.ticketmaster.com/event/Z7r9jZ1A7fxSample1"
    assert symphony.venue.name == "Symphony Hall" and symphony.venue.place_id == "KovZpSample01"
    assert (symphony.venue.lat, symphony.venue.lng) == (41.87916, -87.62498)  # sent as strings
    assert symphony.timezone == "America/Chicago" and symphony.time_tba is False
    assert symphony.price_range.model_dump() == {"min": 35.0, "max": 120.0, "currency": "USD"}
    assert all(e.image is None for e in events)  # the sample has no pictures: cards show their placeholder


def test_the_image_is_a_real_wide_picture_of_a_sensible_size():
    body = sample()
    body["_embedded"]["events"][0]["images"] = [
        {"ratio": "16_9", "url": "https://img.test/fallback.jpg", "width": 640, "height": 360, "fallback": True},
        {"ratio": "16_9", "url": "https://img.test/huge.jpg", "width": 2048, "height": 1152, "fallback": False},
        {"ratio": "16_9", "url": "https://img.test/wide.jpg", "width": 1024, "height": 576, "fallback": False},
        {"ratio": "3_2", "url": "https://img.test/square.jpg", "width": 640, "height": 427, "fallback": False},
    ]
    first = body["_embedded"]["events"][0]["name"]
    events = {e.name: e for e in ticketmaster.normalize(body, date(2026, 12, 15))}
    assert events[first].image == "https://img.test/wide.jpg"


def test_an_event_without_a_start_time_is_time_tba_and_one_without_prices_has_no_price_range():
    events = {e.name: e for e in ticketmaster.normalize(sample(), date(2026, 12, 15))}
    festival = events["Riverside Food & Music Festival"]
    assert festival.time_tba is True and festival.local_time is None
    assert events["Late Night Jazz Session"].price_range is None


def test_events_without_a_date_or_a_venue_location_are_left_out():
    body = sample()
    raw = body["_embedded"]["events"]
    raw[0]["dates"]["start"].pop("localDate")
    raw[1]["dates"]["start"]["dateTBA"] = True
    raw[2]["_embedded"]["venues"][0].pop("location")
    names = [e.name for e in ticketmaster.normalize(body, date(2026, 12, 15))]
    assert len(names) == 3 and "The Glass Menagerie" not in names
    assert ticketmaster.normalize({"page": {"totalElements": 0}}, DAY) == []  # no _embedded when nothing is on


def test_geohash_matches_the_reference_encoding():
    assert ticketmaster.geohash(57.64911, 10.40744, 11) == "u4pruydqqvj"


def test_the_fixture_is_moved_to_the_day_and_place_being_viewed():
    near = LatLng(41.3874, 2.1686)
    events = ticketmaster.normalize(service.fixture_body(DAY, near), DAY)
    assert len(events) == 6 and {e.local_date for e in events} == {DAY}
    assert all(haversine_km(near, LatLng(e.venue.lat, e.venue.lng)) < 5 for e in events)


# ---- the route ----------------------------------------------------------------------------------------------------


class FakeTicketmaster:
    """A mock transport for events.json: the sample (or `status`/`body`), and every request it got."""

    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.status, self.body = status, body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        when = date.fromisoformat(request.url.params["localStartDateTime"][:10])
        body = self.body if self.body is not None else service.fixture_body(when, LatLng(41.3874, 2.1686))
        return httpx.Response(self.status, json=body)


@pytest.fixture
def collab(emulator_db, api, unique_uid) -> Iterator[Collab]:
    c = Collab(emulator_db, api, unique_uid[-8:])
    viewer = f"viewer-{unique_uid[-8:]}"
    emulator_db.collection("users").document(viewer).set({
        "username": f"v{unique_uid[-10:]}".replace("-", "_"), "email": f"{viewer}@example.com",
        "authProvider": "password", "photoUrl": None, "createdAt": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    now = datetime.now(timezone.utc)
    batch = emulator_db.batch()
    write_member_added(batch, emulator_db.collection("trips").document(c.trip_id), viewer,
                       {"userId": viewer, "username": "vi", "role": "viewer", "joinedAt": now,
                        "sharingLocation": False, "lastLatitude": None, "lastLongitude": None}, now)
    batch.commit()
    c.viewer = viewer  # type: ignore[attr-defined]
    yield c
    near = service.day_location(emulator_db, c.trip_id, DAY)  # every Collab trip is the same Barcelona: one key
    emulator_db.collection(service.CACHE).document(service.cache_key(near, DAY)).delete()


def use(transport: FakeTicketmaster, **settings: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update=settings)
    app.dependency_overrides[get_events_http] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(transport))


def events_url(c: Collab, day: date = DAY) -> str:
    return f"/trips/{c.trip_id}/events?date={day.isoformat()}"


def cached_doc(c: Collab, near: LatLng) -> Any:
    return c.db.collection(service.CACHE).document(service.cache_key(near, DAY)).get()


def test_a_viewer_gets_the_days_events_and_the_second_call_is_served_from_the_cache(collab):
    fake = FakeTicketmaster()
    use(fake, ticketmaster_api_key="test-key", events_fixture=False)
    first = collab.as_(collab.viewer).get(events_url(collab))  # type: ignore[attr-defined]
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["available"] is True and body["source"] == "ticketmaster" and len(body["events"]) == 6
    sent = fake.requests[0].url.params
    assert sent["apikey"] == "test-key" and sent["radius"] == "25" and sent["unit"] == "miles"
    assert sent["localStartDateTime"] == "2026-11-03T00:00:00,2026-11-03T23:59:59"
    near = service.day_location(collab.db, collab.trip_id, DAY)
    assert sent["geoPoint"] == ticketmaster.geohash(near.lat, near.lng)
    assert cached_doc(collab, near).exists

    second = collab.as_(collab.editor).get(events_url(collab))
    assert second.json()["source"] == "cache" and second.json()["events"] == body["events"]
    assert len(fake.requests) == 1


def test_without_a_key_events_arent_available(collab):
    fake = FakeTicketmaster()
    use(fake, ticketmaster_api_key="", events_fixture=False)
    res = collab.as_(collab.editor).get(events_url(collab))
    assert res.status_code == 200
    assert res.json() == {"date": "2026-11-03", "events": [], "available": False, "reason": "not_configured",
                          "source": "ticketmaster"}
    assert fake.requests == []


def test_a_ticketmaster_error_is_an_empty_list_with_a_reason_not_an_error(collab):
    fake = FakeTicketmaster(status=401, body={"fault": {"faultstring": "Invalid ApiKey",
                                                        "detail": {"errorcode": "oauth.v2.InvalidApiKey"}}})
    use(fake, ticketmaster_api_key="bad-key", events_fixture=False)
    res = collab.as_(collab.editor).get(events_url(collab))
    assert res.status_code == 200
    assert (res.json()["available"], res.json()["reason"], res.json()["events"]) == (False, "provider_error", [])
    assert not cached_doc(collab, service.day_location(collab.db, collab.trip_id, DAY)).exists


def test_fixture_mode_serves_the_sample_on_the_day_and_never_caches_it(collab):
    fake = FakeTicketmaster()
    use(fake, ticketmaster_api_key="", events_fixture=True, app_env="development")
    res = collab.as_(collab.editor).get(events_url(collab))
    body = res.json()
    assert body["source"] == "fixture" and len(body["events"]) == 6
    assert {e["localDate"] for e in body["events"]} == {"2026-11-03"}
    assert fake.requests == []
    assert not cached_doc(collab, service.day_location(collab.db, collab.trip_id, DAY)).exists

    use(fake, ticketmaster_api_key="", events_fixture=True, app_env="production")  # never in production, even asked
    res = collab.as_(collab.editor).get(events_url(collab))
    assert res.json()["source"] == "sample"  # production's labeled samples instead


def test_production_without_a_key_shows_labeled_samples_and_development_none(collab):
    fake = FakeTicketmaster()
    use(fake, ticketmaster_api_key="", events_fixture=False, app_env="production")
    body = collab.as_(collab.editor).get(events_url(collab)).json()
    assert body["available"] and body["source"] == "sample" and len(body["events"]) == 6
    assert {e["localDate"] for e in body["events"]} == {"2026-11-03"}
    assert fake.requests == []
    assert not cached_doc(collab, service.day_location(collab.db, collab.trip_id, DAY)).exists

    use(fake, ticketmaster_api_key="", events_fixture=False, app_env="development")
    body = collab.as_(collab.editor).get(events_url(collab)).json()
    assert (body["available"], body["reason"]) == (False, "not_configured")


def test_only_members_and_only_the_trips_days(collab):
    use(FakeTicketmaster(), ticketmaster_api_key="", events_fixture=False)
    assert collab.as_(collab.stranger).get(events_url(collab)).status_code == 403
    res = collab.as_(collab.editor).get(events_url(collab, date(2027, 1, 1)))
    assert res.status_code == 422 and res.json()["error"]["code"] == "outside_trip_dates"
