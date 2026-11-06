"""Nearby places: only real ones, never excluded or closed-for-good, hours never assumed, TomTom merged in."""

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from recommendation_system.places import tomtom as tomtom_module
from trip_assistant.context.anchors import resolve_anchor
from trip_assistant.context.nearby import NearbyResult, nearby_view, places_near
from trip_assistant.context.snapshot import TripSnapshot, build_snapshot
from recommendation_system.places.tomtom import TomTomHours
from trip_assistant.tests import trip_fixtures as fx


@pytest.fixture(autouse=True)
def _fresh_tomtom() -> None:
    tomtom_module.reset_tomtom_state()


@pytest.fixture
def snap() -> TripSnapshot:
    return build_snapshot(fx.trip(), fx.days(), fx.latest())


def _stored(snap: TripSnapshot):  # type: ignore[no-untyped-def]
    return tuple(r for r in fx.recommendations()
                 if not snap.is_excluded(r.place_id, r.name, r.wikidata, r.town)
                 and r.business_status != "CLOSED_PERMANENTLY")


def _near(snap: TripSnapshot, **kwargs: object) -> NearbyResult:
    anchor = resolve_anchor(snap, place_id="p_louvre")
    return asyncio.run(places_near(snap, _stored(snap), anchor, **kwargs))  # type: ignore[arg-type]


def test_open_at_a_time_keeps_only_places_known_to_be_open(snap: TripSnapshot) -> None:
    result = _near(snap, day_date=fx.MONDAY, start="18:30")
    assert [p.name for p, _ in result.places] == ["Late Bar", "Marché Saint-Honoré", "Sainte-Chapelle"]
    # The cafe and Musée du Minor have no hours listed; the gallery is shut Mondays.
    assert (result.unknown_hours, result.closed) == (2, 1)
    view = nearby_view(snap, result)
    assert view["near"] == "Louvre Museum (day 1, 09:00)"
    assert view["when"] == "Monday 2026-11-02 at 18:30"
    late_bar = view["places"][0]  # type: ignore[index]
    assert late_bar == {
        "place_id": "p_latebar", "name": "Late Bar", "category": "nightlife", "distance_km": 0.12,
        "address": "1 Rue de Rivoli", "hours_that_day": ["18:00-02:00 (next day)"], "hours_source": "OpenStreetMap",
    }
    assert "no hours listed" in str(view["notes"])


def test_closed_that_weekday_is_left_out_and_counted(snap: TripSnapshot) -> None:
    monday = _near(snap, day_date=fx.MONDAY, start="12:00")
    assert "Closed Mondays Gallery" not in [p.name for p, _ in monday.places]
    assert monday.closed >= 1
    tuesday = _near(snap, day_date=fx.days()[1].date, start="12:00")
    assert "Closed Mondays Gallery" in [p.name for p, _ in tuesday.places]


def test_never_excluded_closed_lodging_far_or_the_anchor_itself(snap: TripSnapshot) -> None:
    names = [p.name for p, _ in _near(snap, open_only=False).places]
    for absent in ("Tourist Trap Diner", "Gone Bakery", "Hôtel du Louvre", "Far Away Brasserie", "Louvre Museum"):
        assert absent not in names
    assert names[0] == "Café Sans Heures"  # nearest first


def test_without_a_time_open_only_means_open_at_some_point_that_day(snap: TripSnapshot) -> None:
    names = [p.name for p, _ in _near(snap, day_date=fx.MONDAY).places]
    assert "Late Bar" in names and "Closed Mondays Gallery" not in names and "Café Sans Heures" not in names


def test_category_filter(snap: TripSnapshot) -> None:
    """Nearby places can be filtered to one category, like nightlife."""
    result = _near(snap, open_only=False, categories=["nightlife"])
    assert [p.name for p, _ in result.places] == ["Late Bar"]


def test_unknown_hours_are_shown_as_not_listed_when_not_filtering(snap: TripSnapshot) -> None:
    places = nearby_view(snap, _near(snap, day_date=fx.MONDAY, open_only=False))["places"]
    assert isinstance(places, list)
    cafe = next(p for p in places if p["name"] == "Café Sans Heures")
    assert cafe["hours_that_day"] == "not listed"
    assert "hours_source" not in cafe


def test_nothing_found_still_lists_an_empty_result(snap: TripSnapshot) -> None:
    view = nearby_view(snap, _near(snap, day_date=fx.MONDAY, start="04:00", categories=["art"]))
    assert view["found"] == 0 and view["places"] == []


Handler = Callable[[httpx.Request], httpx.Response]


def _tomtom(handler: Handler, **kwargs: object) -> TomTomHours:
    return TomTomHours("tt-key", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), **kwargs)  # type: ignore[arg-type]


