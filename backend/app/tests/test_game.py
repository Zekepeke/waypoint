"""The photo guessing game: picking a round's place, scoring a guess, the city bonus and the reveal.

The scoring and matching tests are pure. The route tests run the real app on the Firestore emulator, each on its own
pool collection so other tests' places never get picked.
"""

from __future__ import annotations

import random
import uuid
from collections import Counter

import pytest

from app.errors import GamePhotoUnavailable, GamePoolEmpty
from app.main import app
from app.repositories import game as repo
from app.repositories.game import GamePlace
from app.schemas.game import GuessIn
from app.services import game as service
from app.services import game_trip
from app.services import trips as trips_service
from app.tests.conftest import make_user
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import get_recommender_config
from recommendation_system.tests.fakes.places import FakePlacesClient, place_id_for, poi_id


def place(place_id: str = "wd_Q1", **overrides: object) -> GamePlace:
    fields: dict = dict(
        id=place_id, name="Chefchaouen", summary="A hillside medina washed in shades of blue.", type="Old town",
        city="Chefchaouen", city_aliases=("Chaouen",), country="Morocco", lat=35.171, lng=-5.27,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/a/ab/Chefchaouen.jpg",
        photo_credit="Someone · CC BY-SA · Wikimedia Commons", photo_credit_url="https://commons.wikimedia.org/x",
        street_view_image_id="123456",
    )
    fields.update(overrides)
    return GamePlace(**fields)


# ---- scoring ----


def test_full_marks_within_25_km_then_falling_off_with_distance():
    assert service.distance_points(0) == service.distance_points(25) == 5000
    assert service.distance_points(500) == 3894
    assert service.distance_points(2000) == 1839
    assert service.distance_points(20000) == 0
    assert service.distance_points(100) > service.distance_points(101)


def test_a_guess_on_the_spot_naming_the_city_gets_the_most_points():
    result = service.score_guess(place(), GuessIn(lat=35.171, lng=-5.27, city="chefchaouen"))
    assert (result.distance_km, result.distance_points, result.city_bonus) == (0.0, 5000, 1000)
    assert result.points == result.max_points == 6000 and result.city_named and result.city_correct


def test_the_city_bonus_needs_the_right_city_and_is_left_out_when_none_is_named():
    near_madrid = dict(lat=40.4, lng=-3.7)
    wrong = service.score_guess(place(), GuessIn(**near_madrid, city="Madrid"))
    unnamed = service.score_guess(place(), GuessIn(**near_madrid))
    assert (wrong.city_named, wrong.city_correct, wrong.city_bonus) == (True, False, 0)
    assert (unnamed.city_named, unnamed.city_correct, unnamed.city_bonus) == (False, False, 0)
    assert wrong.points == unnamed.points == unnamed.distance_points
    assert 590 < wrong.distance_km < 600


def test_the_result_reveals_the_place():
    revealed = service.score_guess(place(), GuessIn(lat=0, lng=0)).place
    assert (revealed.name, revealed.type, revealed.city, revealed.country) == (
        "Chefchaouen", "Old town", "Chefchaouen", "Morocco")
    assert revealed.summary.startswith("A hillside medina")
    assert (revealed.location.lat, revealed.location.lng) == (35.171, -5.27)
    assert revealed.photo_credit and revealed.photo_credit_url


@pytest.mark.parametrize("guess", [
    "Valparaíso", "valparaiso", "  VALPARAISO! ", "Valparaiso, Chile", "Valparaso", "the Valparaíso", "Valpo",
])
def test_a_city_counts_by_name_or_alias_without_accents_case_or_a_small_typo(guess):
    assert service.city_matches(guess, "Valparaíso", ("Valpo",))


@pytest.mark.parametrize("guess", ["Santiago", "Chile", "Val", "", "   "])
def test_another_city_a_country_or_a_fragment_doesnt_count(guess):
    assert not service.city_matches(guess, "Valparaíso", ("Valpo",))


def test_short_names_must_match_exactly():
    assert service.city_matches("Rome", "Roma", ("Rome",))
    assert not service.city_matches("Rone", "Rome")


# ---- picking ----


