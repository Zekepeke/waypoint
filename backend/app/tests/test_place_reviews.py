"""Reviewing the places of a trip (Sprint 3, Story 5): once a place is checked off, members give it 1-5 whole stars and
a written review; it shows with their username and the place's average, and only they can edit or delete it."""

from __future__ import annotations

import pytest

from app.tests.test_trip_album import FakeDb, _client
from app.tests.test_trip_checkoffs import _check, planned  # noqa: F401  (the fixture)
from app.tests.test_trip_travel import _clear_overrides, _finish, db  # noqa: F401  (fixtures)


def _review(db: FakeDb, key: str, uid: str = "owner", stars: object = 5, text: str = "Wonderful"):  # type: ignore[no-untyped-def]
    return _client(db, uid).put(f"/trips/t1/reviews/{key}", json={"stars": stars, "text": text})


def test_a_checked_off_place_is_reviewed_with_stars_text_and_username(planned):  # noqa: F811
    _check(planned, 1, "p1")
    res = _review(planned, "p1", "friend", 4, "  Worth the queue  ")
    assert res.status_code == 200, res.text
    [review] = res.json()["reviews"]
    assert (review["activityKey"], review["placeName"], review["day"]) == ("p1", "Belém Tower", 1)
    assert (review["uid"], review["username"], review["stars"], review["text"]) == ("friend", "f", 4, "Worth the queue")
    assert res.json()["places"]["p1"] == {"average": 4.0, "count": 1}


def test_any_place_on_the_groups_plan_can_be_rated_without_checking_it_off(planned):  # noqa: F811
    res = _review(planned, "p2", "friend", 4, "")  # day 2's, not open yet: rated at the end of the trip
    assert res.status_code == 200, res.text
    [review] = res.json()["reviews"]
    assert (review["placeName"], review["day"], review["stars"], review["text"]) == ("Alfama", 2, 4, "")


def test_a_place_on_no_plan_of_yours_cant_be_reviewed(planned):  # noqa: F811
    res = _review(planned, "nowhere")
    assert res.status_code == 409 and res.json()["error"]["code"] == "NOT_CHECKED_OFF"


def test_your_own_plan_check_off_lets_only_you_review_it(planned):  # noqa: F811
    _check(planned, 1, "p9", "friend", scope="mine")
    assert _review(planned, "p9", "friend").status_code == 200
    assert _review(planned, "p9", "owner").status_code == 409


@pytest.mark.parametrize("stars", [0, 6, 4.5, "5", None])
def test_stars_are_whole_and_from_one_to_five(planned, stars):  # noqa: F811
    _check(planned, 1, "p1")
    assert _review(planned, "p1", stars=stars).status_code == 422


@pytest.mark.parametrize("text", ["", "   "])
def test_stars_alone_are_a_rating(planned, text):  # noqa: F811
    res = _review(planned, "p1", text=text)
    assert res.status_code == 200 and res.json()["reviews"][0]["text"] == ""


def test_the_review_isnt_too_long(planned):  # noqa: F811
    assert _review(planned, "p1", text="x" * 2001).status_code == 422


def test_the_group_favorite_is_the_place_with_the_best_average(planned):  # noqa: F811
    _review(planned, "p1", "owner", 3)
    _review(planned, "p1", "friend", 4)
    _review(planned, "p2", "owner", 5)
    _review(planned, "p2", "friend", 5)
    places = _client(planned, "owner").get("/trips/t1/reviews").json()["places"]
    assert places == {"p1": {"average": 3.5, "count": 2}, "p2": {"average": 5.0, "count": 2}}
    assert max(places, key=lambda k: places[k]["average"]) == "p2"


def test_the_average_counts_every_member(planned):  # noqa: F811
    _check(planned, 1, "p1")
    _review(planned, "p1", "owner", 5)
    res = _review(planned, "p1", "friend", 2)
    assert res.json()["places"]["p1"] == {"average": 3.5, "count": 2}
    assert len(_client(planned, "owner").get("/trips/t1/reviews").json()["reviews"]) == 2