def _tt_result(tt_id: str, name: str, at: tuple[float, float], ranges: list[tuple[str, str, str, str]],
               category: tuple[int, str] = (7315, "restaurant")) -> dict[str, object]:
    return {
        "id": tt_id,
        "position": {"lat": at[0], "lon": at[1]},
        "address": {"freeformAddress": f"{name} street"},
        "poi": {
            "name": name,
            "categorySet": [{"id": category[0]}],
            "categories": [category[1]],
            "openingHours": {"mode": "nextSevenDays", "timeRanges": [
                {"startTime": {"date": d1, "hour": int(t1[:2]), "minute": int(t1[3:])},
                 "endTime": {"date": d2, "hour": int(t2[:2]), "minute": int(t2[3:])}}
                for d1, t1, d2, t2 in ranges
            ]},
        },
    }


EVERY_DAY = [(f"2026-10-{d}", "08:00", f"2026-10-{d}", "22:00") for d in range(24, 31)]


def test_tomtom_adds_new_places_but_never_changes_the_plans_own(snap: TripSnapshot) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"results": [
            _tt_result("a1", "Le Café Sans Heures", (48.8602, 2.3381), EVERY_DAY, (9376002, "café")),
            _tt_result("b2", "Brasserie Nouvelle", (48.8620, 2.3390), EVERY_DAY),
            _tt_result("c3", "Tourist Trap Diner", (48.8607, 2.3378), EVERY_DAY),  # excluded by the traveler
        ]})

    result = _near(snap, day_date=fx.MONDAY, start="18:30", tomtom=_tomtom(handler))

    assert result.tomtom_used
    params = sent[0].url.params
    assert params["openingHours"] == "nextSevenDays"
    assert params["categorySet"] == "7315,9376,9379,7332,7373"
    by_name = {p.name: p for p, _ in result.places}
    # The trip's cafe keeps the hours its card shows (none listed), even though TomTom has some: the assistant
    # must never disagree with the trip page. Its TomTom twin isn't added either.
    assert "Café Sans Heures" not in by_name and "Le Café Sans Heures" not in by_name
    assert result.unknown_hours == 2
    assert by_name["Brasserie Nouvelle"].place_id == "tomtom:b2"
    assert by_name["Brasserie Nouvelle"].hours_source == "TomTom (typical week)"
    assert "Tourist Trap Diner" not in by_name

    # Asked again: answered from the cache, no second request.
    _near(snap, day_date=fx.MONDAY, start="19:00", tomtom=_tomtom(handler))
    assert len(sent) == 1


def test_tomtom_is_asked_only_when_hours_matter_and_it_has_them(snap: TripSnapshot) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("TomTom shouldn't be asked")

    _near(snap, open_only=False, tomtom=_tomtom(handler))  # no day: hours don't matter
    _near(snap, day_date=fx.MONDAY, start="12:00", categories=["museum"], tomtom=_tomtom(handler))  # no museum hours


def test_tomtom_categories_follow_the_question(snap: TripSnapshot) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"results": []})

    _near(snap, day_date=fx.MONDAY, start="21:00", categories=["nightlife"], tomtom=_tomtom(handler))
    # One request asks for every category (so other questions about the spot share it); results are filtered here.
    assert sent[0].url.params["categorySet"] == "7315,9376,9379,7332,7373"


def test_tomtom_failure_says_hours_are_osm_only(snap: TripSnapshot) -> None:
    result = _near(snap, day_date=fx.MONDAY, start="18:30",
                   tomtom=_tomtom(lambda request: httpx.Response(503, text="down")))
    assert result.tomtom_failed and not result.tomtom_used
    assert [p.name for p, _ in result.places] == ["Late Bar", "Marché Saint-Honoré", "Sainte-Chapelle"]
    assert "OpenStreetMap's only" in json.dumps(nearby_view(snap, result))