def test_a_round_skips_places_the_player_saw_recently(monkeypatch):
    pool = [place("seen-1"), place("seen-2"), place("fresh")]
    monkeypatch.setattr(repo, "random_places", lambda db, start, limit, country=None: pool)
    assert service.pick_place(None, ["seen-1", "seen-2"], random.Random(1)).id == "fresh"


def test_once_everything_drawn_was_seen_a_seen_place_is_allowed_again(monkeypatch):
    monkeypatch.setattr(repo, "random_places", lambda db, start, limit, country=None: [place("a"), place("b")])
    assert service.pick_place(None, ["a", "b"], random.Random(1)).id == "a"


def test_an_empty_pool_is_an_error(monkeypatch):
    monkeypatch.setattr(repo, "random_places", lambda db, start, limit, country=None: [])
    with pytest.raises(GamePoolEmpty):
        service.pick_place(None, [], random.Random(1))


@pytest.mark.parametrize("url", [
    "https://example.com/photo.jpg",
    "http://upload.wikimedia.org/a.jpg",
    "https://upload.wikimedia.org.evil.com/a.jpg",
    "file:///etc/passwd",
])
def test_photos_are_only_fetched_from_the_pool_sources(monkeypatch, url):
    monkeypatch.setattr(service, "_round_place", lambda db, uid, round_id: ({}, place(photo_url=url)))
    with pytest.raises(GamePhotoUnavailable):
        service.round_photo_url(None, "uid", "r1")


@pytest.mark.parametrize("url", [
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/X.jpg",
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/8/85/X.jpg/1280px-X.jpg",
    "https://scontent-iad3-1.xx.fbcdn.net/m1/v/t6/abc.jpg",
])
def test_commons_and_mapillary_photos_are_fetched(monkeypatch, url):
    monkeypatch.setattr(service, "_round_place", lambda db, uid, round_id: ({}, place(photo_url=url)))
    assert service.round_photo_url(None, "uid", "r1") == url


# ---- learning from keeps and tosses ----


def test_a_kept_kind_weighs_more_a_tossed_one_less_and_neither_takes_over():
    taste = {"country": {"Morocco": {"keep": 1, "toss": 0}},
             "category": {"museum": {"keep": 0, "toss": 2}, "nature": {"keep": 40, "toss": 0}}}
    assert service.affinity(taste, "country", "Peru") == 1
    assert 1.6 < service.affinity(taste, "country", "Morocco") < 1.7
    assert 0.4 < service.affinity(taste, "category", "museum") < 0.6
    assert service.affinity(taste, "category", "nature") == service.MAX_WEIGHT
    assert service.affinity({"category": {"x": {"keep": 0, "toss": 50}}}, "category", "x") == service.MIN_WEIGHT


def test_changing_a_verdict_moves_its_count():
    kept = service.tally({}, place(category="nature"), "keep", 1)
    assert kept == {"country": {"Morocco": {"keep": 1, "toss": 0}}, "category": {"nature": {"keep": 1, "toss": 0}}}
    tossed = service.tally(service.tally(kept, place(category="nature"), "keep", -1), place(category="nature"),
                           "toss", 1)
    assert tossed["country"]["Morocco"] == {"keep": 0, "toss": 1}
    assert service.tally(kept, place(), None, -1) == kept  # no verdict before: nothing to take back


def test_draws_prefer_the_countries_and_kinds_the_player_keeps():
    liked, other = place("liked", country="Peru", category="nature"), place("other", country="Chad", category="museum")
    taste = {"country": {"Peru": {"keep": 2, "toss": 0}}, "category": {"museum": {"keep": 0, "toss": 2}}}
    rng = random.Random(7)
    picks = Counter(service.choose_place([liked, other], set(), taste, rng).id for _ in range(1000))
    assert picks["liked"] > 4 * picks["other"] > 0  # leaning, not locked


def test_some_draws_come_from_a_country_the_player_keeps_places_from(monkeypatch):
    asked: list = []

    def fake(db, start, limit, country=None):
        asked.append(country)
        return [place(f"p{len(asked)}", country=country or "Chad")]

    monkeypatch.setattr(repo, "random_places", fake)
    rng = random.Random(3)
    taste = {"country": {"Peru": {"keep": 3, "toss": 0}, "Chad": {"keep": 0, "toss": 1}}}
    for _ in range(200):
        service.pick_place(None, [], rng, taste)
    share = asked.count("Peru") / len(asked)
    assert 0.3 < share < 0.7 and "Chad" not in asked  # a tossed country is never drawn on purpose


