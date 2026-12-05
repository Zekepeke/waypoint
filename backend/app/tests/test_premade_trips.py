"""The landing page's premade trips: their data, the summary the cards read, and what a stranger can and can't do
with them. Runs the real routes on the Firestore emulator; only the weather lookup and the routing are faked."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore

from app import dependencies
from app.firebase import get_db
from app.main import app as real_app
from app.premade import build, featured as featured_trips, seed
from app.premade.constants import SYSTEM_OWNER_UID, SYSTEM_OWNER_USERNAME
from app.premade.data import ITALY, LISBON, PCH, ROUTE66, TRIPS, PremadeTrip
from app.repositories import trips as trips_repo, users as users_repo
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut
from app.services.places import PlacesService
from app.services.shared_view import ANCHOR
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from app.tests.conftest import make_user
from recommendation_system.schemas import DayWeather, HourlyForecastPoint

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


# ---- the data (no database) -----------------------------------------------------------------------------------------

def test_ten_trips_with_unique_ids_and_the_promised_lengths() -> None:
    assert [t.slug for t in TRIPS] == [
        "lisbon", "pch", "smokies", "tokyo", "chicago", "route66", "yosemite", "mexico-city", "italy", "kyoto"]
    assert len({t.trip_id for t in TRIPS}) == 10
    assert {t.slug: len(t.days) for t in TRIPS} == {
        "lisbon": 5, "pch": 7, "smokies": 3, "tokyo": 6, "chicago": 3, "route66": 10, "yosemite": 4,
        "mexico-city": 5, "italy": 9, "kyoto": 4}


@pytest.mark.parametrize("trip", TRIPS, ids=lambda t: t.slug)
def test_every_trip_validates_as_the_api_reads_it(trip: PremadeTrip) -> None:
    seed.validate(trip)


@pytest.mark.parametrize("trip", TRIPS, ids=lambda t: t.slug)
def test_every_visit_is_near_the_trip(trip: PremadeTrip) -> None:
    """Catches a mistyped coordinate (a flipped sign, a dropped digit): a visit more than this far from every stop of
    its trip is wrong. Road trips span much more, so they get more room."""
    room = 300 if trip.trip_type == "road_trip" else 60
    for day in trip.days:
        for v in day.visits:
            assert -90 <= v.lat <= 90 and -180 <= v.lng <= 180, v.name
            nearest = min(km((v.lat, v.lng), (s.lat, s.lng)) for s in trip.stops)
            assert nearest <= room, f"{trip.slug}: {v.name} is {nearest:.0f} km from every stop"


def test_nothing_unknowable_is_stored() -> None:
    """No hours, prices, ratings, addresses or reviews: only a name, a category, times and a place."""
    allowed = {"name", "category", "startTime", "endTime", "isMeal", "travelMinutesFromPrevious", "location",
               "reasons", "mustVisit", "userRatingCount", "photoChecked", "types"}
    for trip in TRIPS:
        for day in build.day_docs(trip).values():
            for activity in day["activities"]:
                assert set(activity) == allowed


def test_no_activity_carries_a_rating() -> None:
    """The cards and the trip page show no ratings, so none are stored: a count of zero, and no score at all."""
    for trip in TRIPS:
        for day in build.day_docs(trip).values():
            for activity in day["activities"]:
                assert activity["userRatingCount"] == 0
                assert not any("rating" in key.lower() and key != "userRatingCount" for key in activity)


# Coordinates checked against sources other than the ones the data was first written from (Wikipedia and Wikidata
# coordinates, OpenStreetMap features). Tolerance is in metres: a market or a convent is a building, not a point.
CHECKED_PLACES: tuple[tuple[str, str, float, float, int], ...] = (
    ("smokies", "Cable Mill Historic Area", 35.5855, -83.8425, 250),  # OSM: Cable Mill Visitor Center and lots
    ("route66", "Lincoln Tomb", 39.8232, -89.6557, 150),  # OSM and Wikipedia
    ("yosemite", "Vernal Fall footbridge", 37.7261, -119.5516, 150),  # OSM: bridge:name=Vernal Fall Bridge
    ("mexico-city", "Mercado de San Juan", 19.4300, -99.1447, 400),  # Wikidata (rounded to about a kilometre)
    ("mexico-city", "Mercado de la Merced", 19.4263, -99.1239, 200),  # OSM marketplace way; Wikipedia agrees
    ("lisbon", "Carmo Convent", 38.7122, -9.1400, 150),  # Wikipedia
)


@pytest.mark.parametrize("slug,name,lat,lng,metres", CHECKED_PLACES, ids=lambda v: str(v))
def test_checked_places_sit_where_independent_sources_put_them(slug: str, name: str, lat: float, lng: float, metres: int) -> None:
    trip = next(t for t in TRIPS if t.slug == slug)
    visit = next(v for d in trip.days for v in d.visits if v.name == name)
    assert km((visit.lat, visit.lng), (lat, lng)) * 1000 <= metres, f"{name} is off by {km((visit.lat, visit.lng), (lat, lng)) * 1000:.0f} m"


def test_every_trip_has_the_photo_the_cards_show() -> None:
    """The trip's stored image (what Browse and the trip page use) is the landing card's photo, with the same credit."""
    ts = (Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "tripPhotos.ts").read_text(encoding="utf-8")
    photos = {
        m["slug"].strip('"'): m
        for m in re.finditer(
            r'^  (?P<slug>"?[a-z0-9-]+"?): \{\s+src: "(?P<src>[^"]+)".*?credit: "(?P<credit>[^"]+)",\s+license: "(?P<license>[^"]+)",\s+source: "(?P<source>[^"]+)"',
            ts, re.S | re.M)
    }
    assert set(photos) == {t.slug for t in TRIPS}
    for trip in TRIPS:
        photo = photos[trip.slug]
        assert trip.image_url == photo["src"], trip.slug
        assert trip.image_credit == f"{photo['credit']}, {photo['license']}", trip.slug
        assert trip.image_credit_url == photo["source"], trip.slug


def test_visits_are_scheduled_in_order_without_overlap() -> None:
    for trip in TRIPS:
        for day in build.day_docs(trip).values():
            previous_end = ""
            for a in day["activities"]:
                assert a["startTime"] < a["endTime"]
                assert a["startTime"] > previous_end
                previous_end = a["endTime"]
            assert previous_end < "23:00", f"{trip.slug} {day['date']} runs past 23:00"


def test_the_trip_documents_are_public_unlisted_and_have_no_booking_searches() -> None:
    for trip in TRIPS:
        doc = build.trip_doc(trip, T0)
        assert doc["isPublic"] is True and doc["visibility"] == "public" and doc["isSharedOnHomepage"] is False
        assert doc["memberIds"] == [SYSTEM_OWNER_UID]
        assert doc["preferences"]["suggestHotels"] is False and doc["preferences"]["suggestTransport"] is False


# ---- on the emulator ------------------------------------------------------------------------------------------------

def fake_route(coords: list[tuple[float, float]]) -> Any:
    async def route(c: list[tuple[float, float]]) -> Optional[dict]:
        return {"distanceMeters": 1000, "durationSeconds": 60, "distanceText": "0.6 mi", "durationText": "1m",
                "overviewPolyline": "_p~iF~ps|U", "points": [{"lat": lat, "lng": lng} for lat, lng in c]}
    return route


@pytest.fixture
def seeded(emulator_db: firestore.Client) -> firestore.Client:
    """Every premade trip written to the emulator (twice over, over the previous run's documents)."""
    asyncio.run(seed.seed(emulator_db, TRIPS, route_fn=fake_route([])))
    featured_trips.forget()
    users_repo.forget_profile()
    return emulator_db


def snapshot(db: firestore.Client, trip_id: str) -> dict[str, Any]:
    """Every document the premade trip, the system account and the landing summary have, with its last update time."""
    found: dict[str, Any] = {}

    def walk(ref: firestore.DocumentReference) -> None:
        snap = ref.get()
        if snap.exists:
            found[ref.path] = snap.update_time
        for child in ref.collections():
            for doc in child.list_documents():
                walk(doc)

    walk(db.collection("trips").document(trip_id))
    walk(db.collection("users").document(SYSTEM_OWNER_UID))
    walk(db.collection("usernames").document(SYSTEM_OWNER_USERNAME))
    walk(db.collection("featured").document("premade"))
    return found


def test_the_summary_matches_the_seeded_documents(seeded: firestore.Client) -> None:
    summary = (seeded.collection("featured").document("premade").get().to_dict() or {})["trips"]
    assert [e["id"] for e in summary] == [t.trip_id for t in TRIPS]
    for entry in summary:
        trip_ref = seeded.collection("trips").document(entry["id"])
        days = list(trip_ref.collection("days").stream())
        visits = sum(len((d.to_dict() or {})["activities"]) for d in days)
        assert entry["days"] == len(days), entry["id"]
        assert entry["stops"] == visits, entry["id"]
        stored = trip_ref.get().to_dict() or {}
        assert entry["name"] == stored["name"] and entry["destinationSummary"] == stored["destinationSummary"]
        assert entry["days"] == (date.fromisoformat(stored["endDate"]) - date.fromisoformat(stored["startDate"])).days + 1
        assert 2 <= len(entry["route"]) <= build.MAX_ROUTE_POINTS


def test_seeding_twice_changes_nothing_but_times(seeded: firestore.Client) -> None:
    before = {t.trip_id: sorted(d.id for d in seeded.collection("trips").document(t.trip_id).collection("days").stream())
              for t in TRIPS}
    report = asyncio.run(seed.seed(seeded, TRIPS, route_fn=fake_route([])))
    after = {t.trip_id: sorted(d.id for d in seeded.collection("trips").document(t.trip_id).collection("days").stream())
             for t in TRIPS}
    assert before == after
    assert all(t.stale_days_removed == 0 for t in report.trips)
    assert {t.trip_id: t.route for t in report.trips if t.route != "not needed"} == {
        "premade-pch": "kept", "premade-route66": "kept", "premade-italy": "kept"}


def test_days_removed_from_a_trip_are_removed_on_the_next_seed(seeded: firestore.Client) -> None:
    stray = seeded.collection("trips").document(LISBON.trip_id).collection("days").document("2027-06-01")
    stray.set({"date": "2027-06-01"})
    report = asyncio.run(seed.seed(seeded, (LISBON,), route_fn=None))
    assert not stray.get().exists
    assert report.trips[0].stale_days_removed == 1


@pytest.fixture
def stranger(emulator_db: firestore.Client) -> Iterator[TestClient]:
    """The real app, nobody signed in, with the weather, photo and routing services replaced by ones that can't
    reach the network. `weather.fills` makes the weather service fill every day in, as Open-Meteo would."""

    class Weather(WeatherService):
        fills = False

        def is_configured(self) -> bool:
            return self.fills

        async def enrich_days(self, days, stops=None, is_road_trip=False, today=None):  # type: ignore[override]
            for day in days:
                day.weather = DayWeather(max_temperature=70.0, hourly_forecast=[HourlyForecastPoint(time="12:00")])
            return days

    weather = Weather(enabled=True)
    real_app.dependency_overrides[get_db] = lambda: emulator_db
    real_app.dependency_overrides[dependencies.get_weather_service] = lambda: weather
    real_app.dependency_overrides[dependencies.get_wikipedia_service] = lambda: WikipediaService(enabled=False)
    real_app.dependency_overrides[dependencies.get_places_service] = lambda: PlacesService(geoapify_key="", mapbox_token="")
    client = TestClient(real_app)
    client.weather = weather  # type: ignore[attr-defined]
    yield client
    real_app.dependency_overrides.clear()


@pytest.mark.parametrize("trip", TRIPS, ids=lambda t: t.slug)
def test_a_signed_out_visitor_opens_every_trip_and_nothing_is_written(
    seeded: firestore.Client, stranger: TestClient, trip: PremadeTrip,
) -> None:
    before = snapshot(seeded, trip.trip_id)
    res = stranger.get(f"/trips/{trip.trip_id}/workspace")  # no Authorization header at all
    time.sleep(0.5)  # a background store would have landed by now
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["trip"]["id"] == trip.trip_id and body["trip"]["isPublic"] is True
    assert body["plan"]["status"] == "complete"
    assert len(body["plan"]["days"]) == len(trip.days)
    assert sum(len(d["activities"]) for d in body["plan"]["days"]) == build.visit_count(trip)
    # A visitor sees the days as Day 1, Day 2...: their dates moved to start on shared_view.ANCHOR, in order.
    assert [d["date"] for d in body["plan"]["days"]] == [
        (ANCHOR + (d - trip.start)).isoformat() for d in build.day_dates(trip)]
    if trip.trip_type == "road_trip":
        assert body["route"] and len(body["route"]["stops"]) == len(trip.stops)
    else:
        assert body["route"] is None
    # With weather lookups off, viewing a seeded trip writes nothing at all.
    assert snapshot(seeded, trip.trip_id) == before


def test_the_only_write_a_view_can_cause_is_the_weather_fill_on_the_days(seeded: firestore.Client, stranger: TestClient) -> None:
    """The one-time fill: the first read of a trip whose days have no weather yet, while the weather service is
    configured, asks Open-Meteo and stores what comes back on the trip's day documents (repository.save_day_weather),
    after the response. Afterwards the days have it and a read changes nothing."""
    stranger.weather.fills = True  # type: ignore[attr-defined]
    before = snapshot(seeded, LISBON.trip_id)
    assert stranger.get(f"/trips/{LISBON.trip_id}/workspace").status_code == 200
    time.sleep(1.0)
    after = snapshot(seeded, LISBON.trip_id)
    changed = {path for path in after if after[path] != before.get(path)}
    assert changed and all(p.startswith(f"trips/{LISBON.trip_id}/days/") for p in changed), changed
    stored = seeded.collection("trips").document(LISBON.trip_id).collection("days").document("2027-05-10").get().to_dict()
    assert stored["weather"]["maxTemperature"] == 70.0

    again = snapshot(seeded, LISBON.trip_id)
    assert stranger.get(f"/trips/{LISBON.trip_id}/workspace").status_code == 200
    time.sleep(0.5)
    assert snapshot(seeded, LISBON.trip_id) == again


def test_seeded_trips_are_not_in_browse_trips(seeded: firestore.Client, stranger: TestClient) -> None:
    ids = {t["id"] for t in stranger.get("/trips/browse").json()}
    assert not ids & {t.trip_id for t in TRIPS}


def test_browse_reads_only_the_newest_trips_asked_for(emulator_db: firestore.Client, stranger: TestClient) -> None:
    owner = UserOut(uid="browse-owner", username="o", email="o@example.com", auth_provider="password", created_at=T0)
    made = []
    for i in range(4):
        payload = TripCreate(name=f"Listed {i}", trip_type="destination", start_date=date(2027, 1, 1),
                             end_date=date(2027, 1, 3), primary_destination="Rome", preferences={"budget": 500})
        trip = trips_repo.create_trip(emulator_db, caller=owner, payload=payload)
        trips_repo.set_public(emulator_db, trip.id, True, True)
        made.append(trip.id)
        time.sleep(0.05)
    newest = trips_repo.list_browse_trips(emulator_db, 2)
    assert len(newest) == 2
    assert newest[0].updated_at >= newest[1].updated_at
    assert stranger.get("/trips/browse?limit=1").status_code == 200
    assert len(stranger.get("/trips/browse?limit=1").json()) == 1
    for trip_id in made:
        trips_repo.delete_trip(emulator_db, trip_id)


def test_featured_endpoint_serves_the_summary_and_reads_once(seeded: firestore.Client, stranger: TestClient) -> None:
    res = stranger.get("/trips/featured")
    assert res.status_code == 200
    assert "s-maxage" in res.headers["cache-control"]
    assert [t["id"] for t in res.json()] == [t.trip_id for t in TRIPS]

    reads = {"n": 0}
    real_get = seeded.collection("featured").document("premade").__class__.get

    def counting(self: Any, *a: Any, **k: Any) -> Any:
        if self.path == "featured/premade":
            reads["n"] += 1
        return real_get(self, *a, **k)

    seeded.collection("featured").document("premade").__class__.get = counting  # type: ignore[method-assign]
    try:
        for _ in range(20):
            assert len(stranger.get("/trips/featured").json()) == 10
    finally:
        seeded.collection("featured").document("premade").__class__.get = real_get  # type: ignore[method-assign]
    assert reads["n"] == 0  # all twenty came from the cache


def test_featured_is_empty_before_anything_is_seeded(emulator_db: firestore.Client, stranger: TestClient) -> None:
    emulator_db.collection("featured").document("premade").delete()
    featured_trips.forget()
    assert stranger.get("/trips/featured").json() == []


# ---- private trips are still private ---------------------------------------------------------------------------------

def test_private_trips_still_refuse_strangers_and_non_members(seeded: firestore.Client, stranger: TestClient, unique_uid: str) -> None:
    owner = UserOut(uid=f"owner-{unique_uid}", username="o", email="o@example.com", auth_provider="password", created_at=T0)
    payload = TripCreate(name="Mine", trip_type="destination", start_date=date(2027, 1, 1), end_date=date(2027, 1, 3),
                         primary_destination="Rome", preferences={"budget": 500})
    trip = trips_repo.create_trip(seeded, caller=owner, payload=payload)
    assert trip.visibility == "private" and trip.is_public is False
    try:
        assert stranger.get(f"/trips/{trip.id}/workspace").status_code == 403  # signed out
        assert stranger.get(f"/trips/{trip.id}").status_code == 403
        other = f"other-{unique_uid}"
        seeded.collection("users").document(other).set({
            "username": f"x{unique_uid[-8:]}", "email": "x@example.com", "authProvider": "password",
            "photoUrl": None, "createdAt": T0})
        # Viewer routes read the caller through optional_profile, which checks the token itself: sign in by replacing it.
        other_profile = users_repo.get_user(seeded, other)
        assert other_profile is not None
        real_app.dependency_overrides[dependencies.optional_profile] = lambda: other_profile
        assert stranger.get(f"/trips/{trip.id}/workspace").status_code == 403  # signed in, not on it
        assert stranger.get(f"/trips/{trip.id}").status_code == 403
        seeded.collection("users").document(owner.uid).set({
            "username": f"o{unique_uid[-8:]}", "email": "o@example.com", "authProvider": "password",
            "photoUrl": None, "createdAt": T0})
        owner_profile = users_repo.get_user(seeded, owner.uid)
        assert owner_profile is not None
        real_app.dependency_overrides[dependencies.optional_profile] = lambda: owner_profile
        assert stranger.get(f"/trips/{trip.id}").status_code == 200  # its owner
    finally:
        trips_repo.delete_trip(seeded, trip.id)


def test_a_stranger_cannot_change_a_premade_trip(seeded: firestore.Client, stranger: TestClient) -> None:
    assert stranger.put(f"/trips/{LISBON.trip_id}/name?expectedVersion=0", json={"name": "Hacked"}).status_code in (401, 403)
    assert stranger.delete(f"/trips/{LISBON.trip_id}").status_code in (401, 403)
    assert (seeded.collection("trips").document(LISBON.trip_id).get().to_dict() or {})["name"] == LISBON.name


# ---- the system account ---------------------------------------------------------------------------------------------

def test_the_system_account_is_not_found_by_search_and_cannot_be_invited(
    seeded: firestore.Client, stranger: TestClient, unique_uid: str,
) -> None:
    me = f"me-{unique_uid}"
    seeded.collection("users").document(me).set({
        "username": f"zz{unique_uid[-8:]}", "email": "me@example.com", "authProvider": "password",
        "photoUrl": None, "createdAt": T0})
    real_app.dependency_overrides[dependencies.verify_token] = lambda: make_user(me)

    # Search for exactly its username, and for a prefix of it: nothing.
    assert SYSTEM_OWNER_USERNAME in {d.to_dict()["username"] for d in seeded.collection("users").stream()
                                    if d.id == SYSTEM_OWNER_UID}  # it exists, so the search had something to hide
    for q in (SYSTEM_OWNER_USERNAME, SYSTEM_OWNER_USERNAME[:3]):
        found = stranger.get("/users/search", params={"q": q}).json()
        assert SYSTEM_OWNER_UID not in {r["uid"] for r in found}, q
        assert SYSTEM_OWNER_USERNAME not in {r["username"] for r in found}, q

    # Inviting it to a trip of one's own is refused as if there were no such user.
    owner = UserOut(uid=me, username="o", email="o@example.com", auth_provider="password", created_at=T0)
    payload = TripCreate(name="Mine", trip_type="destination", start_date=date(2027, 1, 1), end_date=date(2027, 1, 3),
                         primary_destination="Rome", preferences={"budget": 500})
    trip = trips_repo.create_trip(seeded, caller=owner, payload=payload)
    try:
        res = stranger.post(f"/trips/{trip.id}/invites", json={"uid": SYSTEM_OWNER_UID})
        assert res.status_code == 404, res.text
        assert seeded.collection("invites").document(f"{trip.id}_{SYSTEM_OWNER_UID}").get().exists is False
    finally:
        trips_repo.delete_trip(seeded, trip.id)


def test_the_system_username_cannot_be_registered(seeded: firestore.Client, stranger: TestClient, unique_uid: str) -> None:
    assert users_repo.username_exists(seeded, SYSTEM_OWNER_USERNAME)
    real_app.dependency_overrides[dependencies.verify_token] = lambda: make_user(f"new-{unique_uid}")
    real_app.dependency_overrides[dependencies.verify_token_checked] = lambda: make_user(f"new-{unique_uid}")
    assert stranger.post("/user", json={"username": SYSTEM_OWNER_USERNAME}).status_code == 409


def test_seeding_refuses_if_a_real_user_took_the_username(emulator_db: firestore.Client) -> None:
    ref = emulator_db.collection("usernames").document(SYSTEM_OWNER_USERNAME)
    prior = ref.get().to_dict()
    ref.set({"uid": "somebody-else", "createdAt": T0})
    try:
        with pytest.raises(seed.SeedError):
            asyncio.run(seed.seed(emulator_db, (LISBON,)))
    finally:
        ref.set(prior or {"uid": SYSTEM_OWNER_UID, "createdAt": T0})


def test_road_trips_without_a_route_are_reported_as_missing(emulator_db: firestore.Client) -> None:
    emulator_db.collection("trips").document(ITALY.trip_id).collection("generation").document("route").delete()
    report = asyncio.run(seed.seed(emulator_db, (ITALY,), route_fn=None))
    assert report.trips[0].route == "missing"
    report = asyncio.run(seed.seed(emulator_db, (ITALY,), route_fn=fake_route([])))
    assert report.trips[0].route == "stored"
    assert {PCH.slug, ROUTE66.slug} <= {t.slug for t in TRIPS}


# ---- routes too big for a document ------------------------------------------------------------------------------------

def test_simplify_keeps_the_ends_and_the_bends_and_drops_the_straights() -> None:
    straight = [{"lat": 0.0, "lng": i * 0.001} for i in range(1000)]
    assert seed.simplify_points(straight, 30) == [straight[0], straight[-1]]
    corner = [{"lat": 0.0, "lng": i * 0.001} for i in range(100)] + [{"lat": i * 0.001, "lng": 0.099} for i in range(1, 100)]
    out = seed.simplify_points(corner, 30)
    assert out[0] == corner[0] and out[-1] == corner[-1] and {"lat": 0.0, "lng": 0.099} in out and len(out) == 3


def test_a_route_too_big_for_a_document_is_stored_simplified(emulator_db: firestore.Client) -> None:
    """Route 66's real route is over 900 KB: stored whole it would be silently skipped and every visit would route
    it again. It is thinned, and the seed checks it is really stored."""
    def heavy(coords: list[tuple[float, float]]) -> Any:
        async def route(c: list[tuple[float, float]]) -> Optional[dict]:
            points = []
            for (la1, lo1), (la2, lo2) in zip(c, c[1:]):
                for i in range(12_000):  # a wiggling line between stops, ~1 MB of points in all
                    t = i / 12_000
                    points.append({"lat": la1 + (la2 - la1) * t + 0.00002 * math.sin(i), "lng": lo1 + (lo2 - lo1) * t})
            return {"distanceMeters": 1, "durationSeconds": 1, "distanceText": "x", "durationText": "x",
                    "overviewPolyline": "_p~iF~ps|U", "points": points}
        return route(coords)

    emulator_db.collection("trips").document(ROUTE66.trip_id).collection("generation").document("route").delete()
    report = asyncio.run(seed.seed(emulator_db, (ROUTE66,), route_fn=heavy))
    assert report.trips[0].route == "stored"
    saved = trips_repo.load_saved_route(emulator_db, ROUTE66.trip_id)
    assert saved is not None
    assert len(saved["route"]["points"]) < 20_000
    assert len(json.dumps(saved["route"])) <= seed.ROUTE_MAX_BYTES
