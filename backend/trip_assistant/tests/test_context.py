"""The trip snapshot, its views and anchors: day numbers as the planner page shows them, plan states, the plan
version, exclusions, and the cached scored places."""

import asyncio

import pytest

from recommendation_system.schemas.itinerary import DayWeather
from trip_assistant.context import snapshot as snapshot_module
from trip_assistant.context.anchors import AnchorNotFound, resolve_anchor
from trip_assistant.context.snapshot import build_snapshot, load_places, load_trip_snapshot
from trip_assistant.context.views import budget_view, day_view, overview, place_details_view
from trip_assistant.tests import trip_fixtures as fx


@pytest.fixture(autouse=True)
def _fresh_places_cache() -> None:
    snapshot_module.clear_places_cache()


def _snapshot(**latest_extra: object):  # type: ignore[no-untyped-def]
    return build_snapshot(fx.trip(), fx.days(), fx.latest(**latest_extra))


def test_day_numbers_match_the_planner_page() -> None:
    snap = build_snapshot(fx.trip(), list(reversed(fx.days())), fx.latest())
    assert snap.day_numbers == [1, 2, 3]
    view = day_view(snap, 3)
    assert view is not None
    assert (view["date"], view["weekday"]) == ("2026-11-04", "Wednesday")
    assert view["items"] == [
        {"place_id": "p_rodin", "name": "Musée Rodin", "category": "museum", "start": "10:00", "end": "11:30",
         "cost_estimate_usd": 14.0}
    ]
    assert day_view(snap, 4) is None
    assert day_view(snap, 0) is None


def test_day_view_marks_meals_must_visits_and_weather() -> None:
    view = day_view(_snapshot(), 1)
    assert view is not None
    items = view["items"]
    assert isinstance(items, list)
    louvre, bistro, _ = items
    assert louvre["must_visit"] is True and "meal" not in louvre
    assert bistro["meal"] is True
    assert view["weather"] == {"condition": "Light rain", "high_f": 55, "low_f": 45, "rain_chance_pct": 60,
                               "sunrise": "07:38", "sunset": "17:22"}


def test_plan_states() -> None:
    """The trip is seen as having no plan, a placeholder plan or a real plan, and a placeholder isn't shown as real."""
    assert build_snapshot(fx.trip(), [], None).plan_state == "not_generated"
    assert _snapshot().plan_state == "ready"
    placeholder = fx.latest()
    placeholder["stops"][0]["location"] = {"lat": 39.8283, "lng": -98.5795}
    snap = build_snapshot(fx.trip(), fx.days(), placeholder)
    assert snap.plan_state == "placeholder"
    assert "placeholder" in str(overview(snap)["plan"])
    assert "days" not in overview(snap)


def test_plan_version_ignores_weather_and_photos_but_not_the_schedule() -> None:
    base = _snapshot().plan_version
    days = fx.days()
    days[1].weather = DayWeather(condition="Sunny")
    days[0].activities[0].image_url = "https://example.com/louvre.jpg"
    assert build_snapshot(fx.trip(), days, fx.latest()).plan_version == base
    days[2].activities[0].start_time = "10:30"
    assert build_snapshot(fx.trip(), days, fx.latest()).plan_version != base


def test_exclusions_come_from_the_trip_and_the_plan_request() -> None:
    snap = _snapshot(request={"excludedPlaces": [{"placeId": "p_other", "name": "Other Place"}]})
    assert snap.is_excluded("p_excluded", "x")
    assert snap.is_excluded(None, "  tourist trap DINER ")
    assert snap.is_excluded("p_other", "x") and snap.is_excluded(None, "Other Place")
    assert not snap.is_excluded("p_cafe", "Café Sans Heures")


def test_scored_places_are_read_once_per_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    reads: list[str] = []

    def load(db: object, trip_id: str, status: object = None) -> list[object]:
        reads.append(trip_id)
        return fx.recommendations()  # type: ignore[return-value]

    monkeypatch.setattr(snapshot_module.plan_repo, "load_recommendations", load)
    snap = _snapshot()
    first = asyncio.run(load_places(None, snap))  # type: ignore[arg-type]
    asyncio.run(load_places(None, snap))  # type: ignore[arg-type]
    assert reads == ["trip-1"]
    names = {p.name for p in first}
    assert "Tourist Trap Diner" not in names  # excluded by the traveler
    assert "Gone Bakery" not in names  # closed for good
    assert {"Late Bar", "Café Sans Heures", "Louvre Museum"} <= names

    regenerated = build_snapshot(fx.trip(), fx.days(), fx.latest(generatedAt="2026-10-22T08:00:00Z"))
    asyncio.run(load_places(None, regenerated))  # type: ignore[arg-type]
    assert reads == ["trip-1", "trip-1"]


def test_no_scored_places_without_a_real_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(snapshot_module.plan_repo, "load_recommendations", lambda *a, **k: pytest.fail("read"))
    assert asyncio.run(load_places(None, build_snapshot(fx.trip(), [], None))) == ()  # type: ignore[arg-type]