def test_without_the_country_index_a_draw_by_country_finds_nothing_and_the_round_goes_on():
    from google.api_core.exceptions import FailedPrecondition

    class NoIndex:
        def where(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def limit(self, *a, **k):
            return self

        def stream(self):
            raise FailedPrecondition("The query requires an index.")

    class Db:
        def collection(self, name):
            return NoIndex()

    assert repo.random_places(Db(), 0.5, 20, country="Peru") == []
    with pytest.raises(FailedPrecondition):  # the plain draw needs no composite index: a failure there is real
        repo.random_places(Db(), 0.5, 20)


def test_with_no_keeps_yet_every_draw_is_from_the_whole_pool(monkeypatch):
    asked: list = []
    monkeypatch.setattr(repo, "random_places",
                        lambda db, start, limit, country=None: asked.append(country) or [place()])
    for _ in range(20):
        service.pick_place(None, [], random.Random(1), {})
    assert set(asked) == {None}


# ---- building the trip from the suitcase ----


def test_the_destination_is_the_city_with_the_most_keeps_and_a_tie_goes_to_the_latest():
    kyoto = [place(f"k{i}", city="Kyoto", country="Japan") for i in range(2)]
    osaka = [place(f"o{i}", city="Osaka", country="Japan") for i in range(2)]
    assert [p.id for p in game_trip.destination_places(kyoto + osaka)] == ["o1", "o0"]
    assert [p.id for p in game_trip.destination_places(osaka + kyoto + [place("k2", city="kyoto", country="Japan")])
            ] == ["k2", "k1", "k0"]


def test_must_visits_are_the_citys_keeps_then_the_rest_of_the_countrys():
    kept = [place("nara", city="Nara", country="Japan"), place("k0", city="Kyoto", country="Japan"),
            place("paris", city="Paris", country="France"), place("k1", city="Kyoto", country="Japan")]
    in_city = game_trip.destination_places(kept)
    assert [p.id for p in game_trip.must_visit_candidates(kept, in_city, 15)] == ["k1", "k0", "nara"]
    assert [p.id for p in game_trip.must_visit_candidates(kept, in_city, 2)] == ["k1", "k0"]


def test_styles_come_from_the_kinds_kept_more_than_tossed():
    taste = {"category": {"museum": {"keep": 3, "toss": 0}, "landmark": {"keep": 1, "toss": 0},
                          "worship": {"keep": 1, "toss": 0}, "nature": {"keep": 1, "toss": 2},
                          "restaurant": {"keep": 5, "toss": 0}}}  # meals count toward no style
    assert game_trip.favored_styles(taste, get_recommender_config()) == ["museums", "sightseeing"]
    assert game_trip.favored_styles({}, get_recommender_config()) == []


# ---- the routes, on the Firestore emulator ----


def pool_doc(p: GamePlace, rand: float) -> dict:
    return {
        "name": p.name, "summary": p.summary, "type": p.type, "city": p.city, "cityAliases": list(p.city_aliases),
        "country": p.country, "lat": p.lat, "lng": p.lng, "photoUrl": p.photo_url, "photoCredit": p.photo_credit,
        "photoCreditUrl": p.photo_credit_url, "streetViewImageId": p.street_view_image_id, "rand": rand,
        "category": p.category, "cityPlaceId": p.city_place_id,
    }


@pytest.fixture
def pool(emulator_db, monkeypatch):
    """A pool collection of this test's own. Returns a function that adds a place to it."""
    monkeypatch.setattr(repo, "GAME_PLACES", "gamePlaces_" + uuid.uuid4().hex[:10])

    def add(p: GamePlace, rand: float = 0.5) -> None:
        emulator_db.collection(repo.GAME_PLACES).document(p.id).set(pool_doc(p, rand))

    return add


@pytest.fixture
def player(api, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    assert api.post("/user", json={"username": unique_name}).status_code == 201
    return unique_uid


def test_a_round_says_nothing_about_its_place(api, pool, player):
    pool(place())
    res = api.post("/game/rounds")
    assert res.status_code == 201, res.text
    body = res.json()
    assert set(body) == {"roundId", "photoPath", "streetViewImageId"}
    assert body["photoPath"] == f"/game/rounds/{body['roundId']}/photo" and body["streetViewImageId"] == "123456"
    assert "Chefchaouen" not in res.text and "35.171" not in res.text and "wikimedia" not in res.text


def test_a_guess_is_scored_with_the_city_bonus_and_reveals_the_place(api, pool, player):
    pool(place())
    round_id = api.post("/game/rounds").json()["roundId"]
    res = api.post(f"/game/rounds/{round_id}/guess", json={"lat": 35.2, "lng": -5.3, "city": "Chaouen"})
    assert res.status_code == 200, res.text
    result = res.json()
    assert (result["distancePoints"], result["cityBonus"], result["points"], result["maxPoints"]) == (
        5000, 1000, 6000, 6000)
    assert result["cityCorrect"] is True and result["distanceKm"] < 25
    assert {k: result["place"][k] for k in ("placeId", "name", "type", "city", "country")} == {
        "placeId": "wd_Q1", "name": "Chefchaouen", "type": "Old town", "city": "Chefchaouen", "country": "Morocco"}
    assert result["place"]["summary"] and result["place"]["photoCredit"]


def test_a_round_is_guessed_once(api, pool, player):
    pool(place())
    round_id = api.post("/game/rounds").json()["roundId"]
    first = api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0})
    again = api.post(f"/game/rounds/{round_id}/guess", json={"lat": 35.171, "lng": -5.27, "city": "Chefchaouen"})
    assert first.status_code == 200
    assert again.status_code == 409 and again.json()["error"]["code"] == "GAME_ROUND_ALREADY_GUESSED"


