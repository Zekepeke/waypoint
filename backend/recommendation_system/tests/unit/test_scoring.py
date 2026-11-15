from typing import Any

import pytest

from recommendation_system.domain import Candidate, LatLng, Place
from recommendation_system.scoring import components, score_candidates, select_top


def candidate(config, place_id: str = "p1", **place_kw: Any) -> Candidate:
    kw: dict[str, Any] = {
        "name": place_id, "location": LatLng(41.39, 2.17), "types": ("museum",), "primary_type": "museum",
        "notability": 25, "wikidata": "Q1", "website": "https://example.com", "country_code": "es",
    }
    kw.update(place_kw)
    place = Place(id=place_id, **kw)
    return Candidate(place=place, category=config.category_of(place.primary_type, place.types), segment="stop:0",
                     stop_index=0, distance_from_center_km=1.0, area_radius_km=10.0)


def test_matching_notable_place_scores_high_and_explains_why(config):
    [sc] = score_candidates([candidate(config)], ["museums"], config)
    assert sc.score > 3.0  # strong, though not a headline sight (prominence 0)
    assert sc.status == "suggested"
    assert set(sc.breakdown) == {"style", "notability", "prominence", "completeness", "proximity"}  # no ratings
    assert sc.reasons[0] == "Matches your Museums preference"  # the preference line always comes first
    assert "Widely known beyond the area" in sc.reasons


def test_ratings_carry_no_weight_by_default(config):
    """No open source has star ratings; until one is added they must not move scores."""
    rated = candidate(config, "rated", rating=4.9, user_rating_count=50000)
    unrated = candidate(config, "unrated")
    by_id = {sc.place.id: sc for sc in score_candidates([rated, unrated], ["museums"], config)}
    assert by_id["rated"].score == by_id["unrated"].score


def test_unmatched_obscure_place_falls_below_threshold(config):
    poor = candidate(config, types=("bowling_alley",), primary_type="bowling_alley", notability=0, wikidata=None,
                     website=None)
    poor.distance_from_center_km = 9.5
    [sc] = score_candidates([poor], ["museums"], config)
    assert sc.score < config.scoring.threshold
    assert sc.status == "below_threshold"


def test_an_undocumented_style_match_is_not_enough(config):
    """A parish church with nothing but a name in OSM matches "sightseeing" but shouldn't fill a day."""
    church = candidate(config, "church", types=("church",), primary_type="church", notability=0, wikidata=None,
                       website=None)
    church.distance_from_center_km = 5.0
    [sc] = score_candidates([church], ["sightseeing"], config)
    assert sc.breakdown["style"] == 1.0
    assert sc.status == "below_threshold"


def test_score_exactly_at_threshold_is_eligible(config, monkeypatch):
    monkeypatch.setattr(components, "notability", lambda c, cap: 0.0)
    monkeypatch.setattr(components, "completeness", lambda c: 0.0)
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


def restaurant(config, place_id: str, cuisine: str = "restaurant", **kw: Any) -> Candidate:
    kw.setdefault("types", (cuisine, "restaurant"))
    kw.setdefault("notability", 0)
    kw.setdefault("wikidata", None)
    return candidate(config, place_id, primary_type=cuisine, **kw)


def test_local_cuisine_is_the_countrys_own_food(config):
    spots = [restaurant(config, f"tapas{i}", "tapas_restaurant") for i in range(2)]
    spots += [restaurant(config, "sushi", "japanese_restaurant"), restaurant(config, "paella", "spanish_restaurant")]
    assert components.local_cuisines(spots, config) == {"stop:0": {"tapas_restaurant", "spanish_restaurant"}}
    # Elsewhere, Spanish food is foreign.
    tokyo = [restaurant(config, "tapas tokyo", "spanish_restaurant", country_code="jp")]
    assert components.local_cuisines(tokyo, config) == {}


def test_local_food_beats_a_famous_tourist_chain(config):
    """The Hard Rock Cafe problem: famous, well documented, nothing local about it."""
    hard_rock = restaurant(config, "Hard Rock Cafe", "american_restaurant", brand="Hard Rock Cafe", notability=12,
                           wikidata="Q1", opening_periods=[{"open": {"day": 0, "hour": 0, "minute": 0}}])
    tapas_bar = restaurant(config, "tapas bar", "spanish_restaurant")
    famous_local = restaurant(config, "Els Quatre Gats", "spanish_restaurant", notability=8, wikidata="Q2")
    by_id = {sc.place.id: sc for sc in score_candidates([hard_rock, tapas_bar, famous_local], ["museums"], config)}
    assert by_id["tapas bar"].score > by_id["Hard Rock Cafe"].score
    assert by_id["Els Quatre Gats"].score > by_id["tapas bar"].score  # famous for Wikipedia too
    assert by_id["tapas bar"].reasons[0] == "Planned as a meal stop: local Spanish cuisine"
    assert "A well-known local spot" in by_id["Els Quatre Gats"].reasons


def test_a_meal_spot_lines_up_with_the_food_preference_when_it_was_picked(config):
    tapas_bar = restaurant(config, "tapas bar", "spanish_restaurant")
    paella = restaurant(config, "paella", "spanish_restaurant")
    [sc, _] = score_candidates([tapas_bar, paella], ["food", "museums"], config)
    assert sc.reasons[0] == "Matches your Food preference: local Spanish cuisine"