def test_editing_keeps_one_review_and_when_it_was_first_written(planned):  # noqa: F811
    _check(planned, 1, "p1")
    first = _review(planned, "p1", "friend", 3, "Fine").json()["reviews"][0]
    edited = _review(planned, "p1", "friend", 5, "Better the second look").json()
    [review] = edited["reviews"]
    assert (review["stars"], review["text"], review["createdAt"]) == (5, "Better the second look", first["createdAt"])


def test_you_delete_only_your_own(planned):  # noqa: F811
    _check(planned, 1, "p1")
    _review(planned, "p1", "friend", 4)
    # The owner has no review of their own to delete; the friend's is untouched.
    refused = _client(planned, "owner").delete("/trips/t1/reviews/p1")
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "PLACE_REVIEW_NOT_FOUND"
    assert len(_client(planned, "owner").get("/trips/t1/reviews").json()["reviews"]) == 1
    res = _client(planned, "friend").delete("/trips/t1/reviews/p1")
    assert res.status_code == 200 and res.json() == {"reviews": [], "places": {}}


def test_someone_not_on_the_trip_cant_read_or_write_reviews(planned):  # noqa: F811
    _check(planned, 1, "p1")
    assert _client(planned, "stranger").get("/trips/t1/reviews").status_code in (403, 404)
    assert _review(planned, "p1", "stranger").status_code in (403, 404)


def test_a_completed_trip_takes_no_more_reviews(planned):  # noqa: F811
    _check(planned, 1, "p1")
    _review(planned, "p1", "friend", 4)
    for day in range(1, 6):
        _finish(planned, day)
    assert _client(planned, "owner").get("/trips/t1").json()["status"] == "completed"
    assert _review(planned, "p1", "friend", 5).json()["error"]["code"] == "TRIP_ENDED"
    assert _client(planned, "friend").delete("/trips/t1/reviews/p1").status_code == 409
    assert _client(planned, "friend").get("/trips/t1/reviews").json()["reviews"][0]["stars"] == 4


# --- Each member's one favorite activity, with their rating of the trip ---

def _rate_trip(db: FakeDb, uid: str, favorite: object = None, stars: int = 5):  # type: ignore[no-untyped-def]
    body: dict[str, object] = {"stars": stars}
    if favorite is not None:
        body["favoriteKey"] = favorite
    return _client(db, uid).put("/trips/t1/trip-review", json=body)


def test_each_member_picks_one_favorite_and_the_group_sees_the_tally(planned):  # noqa: F811
    assert _rate_trip(planned, "owner", "p2").status_code == 200
    res = _rate_trip(planned, "friend", "p1")
    assert res.status_code == 200, res.text
    mine = res.json()["mine"]
    assert (mine["favoriteKey"], mine["favoriteName"], mine["favoriteDay"]) == ("p1", "Belém Tower", 1)
    res = _rate_trip(planned, "friend", "p2")  # changing it: still one favorite each
    favorites = res.json()["favorites"]
    assert favorites == {"p2": {"name": "Alfama", "day": 2, "count": 2, "uids": ["owner", "friend"]}}


def test_a_favorite_is_one_of_the_trips_activities(planned):  # noqa: F811
    res = _rate_trip(planned, "owner", "nowhere")
    assert res.status_code == 409 and res.json()["error"]["code"] == "NOT_CHECKED_OFF"
    assert _rate_trip(planned, "owner", "bad key!").status_code == 422
    assert _rate_trip(planned, "friend", "p9").status_code == 409  # only on their own plan, not checked off yet
    _check(planned, 1, "p9", "friend", scope="mine")
    assert _rate_trip(planned, "friend", "p9").json()["mine"]["favoriteName"] == "Surf lesson"


def test_no_favorite_is_fine(planned):  # noqa: F811
    body = _rate_trip(planned, "owner").json()
    assert body["mine"]["favoriteKey"] is None and body["favorites"] == {}