def test_another_players_round_is_not_found(api, pool, player, unique_name):
    pool(place())
    round_id = api.post("/game/rounds").json()["roundId"]
    other = "uid-" + uuid.uuid4().hex[:12]
    api.as_user(make_user(other))
    assert api.post("/user", json={"username": unique_name + "_2"}).status_code == 201
    for res in (api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0}),
                api.get(f"/game/rounds/{round_id}/photo")):
        assert res.status_code == 404 and res.json()["error"]["code"] == "GAME_ROUND_NOT_FOUND"


def test_rounds_dont_repeat_a_place_while_others_are_left(api, pool, player):
    for i, rand in enumerate((0.2, 0.4, 0.6)):
        pool(place(f"p{i}"), rand)
    shown = []
    for _ in range(3):
        round_id = api.post("/game/rounds").json()["roundId"]
        shown.append(api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0}).json()["place"]["placeId"])
    assert sorted(shown) == ["p0", "p1", "p2"]


def test_an_empty_pool_is_a_503(api, pool, player):
    res = api.post("/game/rounds")
    assert res.status_code == 503 and res.json()["error"]["code"] == "GAME_POOL_EMPTY"


def test_the_photo_is_served_through_the_api(api, pool, player, monkeypatch):
    pool(place())
    fetched = []

    async def fake_fetch(url: str) -> tuple[bytes, str]:
        fetched.append(url)
        return b"\xff\xd8jpeg", "image/jpeg"

    monkeypatch.setattr(service, "fetch_photo", fake_fetch)
    round_id = api.post("/game/rounds").json()["roundId"]
    res = api.get(f"/game/rounds/{round_id}/photo")
    assert res.status_code == 200 and res.content == b"\xff\xd8jpeg"
    assert res.headers["content-type"] == "image/jpeg"
    assert fetched == ["https://upload.wikimedia.org/wikipedia/commons/a/ab/Chefchaouen.jpg"]


def test_deleting_a_players_game_data_removes_rounds_and_progress(emulator_db, api, pool, player):
    pool(place())
    api.post("/game/rounds")
    assert repo.load_seen(emulator_db, player) == ["wd_Q1"]
    repo.delete_for_user(emulator_db, player)
    assert repo.load_seen(emulator_db, player) == []
    assert list(emulator_db.collection("users").document(player).collection(repo.ROUNDS).stream()) == []


def play(api, keep: bool) -> str:
    """Start a round, guess it, keep or toss its place. Returns the place id."""
    round_id = api.post("/game/rounds").json()["roundId"]
    place_id = api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0}).json()["place"]["placeId"]
    res = api.put(f"/game/rounds/{round_id}/verdict", json={"keep": keep})
    assert res.status_code == 200, res.text
    return place_id


