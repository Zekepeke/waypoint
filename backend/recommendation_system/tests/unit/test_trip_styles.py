"""A trip's styles worked out from its plan (trip_styles.derive_styles), for Browse Trips."""

import pytest

from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.schemas import Activity, Day
from recommendation_system.trip_styles import derive_styles


def plan(*categories: str, meals: int = 0) -> list[Day]:
    acts = [Activity(place_id=f"p{i}", name=f"Place {i}", category=c, start_time="10:00", end_time="11:00")
            for i, c in enumerate(categories)]
    acts += [Activity(name="Lunch", category="restaurant", start_time="12:00", end_time="13:00", is_meal=True)
             for _ in range(meals)]
    return [Day(date="2026-06-01", day_index=0, kind="explore", stop_name="Here", activities=acts)]


@pytest.fixture(scope="module")
def config() -> RecommenderConfig:
    return get_recommender_config()


def test_a_museum_heavy_plan_is_museums_then_sightseeing(config):
    assert derive_styles(plan("museum", "museum", "museum", "art", "landmark", "landmark"), config) == [
        "museums", "sightseeing"]


def test_meals_dont_make_every_trip_a_food_trip(config):
    assert derive_styles(plan("park", "nature", "park", "nature", meals=12), config) == ["nature"]


def test_food_comes_from_markets(config):
    assert derive_styles(plan("market", "market", "market", "landmark", "museum"), config)[0] == "food"


def test_broad_styles_never_tie_with_the_specific_ones(config):
    styles = derive_styles(plan("landmark", "landmark", "worship", "viewpoint"), config)
    assert styles == ["sightseeing"]  # not also landmarks, history, cities, roadside


def test_at_most_three_styles(config):
    styles = derive_styles(plan("museum", "museum", "park", "park", "beach", "beach", "market", "market"), config)
    assert len(styles) == 3


def test_a_plan_too_small_to_say_has_none(config):
    assert derive_styles(plan("museum", "museum", "museum"), config) == []
    assert derive_styles([], config) == []


def test_hand_written_visits_without_place_ids_count(config):
    days = plan("nature", "nature", "park", "landmark")
    for a in days[0].activities:
        a.place_id = None
    assert derive_styles(days, config) == ["nature", "sightseeing"]


def test_the_category_map_only_names_real_categories_and_styles():
    with pytest.raises(ValueError, match="inferred_styles"):
        RecommenderConfig.model_validate({**get_recommender_config().model_dump(), "inferred_styles": {"museum": "nope"}})
