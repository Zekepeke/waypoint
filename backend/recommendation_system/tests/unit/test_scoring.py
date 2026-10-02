from typing import Any

import pytest

from recommendation_system.domain import Candidate, LatLng, Place
from recommendation_system.scoring import components, score_candidates, select_top


def candidate(config, place_id: str = "p1", **place_kw: Any) -> Candidate:
    kw: dict[str, Any] = {
        "name": place_id, "location": LatLng(41.39, 2.17), "types": ("museum",), "primary_type": "museum",
        "rating": 4.6, "user_rating_count": 5000,
    }
    kw.update(place_kw)
    place = Place(id=place_id, **kw)
    return Candidate(place=place, category=config.category_of(place.primary_type, place.types), segment="stop:0",
                     stop_index=0, distance_from_center_km=1.0, area_radius_km=10.0)


def test_matching_well_rated_place_scores_high_and_explains_why(config):
    [sc] = score_candidates([candidate(config)], ["museums"], config)
    assert sc.score > 3.25  # strong, though not a headline sight (prominence 0)
    assert sc.status == "suggested"
    assert set(sc.breakdown) == {"style", "quality", "popularity", "prominence", "proximity"}
    assert "Matches your Museums preference" in sc.reasons
    assert any("★" in r for r in sc.reasons)


def test_unmatched_poorly_rated_place_falls_below_threshold(config):
    poor = candidate(config, types=("bowling_alley",), primary_type="bowling_alley", rating=2.1,
                     user_rating_count=900)
    poor.distance_from_center_km = 9.5
    [sc] = score_candidates([poor], ["museums"], config)
    assert sc.score < config.scoring.threshold
    assert sc.status == "below_threshold"


def test_score_exactly_at_threshold_is_eligible(config, monkeypatch):
    monkeypatch.setattr(components, "quality", lambda c, cfg: 0.0)
    monkeypatch.setattr(components, "popularity", lambda c, cfg: 0.0)
    monkeypatch.setattr(components, "proximity", lambda c: 0.0)
    style = config.scoring.threshold / 5 / config.scoring.weights.style
    monkeypatch.setattr(components, "style_match", lambda c, s, cfg: (style, None))
    [sc] = score_candidates([candidate(config)], ["museums"], config)
    assert sc.score == pytest.approx(config.scoring.threshold)
    assert sc.status == "suggested"


def test_meal_spots_are_eligible_whatever_the_styles(config):
    restaurant = candidate(config, "r", types=("restaurant",), primary_type="restaurant")
    [sc] = score_candidates([restaurant], ["museums"], config)
    assert "style" not in sc.breakdown  # meals have their own profile (meal_scoring)
    assert sc.status == "suggested"


def restaurant(config, place_id: str, cuisine: str = "restaurant", local_pick: bool = False, **kw: Any) -> Candidate:
    kw.setdefault("types", (cuisine, "restaurant", "food"))
    c = candidate(config, place_id, primary_type=cuisine, **kw)
    c.local_pick = local_pick
    return c


def test_local_cuisine_comes_from_the_local_food_searches(config):
    picks = [restaurant(config, f"tapas{i}", "spanish_restaurant", local_pick=True) for i in range(4)]
    picks.append(restaurant(config, "sushi", "japanese_restaurant", local_pick=True))
    assert components.local_cuisines(picks, config) == {"stop:0": {"spanish_restaurant"}}


def test_local_food_beats_a_famous_tourist_chain(config):
    """The Hard Rock Cafe problem: huge review count, middling rating, nothing local about it."""
    picks = [restaurant(config, f"pick{i}", "spanish_restaurant", local_pick=True) for i in range(3)]
    hard_rock = restaurant(config, "Hard Rock Cafe", "american_restaurant", rating=4.2, user_rating_count=25000,
                           types=("american_restaurant", "restaurant", "tourist_attraction"))
    tapas_bar = restaurant(config, "tapas bar", "spanish_restaurant", rating=4.6, user_rating_count=1800)
    by_id = {sc.place.id: sc for sc in score_candidates(picks + [hard_rock, tapas_bar], ["museums"], config)}
    assert by_id["tapas bar"].score > by_id["Hard Rock Cafe"].score
    assert by_id["pick0"].score > by_id["tapas bar"].score  # recommended by the food searches too
    assert by_id["pick0"].score > 4.0
    assert "Local cuisine: Spanish" in by_id["tapas bar"].reasons


def test_chains_with_several_branches_rank_below_independent_spots(config):
    branches = [restaurant(config, f"b{i}", name="Burger Spot", rating=4.5) for i in range(3)]
    solo = restaurant(config, "solo", name="Casa Pepe", rating=4.5)
    by_id = {sc.place.id: sc for sc in score_candidates(branches + [solo], ["museums"], config)}
    assert by_id["b0"].breakdown["independent"] == 0.0
    assert by_id["solo"].score > by_id["b0"].score


def test_ranks_follow_score(config):
    a = candidate(config, "a", rating=4.9)
    b = candidate(config, "b", rating=3.5)
    scored = score_candidates([b, a], ["museums"], config)
    assert [sc.place.id for sc in scored] == ["a", "b"]
    assert [sc.rank for sc in scored] == [1, 2]


def test_selection_spreads_categories_across_days(config):
    museums = [candidate(config, f"m{i}", rating=4.8) for i in range(6)]
    parks = [candidate(config, f"p{i}", types=("park",), primary_type="park", rating=4.4) for i in range(6)]
    scored = score_candidates(museums + parks, ["museums", "parks"], config)
    picked = select_top(scored, capacity=4, days=2, config=config)
    assert sorted(sc.category for sc in picked) == ["museum", "museum", "park", "park"]


def test_activities_matching_no_chosen_style_are_never_eligible(config):
    cinema_like = candidate(config, "mall", types=("shopping_mall",), primary_type="shopping_mall", rating=4.8,
                            user_rating_count=50000)
    [sc] = score_candidates([cinema_like], ["museums"], config)
    assert sc.breakdown["style"] == 0
    assert sc.status == "below_threshold"  # popular, but not what the traveler asked for


def test_headline_sights_are_boosted_and_always_in_play(config):
    park = candidate(config, "Park Güell", types=("park",), primary_type="park")
    park.landmark = True
    plain = candidate(config, "Some Park", types=("park",), primary_type="park")
    by_id = {sc.place.id: sc for sc in score_candidates([park, plain], ["museums"], config)}
    assert by_id["Park Güell"].status == "suggested"  # no style match, but a top sight
    assert by_id["Park Güell"].reasons[0] == "One of the area's top sights"
    assert by_id["Park Güell"].score > by_id["Some Park"].score


@pytest.mark.parametrize("primary, types, expected", [
    ("italian_restaurant", ("italian_restaurant", "restaurant"), "restaurant"),
    ("breakfast_restaurant", ("breakfast_restaurant", "restaurant"), "cafe"),
    ("hotel", ("hotel", "lodging", "restaurant"), "lodging"),  # a hotel is not a meal spot
    ("church", ("church", "tourist_attraction"), "worship"),
])
def test_categories(config, primary, types, expected):
    assert config.category_of(primary, types) == expected