def test_a_place_is_kept_or_tossed_only_after_its_guess(api, pool, player):
    pool(place())
    round_id = api.post("/game/rounds").json()["roundId"]
    early = api.put(f"/game/rounds/{round_id}/verdict", json={"keep": True})
    assert early.status_code == 409 and early.json()["error"]["code"] == "GAME_ROUND_NOT_GUESSED"


def test_keeping_fills_the_suitcase_and_the_taste_and_changing_it_takes_both_back(
        emulator_db, api, pool, player):
    pool(place(category="nature"))
    round_id = api.post("/game/rounds").json()["roundId"]
    api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0})
    kept = api.put(f"/game/rounds/{round_id}/verdict", json={"keep": True}).json()
    assert kept == {"kept": True, "suitcaseSize": 1}
    assert api.put(f"/game/rounds/{round_id}/verdict", json={"keep": True}).json()["suitcaseSize"] == 1
    assert [p["name"] for p in api.get("/game/suitcase").json()["places"]] == ["Chefchaouen"]
    assert repo.load_progress(emulator_db, player).taste["category"]["nature"] == {"keep": 1, "toss": 0}

    tossed = api.put(f"/game/rounds/{round_id}/verdict", json={"keep": False}).json()
    assert tossed == {"kept": False, "suitcaseSize": 0}
    assert api.get("/game/suitcase").json()["places"] == []
    taste = repo.load_progress(emulator_db, player).taste
    assert taste["category"]["nature"] == {"keep": 0, "toss": 1} and taste["country"]["Morocco"] == {"keep": 0, "toss": 1}


def test_a_place_comes_out_of_the_suitcase_and_can_be_kept_again(emulator_db, api, pool, player):
    pool(place(category="nature"))
    round_id = api.post("/game/rounds").json()["roundId"]
    api.post(f"/game/rounds/{round_id}/guess", json={"lat": 0, "lng": 0})
    api.put(f"/game/rounds/{round_id}/verdict", json={"keep": True})
    place_id = api.get("/game/suitcase").json()["places"][0]["placeId"]

    assert api.delete(f"/game/suitcase/{place_id}").status_code == 204
    assert api.get("/game/suitcase").json()["places"] == []
    assert api.delete(f"/game/suitcase/{place_id}").status_code == 204  # already gone: fine
    # The keep still counts toward what comes up next.
    assert repo.load_progress(emulator_db, player).taste["category"]["nature"] == {"keep": 1, "toss": 0}

    # Keeping it again from the same round puts it back without counting it twice.
    assert api.put(f"/game/rounds/{round_id}/verdict", json={"keep": True}).json()["suitcaseSize"] == 1
    assert repo.load_progress(emulator_db, player).taste["category"]["nature"] == {"keep": 1, "toss": 0}


def test_the_whole_suitcase_can_be_emptied_and_the_taste_stays(emulator_db, api, pool, player):
    pool(place("a", category="nature"), 0.3)
    pool(place("b"), 0.6)
    play(api, keep=True)
    play(api, keep=True)
    assert len(api.get("/game/suitcase").json()["places"]) == 2
    assert api.delete("/game/suitcase").status_code == 204
    assert api.get("/game/suitcase").json()["places"] == []
    assert api.delete("/game/suitcase").status_code == 204  # already empty: fine
    progress = repo.load_progress(emulator_db, player)
    assert progress.kept == [] and progress.taste["category"]["nature"]["keep"] == 1 and len(progress.seen) == 2


def test_removing_from_the_suitcase_needs_a_plain_place_id(api, player):
    assert api.delete("/game/suitcase/bad%20id").status_code == 422


def test_a_new_round_keeps_the_suitcase(emulator_db, api, pool, player):
    pool(place("a"), 0.3)
    pool(place("b"), 0.6)
    first = play(api, keep=True)
    api.post("/game/rounds")
    progress = repo.load_progress(emulator_db, player)
    assert progress.kept == [first] and len(progress.seen) == 2 and progress.taste


BARCELONA_ID = place_id_for("Barcelona")