def test_chains_rank_below_independent_spots(config):
    branches = [restaurant(config, f"b{i}", name="Burger Spot") for i in range(3)]
    branded = restaurant(config, "mcd", name="McDonald's", brand="McDonald's")
    solo = restaurant(config, "solo", name="Casa Pepe")
    by_id = {sc.place.id: sc for sc in score_candidates(branches + [branded, solo], ["museums"], config)}
    assert by_id["b0"].breakdown["independent"] == 0.0  # several same-named places in the pool
    assert by_id["mcd"].breakdown["independent"] == 0.0  # OSM brand tag, even as the only branch found
    assert by_id["solo"].score > by_id["b0"].score


def test_ranks_follow_score(config):
    a = candidate(config, "a", notability=90)
    b = candidate(config, "b", notability=2)
    scored = score_candidates([b, a], ["museums"], config)
    assert [sc.place.id for sc in scored] == ["a", "b"]
    assert [sc.rank for sc in scored] == [1, 2]


def test_selection_spreads_categories_across_days(config):
    museums = [candidate(config, f"m{i}", notability=40) for i in range(6)]
    parks = [candidate(config, f"p{i}", types=("park",), primary_type="park", notability=30) for i in range(6)]
    scored = score_candidates(museums + parks, ["museums", "parks"], config)
    picked = select_top(scored, capacity=4, days=2, config=config)
    assert sorted(sc.category for sc in picked) == ["museum", "museum", "park", "park"]


def test_activities_matching_no_chosen_style_can_still_be_eligible_without_style_boost(config):
    cinema_like = candidate(config, "mall", types=("shopping_mall",), primary_type="shopping_mall", notability=60)
    [sc] = score_candidates([cinema_like], ["museums"], config)
    assert sc.breakdown["style"] == 0
    assert sc.status == "suggested"  # popular places without matching style can appear, preferred styles get top focus


def test_headline_sights_are_boosted_and_always_in_play(config):
    park = candidate(config, "Park Güell", types=("park",), primary_type="park", notability=55)
    park.landmark = True  # the landmark search only keeps places with landmark_min_notability sitelinks
    plain = candidate(config, "Some Park", types=("park",), primary_type="park", notability=0, wikidata=None)
    by_id = {sc.place.id: sc for sc in score_candidates([park, plain], ["museums"], config)}
    assert by_id["Park Güell"].status == "suggested"  # no style match, but a top sight
    assert by_id["Park Güell"].reasons[0] == "One of the area's top sights, outside the styles you picked"
    assert by_id["Park Güell"].score > by_id["Some Park"].score


@pytest.mark.parametrize("primary, types, expected", [
    ("italian_restaurant", ("italian_restaurant", "restaurant"), "restaurant"),
    ("breakfast_restaurant", ("breakfast_restaurant", "restaurant"), "cafe"),
    ("hotel", ("hotel", "lodging", "restaurant"), "lodging"),  # a hotel is not a meal spot
    ("church", ("church", "tourist_attraction"), "worship"),
])
def test_categories(config, primary, types, expected):
    assert config.category_of(primary, types) == expected


# --- Places of worship: only the famous ones, and only a few a trip ---

def _church(config, place_id: str, notability: int, **kw: Any) -> Candidate:
    return candidate(config, place_id, types=("church",), primary_type="church", notability=notability, **kw)


def _planned(scored) -> set[str]:
    return {sc.place.id for sc in scored if sc.status == "suggested"}


def test_a_church_known_only_locally_isnt_planned(config):
    from recommendation_system.scoring import limit_categories

    scored = score_candidates([_church(config, "parish", 12), _church(config, "sagrada", 110)], ["sightseeing"], config)
    assert {sc.place.id for sc in scored if sc.status == "suggested"} == {"parish", "sagrada"}  # both score well
    limit_categories(scored, 3, config)
    assert _planned(scored) == {"sagrada"}


def test_a_trip_gets_one_per_few_days_the_most_famous_first(config):
    from recommendation_system.scoring import limit_categories

    famous = [_church(config, f"c{n}", n) for n in (40, 65, 60, 70, 50)]
    scored = score_candidates(famous + [candidate(config, "museum")], ["sightseeing", "museums"], config)
    limit_categories(scored, 3, config)
    assert _planned(scored) == {"c70", "museum"}  # 3 days: one, the most famous; other categories untouched
    scored = score_candidates(famous + [candidate(config, "museum")], ["sightseeing", "museums"], config)
    limit_categories(scored, 7, config)
    assert _planned(scored) == {"c70", "c65", "c60", "museum"}  # 7 days: three


def test_world_famous_ones_are_planned_whatever_the_cap_and_fill_it(config):
    from recommendation_system.scoring import limit_categories

    # Rome in 3 days: St Peter's and the Pantheon both, but no lesser church on top of them.
    rome = [_church(config, "st-peters", 110), _church(config, "pantheon", 100), _church(config, "maggiore", 50)]
    scored = score_candidates(rome, ["sightseeing"], config)
    limit_categories(scored, 3, config)
    assert _planned(scored) == {"st-peters", "pantheon"}


def test_a_must_visit_church_is_always_planned_and_counts(config):
    from recommendation_system.scoring import limit_categories

    mine = _church(config, "mine", 2)
    mine.must_visit = True
    scored = score_candidates([mine, _church(config, "famous", 60)], ["sightseeing"], config)
    limit_categories(scored, 2, config)
    assert _planned(scored) == {"mine"}  # the trip's one is the traveler's own


def test_other_categories_are_not_limited(config):
    from recommendation_system.scoring import limit_categories

    museums = [candidate(config, f"m{i}", notability=5) for i in range(6)]
    scored = score_candidates(museums, ["museums"], config)
    before = _planned(scored)
    limit_categories(scored, 2, config)
    assert _planned(scored) == before
