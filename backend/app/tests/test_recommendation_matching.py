"""Suggested for You's matching (app/services/browse.py: taste_of, suggest): which listed trips a traveler is shown,
in what order, and what's never shown. Also what a trip spends a day (recommendation_system.budget.daily_cost_usd),
kept on the trip so trips can be matched to what a traveler's own trips cost."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from unittest.mock import MagicMock

import pytest

from app.schemas.trips import BrowseTripOut, TripOut
from app.schemas.users import UserOut, UserPreferences
from app.services import browse
from app.services.trips import browse_out
from recommendation_system.budget.summary import daily_cost_usd, plan_is_priced
from recommendation_system.schemas import Activity, Day

T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _me(**prefs: Any) -> UserOut:
    return UserOut(uid="me", username="me", email="me@example.com", auth_provider="password", created_at=T0,
                   preferences=UserPreferences(**prefs))


def _listed(i: int, *, styles: list[str], pace: str = "moderate", trip_type: str = "destination",
            where: str = "Lisbon, Portugal", daily_cost: Optional[float] = None, age_h: int = 0) -> BrowseTripOut:
    # A 5-day trip: `daily_cost` is what it costs a day all in (its card's price over its days).
    return BrowseTripOut(id=f"t{i}", name=f"Trip {i}", trip_type=trip_type, start_date=date(2000, 1, 3),
                         end_date=date(2000, 1, 7), destination_summary=where, pace=pace, styles=styles,
                         cost_usd=daily_cost * 5 if daily_cost is not None else None,
                         updated_at=T0 - timedelta(hours=age_h))


def _own(i: int, *, styles: Optional[list[str]] = None, pace: Optional[str] = None, trip_type: str = "destination",
         daily_cost: Optional[float] = None, budget: Optional[float] = None, days: int = 5) -> TripOut:
    return TripOut.model_validate({
        "id": f"mine{i}", "name": f"Mine {i}", "tripType": trip_type, "startDate": "2026-06-01",
        "endDate": (date(2026, 6, 1) + timedelta(days=days - 1)).isoformat(), "isRoundTrip": False,
        "visibility": "private", "destinationSummary": "Somewhere",
        "preferences": {"styles": styles or [], "tripStyles": styles or [], "pace": pace or "moderate", "budget": budget},
        "tripMembers": {"me": {"userId": "me", "username": "me", "role": "owner", "joinedAt": T0}},
        "costUsd": daily_cost * days if daily_cost is not None else None, "createdAt": T0, "updatedAt": T0,
    })


def _ids(picks: list[tuple[BrowseTripOut, str]]) -> list[str]:
    return [trip.id for trip, _ in picks]


# --- Matching: which trips, in what order ---

def test_more_of_the_styles_they_like_ranks_higher():
    taste = browse.taste_of(_me(styles=["food", "museums"]), [])
    picks = browse.suggest([_listed(1, styles=["food"]), _listed(2, styles=["food", "museums"])], taste)
    assert _ids(picks) == ["t2", "t1"]


def test_a_style_from_the_profile_counts_more_than_one_from_a_single_trip():
    taste = browse.taste_of(_me(styles=["museums"]), [_own(1, styles=["food"])])
    picks = browse.suggest([_listed(1, styles=["food"]), _listed(2, styles=["museums"])], taste)
    assert _ids(picks) == ["t2", "t1"]


def test_the_same_pace_breaks_a_tie():
    taste = browse.taste_of(_me(styles=["food"], pacing="relaxed"), [])
    picks = browse.suggest([_listed(1, styles=["food"], pace="packed"), _listed(2, styles=["food"], pace="relaxed")],
                           taste)
    assert _ids(picks) == ["t2", "t1"]
    assert picks[0][1] == "Because you like food and travel at a relaxed pace"


def test_the_kind_of_trip_they_plan_most_breaks_a_tie():
    taste = browse.taste_of(_me(styles=["food"]), [_own(1, trip_type="road_trip"), _own(2, trip_type="road_trip")])
    picks = browse.suggest([_listed(1, styles=["food"]), _listed(2, styles=["food"], trip_type="road_trip")], taste)
    assert _ids(picks) == ["t2", "t1"]


def test_trips_sharing_no_style_they_like_arent_suggested():
    taste = browse.taste_of(_me(styles=["food"]), [])
    assert browse.suggest([_listed(1, styles=["beaches"]), _listed(2, styles=[])], taste) == []


def test_with_equal_scores_the_newest_comes_first():
    taste = browse.taste_of(_me(styles=["food"]), [])
    picks = browse.suggest([_listed(1, styles=["food"], age_h=5), _listed(2, styles=["food"], age_h=1)], taste)
    assert _ids(picks) == ["t2", "t1"]


# --- Exclusions: never shown ---

def test_their_own_trips_are_never_suggested():
    mine = _own(1, styles=["food"])
    listed = _listed(1, styles=["food"]).model_copy(update={"id": mine.id})
    taste = browse.taste_of(_me(styles=["food"]), [mine])
    assert _ids(browse.suggest([listed, _listed(2, styles=["food"])], taste)) == ["t2"]


@pytest.mark.parametrize("where", ["Paris, France", "A week in paris and Lyon", "Paris"])
def test_trips_to_a_place_they_excluded_are_never_suggested(where):
    taste = browse.taste_of(_me(styles=["food"], excluded_locations=[{"placeId": "osm_paris", "name": "Paris"}]), [])
    assert browse.suggest([_listed(1, styles=["food"], where=where)], taste) == []


def test_an_excluded_place_matches_whole_words_only():
    taste = browse.taste_of(_me(styles=["food"], excluded_locations=[{"placeId": "osm_rome", "name": "Rome"}]), [])
    assert _ids(browse.suggest([_listed(1, styles=["food"], where="Romeoville, Illinois")], taste)) == ["t1"]


def test_trips_built_around_an_excluded_style_are_never_suggested():
    taste = browse.taste_of(_me(styles=["food"], excluded_styles=["nightlife"]), [])
    assert browse.suggest([_listed(1, styles=["nightlife", "food"])], taste) == []


def test_an_excluded_style_on_the_side_counts_against_a_trip():
    taste = browse.taste_of(_me(styles=["food"], excluded_styles=["nightlife"]), [])
    picks = browse.suggest([_listed(1, styles=["food", "nightlife"]), _listed(2, styles=["food"], age_h=3)], taste)
    assert _ids(picks) == ["t2"]  # food (2) - nightlife (3) is no match at all


def test_an_excluded_style_is_never_a_liked_one_even_from_their_trips():
    taste = browse.taste_of(_me(excluded_styles=["food"]), [_own(1, styles=["food"])])
    assert "food" not in taste.styles
    assert browse.suggest([_listed(1, styles=["museums", "food"])], taste) == []


def test_the_curated_stand_ins_keep_the_exclusions_too():
    taste = browse.taste_of(_me(excluded_styles=["nightlife"], excluded_locations=[{"placeId": "p", "name": "Ibiza"}]),
                            [_own(1)])
    trips = [_listed(1, styles=["nightlife"]), _listed(2, styles=["food"], where="Ibiza, Spain"),
             _listed(3, styles=["food"]).model_copy(update={"id": "mine1"}), _listed(4, styles=["beaches"])]
    assert _ids(browse.starters(trips, taste)) == ["t4"]


# --- Spending: trips that cost about what theirs do ---

def test_their_usual_daily_cost_is_the_middle_of_their_trips():
    trips = [_own(1, daily_cost=80), _own(2, daily_cost=120), _own(3, daily_cost=900)]  # one lavish trip
    assert browse.usual_daily_cost(trips) == 120


def test_a_trip_without_a_plans_cost_counts_its_budget_per_day_all_in_too():
    assert browse.usual_daily_cost([_own(1, budget=1000, days=5)]) == 200
    assert browse.usual_daily_cost([_own(1)]) is None  # neither: cost plays no part
    # The plan's total wins over the budget.
    assert browse.usual_daily_cost([_own(1, budget=9000, daily_cost=90), _own(2, budget=200, daily_cost=110)]) == 100


def test_flights_and_places_to_stay_count_in_what_a_trip_costs():
    """A cheap trip on the ground but with long flights isn't a cheap trip: it's matched by what it costs all in."""
    own = [_own(1, daily_cost=400)]  # their trips: $400 a day all in
    taste = browse.taste_of(_me(styles=["food"]), own)
    near = _listed(1, styles=["food"], daily_cost=380, age_h=1)
    ground_only = _listed(2, styles=["food"], daily_cost=60)  # cheap only if its flights and hotels didn't count
    assert [t.id for t, _ in browse.suggest([ground_only, near], taste)][0] == "t1"


@pytest.mark.parametrize(("trip", "usual", "closeness"), [
    (100, 100, 1.0),
    (300, 100, 0.0),  # three times as much
    (100 / 3, 100, 0.0),  # a third as much: as far
    (900, 100, 0.0),
    (None, 100, 0.0),
    (100, None, 0.0),
])
def test_cost_closeness(trip, usual, closeness):
    assert browse.cost_closeness(trip, usual) == pytest.approx(closeness, abs=1e-9)


def test_twice_and_half_as_much_are_equally_far():
    assert browse.cost_closeness(200, 100) == pytest.approx(browse.cost_closeness(50, 100))
    assert 0 < browse.cost_closeness(200, 100) < browse.cost_closeness(140, 100) < 1


def test_a_trip_costing_about_what_theirs_do_ranks_higher():
    taste = browse.taste_of(_me(styles=["food"]), [_own(1, daily_cost=90), _own(2, daily_cost=110)])
    trips = [_listed(1, styles=["food"], daily_cost=600), _listed(2, styles=["food"], daily_cost=40, age_h=1),
             _listed(3, styles=["food"], daily_cost=105, age_h=2)]
    picks = browse.suggest(trips, taste)
    assert _ids(picks)[0] == "t3"
    assert picks[0][1].endswith("spend about this much a day on your trips")
    assert "spend about" not in picks[1][1]


def test_cost_never_outweighs_a_style_they_like_more():
    taste = browse.taste_of(_me(styles=["food", "museums"]), [_own(1, daily_cost=100)])
    picks = browse.suggest([_listed(1, styles=["food"], daily_cost=100),
                            _listed(2, styles=["food", "museums"], daily_cost=700)], taste)
    assert _ids(picks) == ["t2", "t1"]


def test_cost_alone_is_never_a_match():
    taste = browse.taste_of(_me(styles=["food"]), [_own(1, daily_cost=100)])
    assert browse.suggest([_listed(1, styles=["beaches"], daily_cost=100)], taste) == []


def test_without_costs_of_their_own_trips_are_ranked_as_before():
    taste = browse.taste_of(_me(styles=["food"]), [])
    assert taste.daily_cost is None
    picks = browse.suggest([_listed(1, styles=["food"], daily_cost=600), _listed(2, styles=["food"], daily_cost=90,
                                                                              age_h=1)], taste)
    assert _ids(picks) == ["t1", "t2"]  # newest first


# --- What a trip spends a day, and where it's kept ---

def _day(d: int, *costs: Optional[float], kind: str = "explore") -> Day:
    return Day(date=date(2026, 6, d), day_index=d - 1, kind=kind, stop_name="Lisbon", activities=[
        Activity(place_id=f"p{d}{i}", name=f"Visit {i}", category="museum", start_time="10:00", end_time="11:00",
                 estimated_cost_usd=c) for i, c in enumerate(costs)])


def test_a_plans_daily_cost_is_its_visits_and_meals_and_getting_around_per_planned_day():
    days = [_day(1, 20, 30), _day(2, 10), _day(3, kind="departure")]  # the way home isn't a day of spending
    assert daily_cost_usd(days, 12.5) == pytest.approx((20 + 30 + 10) / 2 + 12.5)


def test_a_plan_without_costs_has_no_daily_cost():
    days = [_day(1, 20, None)]
    assert not plan_is_priced(days)
    assert daily_cost_usd(days, 10) is None
    assert daily_cost_usd([], 10) is None


def test_a_trips_card_shows_its_all_in_price_and_never_its_spend_on_the_ground():
    trip = _own(1, daily_cost=140.0, days=5).model_copy(update={
        "is_public": True, "is_shared_on_homepage": True, "daily_cost_usd": 55.0})
    out = browse_out(trip)
    assert out.cost_usd == 700.0  # the price on its card: flights and places to stay included
    assert out.daily_cost_usd == 55.0
    assert "dailyCostUsd" not in out.model_dump(by_alias=True)
    assert "dailyCostUsd" not in out.model_dump_json(by_alias=True)


def test_a_legacy_plan_read_back_gets_its_daily_cost_kept():
    from recommendation_system.api import service
    from recommendation_system.config import get_recommender_config

    db = MagicMock()
    latest = MagicMock(exists=True)
    latest.to_dict.return_value = {"status": "complete", "transitPerDayUsd": 10.0, "stops": []}
    db.collection.return_value.document.return_value.collection.return_value.document.return_value.get.return_value = latest
    service.remember_trip_styles(db, "trip-1", [_day(1, 20, 30)], get_recommender_config())
    written = db.collection.return_value.document.return_value.update.call_args.args[0]
    assert written["dailyCostUsd"] == pytest.approx(60.0)


# --- Hotel and flight choices never count: they're easily changed on any trip ---

def _own_with(i: int, **prefs: Any) -> TripOut:
    trip = _own(i, styles=["food"], daily_cost=100)
    return trip.model_copy(update={"preferences": trip.preferences.model_copy(update=prefs)})


def test_hotel_and_airline_choices_on_their_trips_change_nothing():
    listed = [_listed(1, styles=["food"], daily_cost=100), _listed(2, styles=["food"], daily_cost=300, age_h=1),
              _listed(3, styles=["food"], trip_type="road_trip", age_h=2)]
    plain = browse.suggest(listed, browse.taste_of(_me(styles=["food"]), [_own(1, styles=["food"], daily_cost=100)]))
    choosy = browse.suggest(listed, browse.taste_of(_me(styles=["food"]), [_own_with(
        1, accommodations=["hostel"], excluded_accommodations=["hotel"], preferred_airlines=["TAP"],
        excluded_airlines=["Ryanair"], suggest_hotels=False, suggest_transport=False)]))
    assert choosy == plain


def test_hotel_and_airline_choices_in_the_profile_change_nothing():
    listed = [_listed(1, styles=["food"]), _listed(2, styles=["food"], age_h=1)]
    plain = browse.suggest(listed, browse.taste_of(_me(styles=["food"]), []))
    choosy = browse.suggest(listed, browse.taste_of(_me(
        styles=["food"], accommodations=["luxury hotel"], excluded_accommodations=["hostel"],
        preferred_airlines=["Delta"], excluded_airlines=["Spirit"], suggest_hotels=False, suggest_transport=False), []))
    assert choosy == plain


def test_the_kind_of_trip_still_counts():
    taste = browse.taste_of(_me(styles=["food"]), [_own(1, trip_type="road_trip"), _own(2, trip_type="road_trip")])
    picks = browse.suggest([_listed(1, styles=["food"]), _listed(2, styles=["food"], trip_type="road_trip", age_h=1)],
                           taste)
    assert [t.id for t, _ in picks] == ["t2", "t1"]
    assert "often plan road trips" in picks[0][1]


def test_a_plans_total_counts_its_flights_and_places_to_stay():
    from recommendation_system.budget.summary import total_cost_usd
    from recommendation_system.schemas import BudgetSummary, TransportCost

    summary = BudgetSummary(total_usd=0, transport=TransportCost(kind="flight", usd=700), activities_usd=24,
                            meals_usd=20, local_transit_usd=30, lodging_estimate_usd=240)
    assert total_cost_usd(summary) == 24 + 20 + 30 + 240 + 700
    off = summary.model_copy(update={"transport": TransportCost(kind="none"),
                                     "transport_estimate": TransportCost(kind="flight", usd=500)})
    assert total_cost_usd(off) == 24 + 20 + 30 + 240 + 500  # travel not suggested: its estimate still counts
    # The traveler's share of a room, priced (the trip's hotel) or estimated, is counted once, as lodging_usd.
    assert total_cost_usd(summary.model_copy(update={"lodging_usd": 180, "lodging_included": True})) == \
        24 + 20 + 30 + 180 + 700
    assert total_cost_usd(None) is None