def barcelona(place_id: str, name: str, lat: float, lng: float, category: str) -> GamePlace:
    return place(place_id, name=name, city="Barcelona", city_aliases=(), country="Spain", lat=lat, lng=lng,
                 category=category, street_view_image_id=None)


@pytest.fixture
def fake_places(monkeypatch):
    async def fake():
        yield FakePlacesClient()

    async def no_check(payload, places_service=None) -> None:
        return None  # the stop is the fake's own city; the trip form's live check would call Geoapify

    app.dependency_overrides[get_places_client] = fake
    monkeypatch.setattr(trips_service, "verify_destination_trip", no_check)


TRIP = {"startDate": "2026-12-10", "endDate": "2026-12-12", "budget": 1500}


def test_the_suitcase_becomes_a_trip_to_the_most_kept_city(emulator_db, api, pool, player, fake_places):
    pool(barcelona("wd_Q48435", "Sagrada Família", 41.4036, 2.1744, "worship"), 0.1)
    pool(barcelona("wd_Q212867", "Park Güell", 41.4145, 2.1527, "park"), 0.2)
    pool(place("wd_Q243", name="Eiffel Tower", city="Paris", country="France", lat=48.8584, lng=2.2945,
               category="landmark"), 0.3)
    for _ in range(3):
        play(api, keep=True)

    res = api.post("/game/trip", json=TRIP)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["destination"] == "Barcelona, Spain"
    assert sorted(body["mustVisit"]) == ["Park Güell", "Sagrada Família"]
    assert body["styles"] == ["sightseeing", "nature"] and body["skipped"] == []

    trip = body["trip"]
    assert (trip["tripType"], trip["name"], trip["stops"][0]["placeId"]) == ("destination", "Trip to Barcelona",
                                                                            BARCELONA_ID)
    assert sorted(m["placeId"] for m in trip["mustVisit"]) == sorted(
        [poi_id("Sagrada Família"), poi_id("Park Güell")])  # found again on the map, so planning can load them
    assert trip["preferences"]["tripStyles"] == ["sightseeing", "nature"]
    assert trip["preferences"]["budget"] == 1500
    stored = emulator_db.collection("trips").document(trip["id"]).get().to_dict()
    assert [m["addedBy"] for m in stored["mustVisit"]] == [player, player]


def test_a_kept_place_the_map_doesnt_have_is_skipped_not_fatal(api, pool, player, fake_places):
    pool(barcelona("wd_Q48435", "Sagrada Família", 41.4036, 2.1744, "worship"), 0.1)
    pool(barcelona("wd_Q999", "Nowhere Café", 41.39, 2.17, "cafe"), 0.2)
    play(api, keep=True)
    play(api, keep=True)
    body = api.post("/game/trip", json=TRIP).json()
    assert body["mustVisit"] == ["Sagrada Família"]
    assert [(s["placeId"], s["reason"]) for s in body["skipped"]] == [
        ("wd_Q999", "We couldn't find Nowhere Café on the map.")]


def test_a_city_the_map_cant_find_is_a_422(api, pool, player, fake_places):
    pool(place(city="Atlantis", city_aliases=()))
    play(api, keep=True)
    res = api.post("/game/trip", json=TRIP)
    assert res.status_code == 422 and res.json()["error"]["code"] == "GAME_DESTINATION_NOT_FOUND"


def test_a_trip_needs_a_kept_place_and_dates_the_trip_form_would_take(api, pool, player, fake_places):
    pool(barcelona("wd_Q48435", "Sagrada Família", 41.4036, 2.1744, "worship"))
    empty = api.post("/game/trip", json=TRIP)
    assert empty.status_code == 422 and empty.json()["error"]["code"] == "GAME_SUITCASE_EMPTY"
    play(api, keep=False)
    assert api.post("/game/trip", json=TRIP).json()["error"]["code"] == "GAME_SUITCASE_EMPTY"  # tossed only
    play_again = api.post("/game/rounds").json()["roundId"]
    api.post(f"/game/rounds/{play_again}/guess", json={"lat": 0, "lng": 0})
    api.put(f"/game/rounds/{play_again}/verdict", json={"keep": True})
    backwards = api.post("/game/trip", json={**TRIP, "endDate": "2026-12-01"})
    assert backwards.status_code == 422