def test_tomtom_daily_cap(snap: TripSnapshot) -> None:
    """Opening-hours lookups stop at TomTom's daily request cap instead of going over it."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []})

    first = _near(snap, day_date=fx.MONDAY, start="18:30", tomtom=_tomtom(handler, requests_per_day=1))
    second = _near(snap, day_date=fx.MONDAY, start="18:30", radius_km=1.0,  # another search: not cached
                   tomtom=_tomtom(handler, requests_per_day=1))
    assert first.tomtom_used and second.tomtom_failed


def test_hours_the_planner_took_from_tomtom_are_credited_to_it(snap: TripSnapshot) -> None:
    stored = list(_stored(snap))
    cafe = next(r for r in stored if r.place_id == "p_cafe")
    stored[stored.index(cafe)] = cafe.model_copy(update={"opening_hours": "Mo-Su 08:00-22:00", "hours_source": "tomtom"})
    anchor = resolve_anchor(snap, place_id="p_louvre")
    result = asyncio.run(places_near(snap, stored, anchor, day_date=fx.MONDAY, start="18:30"))
    places = nearby_view(snap, result)["places"]
    assert isinstance(places, list)
    cafe_view = next(p for p in places if p["place_id"] == "p_cafe")
    assert cafe_view["hours_source"] == "TomTom (typical week)"
    assert cafe_view["hours_that_day"] == ["08:00-22:00"]


def test_tomtom_classifies_cafes_bars_and_markets() -> None:
    def poi(ids: list[int], labels: list[str]) -> dict[str, object]:
        return {"categorySet": [{"id": i} for i in ids], "categories": labels}

    assert tomtom_module._category(poi([9376002], ["café", "café/pub"])) == "cafe"
    assert tomtom_module._category(poi([9376003], ["pub", "café/pub"])) == "nightlife"
    assert tomtom_module._category(poi([9379004], ["bar", "nightlife"])) == "nightlife"
    assert tomtom_module._category(poi([7332005], ["market"])) == "market"
    assert tomtom_module._category(poi([7315017], ["french", "restaurant"])) == "restaurant"


def test_trip_places_come_first_and_tomtom_places_are_never_linked(snap: TripSnapshot) -> None:
    """The trip's own places (each has a card and map pin) lead; TomTom's fill what's left, with no place_id, so an
    answer can't link a place the trip page can't open."""
    def handler(request: httpx.Request) -> httpx.Response:
        # Nearer the Louvre than any of the trip's places.
        return httpx.Response(200, json={"results": [_tt_result("n1", "Bistro Tout Près", (48.8607, 2.3377), EVERY_DAY)]})

    result = _near(snap, day_date=fx.MONDAY, start="18:30", tomtom=_tomtom(handler))
    names = [p.name for p, _ in result.places]
    assert names == ["Late Bar", "Marché Saint-Honoré", "Sainte-Chapelle", "Bistro Tout Près"]
    view = nearby_view(snap, result)
    bistro = next(p for p in view["places"] if p["name"] == "Bistro Tout Près")  # type: ignore[union-attr]
    assert "place_id" not in bistro
    assert "aren't among the trip's places" in str(view["notes"])


def test_tomtom_is_not_asked_when_not_filtering_by_hours(snap: TripSnapshot) -> None:
    """'What's near' (open_only false) is answered from the trip's places, even with a day given."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("TomTom shouldn't be asked")

    result = _near(snap, day_date=fx.MONDAY, open_only=False, tomtom=_tomtom(handler))
    assert result.places and all(p.on_trip for p, _ in result.places)


def test_tomtom_places_saved_for_their_cards_are_linked(snap: TripSnapshot) -> None:
    """Once saved (context/live_places.py), a TomTom place keeps its place_id so the answer links it to its card."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [_tt_result("n1", "Bistro Tout Près", (48.8607, 2.3377), EVERY_DAY)]})

    result = _near(snap, day_date=fx.MONDAY, start="18:30", tomtom=_tomtom(handler))
    places = nearby_view(snap, result, link_off_trip=True)["places"]
    bistro = next(p for p in places if p["name"] == "Bistro Tout Près")  # type: ignore[union-attr]
    assert bistro["place_id"] == "tomtom:n1" and bistro["on_trip"] is False
    late_bar = next(p for p in places if p["name"] == "Late Bar")  # type: ignore[union-attr]
    assert "on_trip" not in late_bar


def test_a_saved_tomtom_place_becomes_a_card_with_its_hours_and_pin(snap: TripSnapshot) -> None:
    from recommendation_system.config import get_recommender_config
    from trip_assistant.context.live_places import FOUND_REASON, live_recommendation

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [_tt_result("n1", "Bistro Tout Près", (48.8607, 2.3377), EVERY_DAY)]})

    result = _near(snap, day_date=fx.MONDAY, start="18:30", tomtom=_tomtom(handler))
    bistro = next(p for p, _ in result.places if not p.on_trip)
    rec = live_recommendation(bistro, get_recommender_config())
    assert (rec.place_id, rec.name, rec.category) == ("tomtom:n1", "Bistro Tout Près", "restaurant")
    assert (rec.location.lat, rec.location.lng) == (48.8607, 2.3377)
    assert rec.opening_periods and rec.hours_source == "tomtom" and rec.status == "below_threshold"
    assert rec.opening_hours  # the card shows hours in OSM's format
    assert rec.reasons == [FOUND_REASON]