def test_loading_waits_for_a_plan_still_being_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def wait(trip_id: str) -> None:
        calls.append(f"wait {trip_id}")

    monkeypatch.setattr(snapshot_module.plan_service, "wait_for_pending_save", wait)
    def load_latest(db: object, trip_id: str) -> dict[str, object]:
        calls.append("latest")
        return fx.latest()

    def load_days(db: object, trip_id: str) -> list[object]:
        calls.append("days")
        return list(fx.days())

    monkeypatch.setattr(snapshot_module.plan_repo, "load_latest", load_latest)
    monkeypatch.setattr(snapshot_module.plan_repo, "load_days", load_days)
    snap = asyncio.run(load_trip_snapshot(None, fx.trip()))  # type: ignore[arg-type]
    assert calls[0] == "wait trip-1" and set(calls[1:]) == {"latest", "days"}
    assert snap.day_numbers == [1, 2, 3]


def test_place_details_say_when_hours_are_missing_and_when_it_is_visited() -> None:
    snap = _snapshot()
    louvre = place_details_view(snap, snap.days[0].activities[0])
    assert louvre["opening_hours"] == "We-Mo 09:00-18:00"
    assert louvre["hours_on_visit_day"] == ["09:00-18:00"]
    assert louvre["on_itinerary"] == [{"day": 1, "start": "09:00", "end": "11:30"}]
    bistro = place_details_view(snap, snap.days[0].activities[1])
    assert bistro["opening_hours"] == "not listed"
    assert "hours_source" not in bistro


def test_budget_view_without_estimates_says_so() -> None:
    assert budget_view(_snapshot()) == {"budget_usd_per_traveler": 1500.0, "plan_costs": "not estimated for this plan"}


def test_overview_lists_each_day() -> None:
    view = overview(_snapshot())
    # Each visit with its times, so what's planned when is answered without a lookup.
    assert view["days"] == [
        "Day 1 (Mon 2026-11-02, Paris): 09:00-11:30 Louvre Museum (must-visit); 12:30-13:30 Bistro Lunch (lunch); "
        "15:00-17:00 Musée d'Orsay",
        "Day 2 (Tue 2026-11-03, Paris): 10:00-12:00 Eiffel Tower; 19:00-20:15 Dinner Place (dinner)",
        "Day 3 (Wed 2026-11-04, Paris): 10:00-11:30 Musée Rodin",
    ]
    assert view["excluded_places"] == ["Tourist Trap Diner"]


def test_a_long_trips_later_days_get_the_short_line() -> None:
    from trip_assistant.context.views import SCHEDULE_MAX_CHARS, day_lines

    days = fx.days() * 40  # far more visits than the section holds
    lines = day_lines(days)
    detailed = [line for line in lines if not line.endswith("(get_day for its schedule)")]
    assert 0 < sum(len(line) for line in detailed) <= SCHEDULE_MAX_CHARS
    assert lines[0].endswith("Musée d'Orsay") and lines[-1].endswith("(get_day for its schedule)")
    # The short line still names every stop, so whether a stop is on the trip never needs a lookup.
    assert lines[-1].endswith(": stops Musée Rodin; 0 meals; 10:00-11:30 (get_day for its schedule)")


def test_anchor_by_place_and_by_time() -> None:
    """'Near' resolves to the right spot from a place, a day and time (even between stops), or a whole day."""
    snap = _snapshot()
    by_place = resolve_anchor(snap, place_id="p_orsay")
    assert (by_place.label, by_place.day) == ("Musée d'Orsay (day 1, 15:00)", 1)
    during = resolve_anchor(snap, day=1, time="10:15")
    assert during.place_id == "p_louvre"
    between = resolve_anchor(snap, day=1, time="14:00")  # after lunch, before Orsay: still at lunch's spot
    assert between.place_id == "p_bistro"
    early = resolve_anchor(snap, day=2, time="07:00")
    assert early.place_id == "p_tower"
    whole_day = resolve_anchor(snap, day=3)
    assert whole_day.label == "Paris (day 3)"
    assert (whole_day.location.lat, whole_day.location.lng) == fx.PARIS


def test_anchor_errors_explain_what_is_missing() -> None:
    """When 'near what' can't be worked out, the error says what's missing: the day, a real day, or a known place."""
    snap = _snapshot()
    with pytest.raises(AnchorNotFound, match="Say which day"):
        resolve_anchor(snap)
    with pytest.raises(AnchorNotFound, match=r"no day 9; it has days \[1, 2, 3\]"):
        resolve_anchor(snap, day=9)
    with pytest.raises(AnchorNotFound, match="No place with id nope"):
        resolve_anchor(snap, place_id="nope")


def test_anchor_on_a_scored_place_not_in_the_itinerary() -> None:
    anchor = resolve_anchor(_snapshot(), fx.recommendations(), place_id="p_latebar")
    assert anchor.label == "Late Bar"
    assert anchor.location.lat == pytest.approx(48.8612)


def test_day_without_located_places_falls_back_to_its_stop() -> None:
    days = fx.days()
    for activity in days[2].activities:
        activity.location = None
    snap = build_snapshot(fx.trip(), days, fx.latest())
    assert resolve_anchor(snap, day=3, time="10:00").label == "Paris (day 3)"
