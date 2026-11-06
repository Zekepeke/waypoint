"""Changes to the trip's settings (dates, budget, pace, styles, must-visits, stops): proposing checks them the way
their routes do and writes nothing; applying writes them through the trip's routes and plans again (here, the
harness's in-memory writer), puts everything back if that fails, and Undo restores the trip exactly."""

import asyncio
import json
from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.errors import StopsInvalid
from app.schemas.places import PlaceSearchResult
from app.schemas.trips import MustVisitPlace
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.fake import reply, tool_calls
from trip_assistant.llm.types import ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import TRIP_ID, Harness, parse_sse
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write import WRITE_TOOLS
from recommendation_system.domain import LatLng
from trip_assistant.api.dependencies import pick_stop
from trip_assistant.changes.models import PlaceRef, TripFieldChanges
from trip_assistant.changes.writer import destination_fields

REGISTRY = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)


def _ctx(trip: Any = None, user_id: str = "owner-1") -> ToolContext:
    trip = trip or fx.trip()
    snap = build_snapshot(trip, fx.days(), fx.latest())

    async def find_stop(name: str, near: object = ()) -> PlaceRef | None:
        return PlaceRef(place_id=f"geo_{name.lower()}", name=name) if name == "Florence" else None

    return ToolContext(trip_id=TRIP_ID, trip=trip, user_id=user_id, db=MagicMock(), snapshot=snap,
                       preloaded_places=fx.recommendations(), find_stop=find_stop)


def _call(ctx: ToolContext, name: str, args: dict[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx))
    assert result.ok, result.content
    return json.loads(result.content)


def test_shifting_the_dates_is_proposed_with_its_before_and_after() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_trip_change", {"shift_days": 7})
    assert out["ok"] is True and out["replans"] is True
    assert out["change_log"] == ["Change the dates to Mon Nov 9 - Wed Nov 11"]
    changes = ctx.change_draft.trip_changes
    assert changes is not None and (changes.start_date, changes.end_date) == (date(2026, 11, 9), date(2026, 11, 11))
    assert [(f.label, f.before, f.after) for f in ctx.change_draft.fields] == [
        ("Dates", "Mon Nov 2 - Wed Nov 4", "Mon Nov 9 - Wed Nov 11")]
    assert ctx.db.method_calls == []  # type: ignore[union-attr]


def test_settings_are_checked_like_their_routes_check_them() -> None:
    ctx = _ctx()
    low = _call(ctx, "propose_trip_change", {"budget": 20})
    assert low["ok"] is False and "too low" in low["problems"][0]
    style = _call(ctx, "propose_trip_change", {"add_styles": ["Skydiving"]})
    assert style["ok"] is False and "isn't a trip style" in style["problems"][0]
    same = _call(ctx, "propose_trip_change", {"pace": "moderate"})
    assert same["ok"] is False and "already" in same["problems"][0]
    assert ctx.change_draft.is_empty


def _with_two_adders() -> Any:
    return fx.trip().model_copy(update={"must_visit": [
        MustVisitPlace(place_id="p_louvre", name="Louvre Museum", added_by="owner-1", added_by_username="owner_1"),
        MustVisitPlace(place_id="p_sacre", name="Sacré-Cœur", added_by="editor-1", added_by_username="editor_1")]})


def test_the_assistant_will_not_remove_a_must_visit_another_member_added() -> None:
    ctx = _ctx(_with_two_adders(), user_id="editor-1")
    theirs = _call(ctx, "propose_trip_change", {"remove_must_visit": ["Louvre Museum"]})
    assert theirs["ok"] is False and "owner_1 added" in theirs["problems"][0]
    assert "only they or the trip's owner can" in theirs["problems"][0]
    assert ctx.change_draft.is_empty
    # Their own are fine, and adding is open to everyone.
    mine = _call(ctx, "propose_trip_change", {"remove_must_visit": ["Sacré-Cœur"], "add_must_visit": ["Sainte-Chapelle"]})
    assert mine["ok"] is True
    assert [m.name for m in ctx.change_draft.trip_changes.must_visit or []] == ["Louvre Museum", "Sainte-Chapelle"]


def test_the_assistant_lets_the_owner_remove_anyones_must_visit() -> None:
    ctx = _ctx(_with_two_adders())  # as owner-1
    out = _call(ctx, "propose_trip_change", {"remove_must_visit": ["Sacré-Cœur"]})
    assert out["ok"] is True
    assert [m.name for m in ctx.change_draft.trip_changes.must_visit or []] == ["Louvre Museum"]


def test_undo_will_not_change_a_must_visit_another_member_added() -> None:
    from types import SimpleNamespace

    from app.errors import ChangeStale
    from trip_assistant.changes.service import _check_must_visit_undo

    change = SimpleNamespace(trip_changes=SimpleNamespace(must_visit=[]))
    members = {"tripMembers": {"owner-1": {"role": "owner"}, "editor-1": {"role": "editor"}}}
    mine = {"placeId": "a", "name": "A", "addedBy": "editor-1"}
    theirs = {"placeId": "b", "name": "B", "addedBy": "owner-1"}

    def state(now: list[dict[str, Any]], before: list[dict[str, Any]]) -> Any:
        return SimpleNamespace(trip_doc={**members, "mustVisit": now}, before_trip={"fields": {"mustVisit": before}})

    # Restoring puts back only the editor's own place: fine.
    _check_must_visit_undo(change, state(now=[theirs], before=[mine, theirs]), "editor-1")
    # Restoring would drop (or bring back) the owner's: refused, naming it.
    with pytest.raises(ChangeStale, match="someone else added"):
        _check_must_visit_undo(change, state(now=[mine, theirs], before=[mine]), "editor-1")
    with pytest.raises(ChangeStale, match="B"):
        _check_must_visit_undo(change, state(now=[], before=[theirs]), "editor-1")
    # Entries stored before Story 13 are the owner's.
    with pytest.raises(ChangeStale):
        _check_must_visit_undo(change, state(now=[{"placeId": "o", "name": "O"}], before=[]), "editor-1")
    _check_must_visit_undo(SimpleNamespace(trip_changes=None), state(now=[theirs], before=[]), "editor-1")
    # The owner may restore (or drop) anyone's.
    _check_must_visit_undo(change, state(now=[theirs], before=[mine, theirs]), "owner-1")
    _check_must_visit_undo(change, state(now=[mine, theirs], before=[theirs]), "owner-1")


def test_pace_styles_and_must_visits() -> None:
    """A settings change can set the pace, add a travel style and add or remove must-visits."""
    ctx = _ctx()
    out = _call(ctx, "propose_trip_change", {
        "pace": "relaxed", "add_styles": ["nature"], "add_must_visit": ["Sainte-Chapelle"],
        "remove_must_visit": ["Sacré-Cœur"]})
    assert out["ok"] is True, out
    changes = ctx.change_draft.trip_changes
    assert changes is not None and changes.pace == "relaxed"
    assert changes.styles is not None and "nature" in changes.styles
    assert [m.name for m in changes.must_visit or []] == ["Louvre Museum", "Sainte-Chapelle"]
    assert {f.field for f in ctx.change_draft.fields} == {"pace", "styles", "mustVisit"}


def test_a_destination_trip_gets_additional_destinations() -> None:
    # "Push the trip back a week and add Florence as a stop" on a destination trip (Story 9): Florence becomes an
    # additional destination (Story 3), after the main one, alongside the new dates.
    ctx = _ctx()
    out = _call(ctx, "propose_trip_change", {"shift_days": 7, "add_stops": ["Florence"]})
    assert out["ok"] is True, out
    assert out["change_log"] == ["Add Florence as a destination", "Change the dates to Mon Nov 9 - Wed Nov 11"]
    changes = ctx.change_draft.trip_changes
    assert changes is not None and [s.place_id for s in changes.stops or []] == ["place-paris", "geo_florence"]
    assert ("Destinations", "Paris, France", "Paris, France + Florence") in [
        (f.label, f.before, f.after) for f in ctx.change_draft.fields]
    assert ctx.db.method_calls == []  # type: ignore[union-attr]


def test_a_destination_trips_main_destination_stays() -> None:
    with_florence = fx.trip().model_copy(update={
        "additional_stops": ["Florence, Tuscany, Italy"], "additional_stop_place_ids": ["geo_florence"]})
    removed = _call(_ctx(with_florence), "propose_trip_change", {"remove_stops": ["Florence"]})
    assert removed["ok"] is True and removed["change_log"] == ["Remove Florence from the destinations"]
    main = _call(_ctx(with_florence), "propose_trip_change", {"remove_stops": ["Paris"]})
    assert main["ok"] is False and "main destination, Paris, France, can't be removed" in main["problems"][0]
    twice = _call(_ctx(with_florence), "propose_trip_change", {"add_stops": ["Florence"]})
    assert twice["ok"] is False and "already on this trip" in twice["problems"][0]


def test_destinations_are_saved_as_the_add_to_trip_route_saves_them() -> None:
    trip = fx.trip()
    fields = destination_fields(trip, [PlaceRef(place_id="place-paris", name="Paris, France"),
                                       PlaceRef(place_id="geo_florence", name="Florence")])
    assert fields["stops"] == [trip.stops[0].model_dump(by_alias=True),  # the main stop as stored
                               {"placeId": "geo_florence", "name": "Florence", "description": None, "types": []}]
    assert (fields["additionalStops"], fields["additionalStopPlaceIds"]) == (["Florence"], ["geo_florence"])
    # Undo puts back (or deletes, when they weren't there) every field a stops change writes, for either trip type.
    paths = TripFieldChanges(stops=[]).field_paths()
    assert {"stops", "additionalStops", "additionalStopPlaceIds", "stopsAlongWay"} <= set(paths)


def test_a_road_trip_gets_stops_along_the_way() -> None:
    road = fx.trip().model_copy(update={"trip_type": "road_trip", "stops": [
        fx.trip().stops[0].model_copy(update={"place_id": "geo_rome", "name": "Rome"}),
        fx.trip().stops[0].model_copy(update={"place_id": "geo_venice", "name": "Venice"})]})
    ctx = _ctx(road)
    added = _call(ctx, "propose_trip_change", {"add_stops": ["Florence"]})
    assert added["ok"] is True
    changes = ctx.change_draft.trip_changes
    assert changes is not None and [s.name for s in changes.stops or []] == ["Rome", "Florence", "Venice"]
    missing = _call(_ctx(road), "propose_trip_change", {"add_stops": ["Atlantis"]})
    assert missing["ok"] is False and "Couldn't find" in missing["problems"][0]


def test_settings_and_itinerary_edits_are_separate_proposals() -> None:
    ctx = _ctx()
    _call(ctx, "propose_trip_change", {"shift_days": 7})
    edit = _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": "Musée d'Orsay"}]})
    assert edit["ok"] is False and "can't be combined" in edit["problems"][0]
    ctx = _ctx()
    _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": "Musée d'Orsay"}]})
    trip = _call(ctx, "propose_trip_change", {"shift_days": 7})
    assert trip["ok"] is False and "can't be combined" in trip["problems"][0]


# Through the routes, with the harness's in-memory trip writer.

SHIFT_A_WEEK = [
    tool_calls(("propose_trip_change", '{"shift_days": 7}')),
    reply("I've drafted moving the trip a week later. Applying it plans the itinerary again."),
]


def _propose(harness: Harness) -> dict[str, Any]:
    harness.llm.scripts = list(SHIFT_A_WEEK)
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    events = parse_sse(harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                           json={"content": "Push the trip back a week"}).text)
    change = next(data for name, data in events if name == "change_set")["change"]
    assert isinstance(change, dict)
    return change


def _trip_dates(harness: Harness) -> tuple[date | None, date | None]:
    trip = harness.changes.trips[TRIP_ID]
    return trip.start_date, trip.end_date


def test_apply_writes_the_settings_and_plans_again_then_undo_restores_the_trip(harness: Harness) -> None:
    change = _propose(harness)
    assert change["replans"] is True and change["preview"]["days"] == []
    assert change["preview"]["fields"][0]["after"] == "Mon Nov 9 - Wed Nov 11"
    before_days = [d.model_dump() for d in harness.changes.plan(TRIP_ID)]
    assert harness.trip_writes == []  # proposing wrote nothing

    applied = harness.client.post(harness.change_url(change["id"], "apply"))
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    assert _trip_dates(harness) == (date(2026, 11, 9), date(2026, 11, 11))
    assert [d.date for d in harness.changes.plan(TRIP_ID)][0] == date(2026, 11, 9)

    undone = harness.client.post(harness.change_url(change["id"], "undo"))
    assert undone.status_code == 200, undone.text
    assert _trip_dates(harness) == (fx.MONDAY, date(2026, 11, 4))
    assert [d.model_dump() for d in harness.changes.plan(TRIP_ID)] == before_days  # the new-dated days are gone


def test_undo_puts_the_places_back_as_they_were(harness: Harness) -> None:
    """Planning again replaces the pool (adding a destination brings its places in as suggestions); Undo puts the
    pool back exactly, so none of them stay under Additional Activities."""
    change = _propose(harness)
    before = {pid: rec.model_dump() for pid, rec in harness.changes.recs[TRIP_ID].items()}
    assert harness.client.post(harness.change_url(change["id"], "apply")).status_code == 200
    assert "p_uffizi" in harness.changes.recs[TRIP_ID]  # planned again: a new place, and every place re-ranked

    assert harness.client.post(harness.change_url(change["id"], "undo")).status_code == 200
    assert {pid: rec.model_dump() for pid, rec in harness.changes.recs[TRIP_ID].items()} == before


def test_a_failed_apply_puts_everything_back(harness: Harness) -> None:
    change = _propose(harness)
    harness.trip_write_error = StopsInvalid("Florence isn't reachable by road.")
    failed = harness.client.post(harness.change_url(change["id"], "apply"))
    assert failed.status_code == 422 and "Florence" in failed.json()["error"]["message"]
    assert _trip_dates(harness) == (fx.MONDAY, date(2026, 11, 4))  # the dates written before it failed are back
    stored = harness.changes.get(TRIP_ID, change["id"])
    assert stored is not None and stored.status == "pending"

    harness.trip_write_error = None  # it can be applied once the problem's gone
    assert harness.client.post(harness.change_url(change["id"], "apply")).status_code == 200


def test_the_stops_route_is_for_road_trips(harness: Harness, monkeypatch: Any) -> None:
    """The stops route refuses destination trips and duplicate stops, and saves a road trip's stops in order."""
    body = {"stops": [{"placeId": "geo_rome", "name": "Rome"}, {"placeId": "geo_florence", "name": "Florence"},
                      {"placeId": "geo_venice", "name": "Venice"}]}
    refused = harness.client.put(f"/trips/{TRIP_ID}/stops?expectedVersion=0", json=body)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "STOPS_INVALID"

    harness.trips[TRIP_ID] = fx.trip().model_copy(update={"trip_type": "road_trip"})
    written: list[list[str]] = []
    monkeypatch.setattr("app.repositories.trips.set_stops",
                        lambda db, trip_id, stops, expected_version, updated_by: written.append([s.name for s in stops]) or harness.trips[trip_id])
    assert harness.client.put(f"/trips/{TRIP_ID}/stops?expectedVersion=0", json=body).status_code == 200
    assert written == [["Rome", "Florence", "Venice"]]
    twice = {"stops": [body["stops"][0], body["stops"][0]]}
    assert harness.client.put(f"/trips/{TRIP_ID}/stops?expectedVersion=0", json=twice).status_code == 422


def test_a_place_the_trips_data_lacks_can_be_found_and_proposed_as_a_must_visit() -> None:
    ctx = _ctx()
    ctx.search_places = fx.search_places
    before = _call(ctx, "propose_trip_change", {"add_must_visit": ["Musée Picasso"]})
    assert before["ok"] is False and "search_places" in before["problems"][0]

    found = _call(ctx, "search_places", {"query": "Musée Picasso"})
    assert found["found"] is True and found["on_trip"][0]["place_id"] == "osm_picasso"
    off = _call(ctx, "search_places", {"query": "Colosseum"})
    assert off["found"] is False and off["off_trip"][0]["why"] == "In Rome, not on this trip"

    out = _call(ctx, "propose_trip_change", {"add_must_visit": ["osm_picasso"]})
    assert out["ok"] is True and out["replans"] is True
    changes = ctx.change_draft.trip_changes
    assert changes is not None and "Musée Picasso" in [m.name for m in changes.must_visit or []]


def test_excluded_places_can_be_allowed_again_or_added() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_trip_change", {"remove_excluded": ["Tourist Trap Diner"], "add_excluded": ["Late Bar"]})
    assert out["ok"] is True, out
    changes = ctx.change_draft.trip_changes
    assert changes is not None and [p.name for p in changes.excluded or []] == ["Late Bar"]
    assert changes.field_paths()[-2:] == ["excludedLocations", "preferences.excludedLocations"]
    assert [(f.label, f.before, f.after) for f in ctx.change_draft.fields] == [
        ("Excluded places", "Tourist Trap Diner", "Late Bar")]
    missing = _call(_ctx(), "propose_trip_change", {"remove_excluded": ["Louvre"]})
    assert missing["ok"] is False and "isn't on the excluded list" in missing["problems"][0]


def test_allowing_an_excluded_place_again_applies_and_undoes(harness: Harness) -> None:
    harness.llm.scripts = [
        tool_calls(("propose_trip_change", '{"remove_excluded": ["Tourist Trap Diner"]}')),
        reply("I'd take Tourist Trap Diner off your excluded places; applying plans the itinerary again."),
    ]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    events = parse_sse(harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                           json={"content": "Actually, Tourist Trap Diner is fine"}).text)
    change = next(data for name, data in events if name == "change_set")["change"]
    assert isinstance(change, dict)

    assert harness.client.post(harness.change_url(change["id"], "apply")).status_code == 200
    assert harness.changes.trips[TRIP_ID].excluded_locations == []
    assert harness.client.post(harness.change_url(change["id"], "undo")).status_code == 200
    assert [p.name for p in harness.changes.trips[TRIP_ID].excluded_locations] == ["Tourist Trap Diner"]


def _town(place_id: str, address: str, lat: float, lng: float) -> PlaceSearchResult:
    return PlaceSearchResult(id=place_id, name=address.split(",")[0], formatted_address=address, latitude=lat,
                             longitude=lng, types=["city", "administrative"])


# What geocoding returned for "Florence" (2026-11-04): ten towns, the US ones first, Florence, Italy eighth.
FLORENCES = [_town("fl_al", "Florence, AL, United States", 34.80, -87.68),
             _town("fl_sc", "Florence, SC, United States", 34.20, -79.77),
             _town("fl_ky", "Florence, KY, United States", 39.00, -84.63),
             _town("fl_it", "Florence, TOS, Italy", 43.77, 11.26),
             _town("fl_or", "Florence, OR, United States", 43.98, -124.10)]


def test_a_new_stop_is_the_town_of_that_name_nearest_the_trip() -> None:
    rome = LatLng(41.89, 12.48)
    picked = pick_stop(FLORENCES, [rome])
    assert picked is not None and picked.place_id == "fl_it"
    # On a road trip, nearest any of its stops: Portland to San Francisco gets Florence, Oregon.
    assert (pick_stop(FLORENCES, [LatLng(45.52, -122.68), LatLng(37.77, -122.42)]) or PlaceRef(place_id="", name="")
            ).place_id == "fl_or"
    # Where the trip is isn't known: the search's own first town. Not a town at all: nothing.
    assert (pick_stop(FLORENCES, []) or PlaceRef(place_id="", name="")).place_id == "fl_al"
    street = PlaceSearchResult(id="st", name="Florence Street", types=["street"], latitude=41.9, longitude=12.5)
    assert pick_stop([street], [rome]) is None


def test_the_trip_tells_the_stop_search_where_it_is() -> None:
    asked: list[list[LatLng]] = []

    async def find_stop(name: str, near: Any) -> PlaceRef | None:
        asked.append(list(near))
        return PlaceRef(place_id="geo_florence", name="Florence")

    ctx = _ctx()
    ctx = ToolContext(trip_id=TRIP_ID, trip=ctx.trip, user_id="owner-1", db=MagicMock(), snapshot=ctx.snapshot,
                      preloaded_places=fx.recommendations(), find_stop=find_stop)
    assert _call(ctx, "propose_trip_change", {"add_stops": ["Florence"]})["ok"] is True
    assert asked == [[LatLng(fx.PARIS[0], fx.PARIS[1])]]  # the trip's planned stop: Paris


def test_search_lists_the_trips_own_place_of_that_name_first() -> None:
    # Seen live (2026-11-04): the map search found the opera house's dance school, not the opera house the trip has,
    # and the model went on to treat the opera as a place the trip didn't have.
    async def search_places(trip: Any, query: str) -> Any:
        from trip_assistant.tools.registry import FoundPlace
        return [FoundPlace(place_id="osm_school", name="Musée Rodin - School Shop", where="In Paris")], []

    ctx = _ctx()
    ctx = ToolContext(trip_id=TRIP_ID, trip=ctx.trip, user_id="owner-1", db=MagicMock(), snapshot=ctx.snapshot,
                      preloaded_places=fx.recommendations(), search_places=search_places)
    out = _call(ctx, "search_places", {"query": "Musée Rodin"})
    first, second = out["on_trip"][:2]
    assert (first["place_id"], first["in_trip_data"]) == ("p_rodin", True)
    assert second["place_id"] == "osm_school" and "in_trip_data" not in second


def test_search_with_the_city_added_still_lists_the_planned_stop_first() -> None:
    # Seen live (2026-11-06): "Move the Forum Building to day 15" - the model searched "Forum Building Barcelona", the
    # trip's own Forum Building (planned on day 12) wasn't listed, and it proposed CaixaForum as a must-visit instead.
    async def search_places(trip: Any, query: str) -> Any:
        from trip_assistant.tools.registry import FoundPlace
        return [FoundPlace(place_id="osm_caixa", name="CaixaForum Paris", where="In Paris")], []

    ctx = _ctx()
    ctx = ToolContext(trip_id=TRIP_ID, trip=ctx.trip, user_id="owner-1", db=MagicMock(), snapshot=ctx.snapshot,
                      preloaded_places=fx.recommendations(), search_places=search_places)
    out = _call(ctx, "search_places", {"query": "Musée Rodin Paris"})
    first = out["on_trip"][0]
    assert (first["place_id"], first["in_trip_data"]) == ("p_rodin", True)
    assert first["on_itinerary"] == [{"day": 3, "start": "10:00", "end": "11:30"}]
    assert "never add another" in out["next"]
    # A short name inside the query isn't taken for the place asked about.
    assert not any(p.get("in_trip_data") for p in _call(ctx, "search_places", {"query": "Late Barbecue"})["on_trip"])


def test_a_settings_change_with_fields_it_doesnt_take_says_which() -> None:
    # Seen live (2026-11-04): a smaller model sent {"ops": [...]}, and was told "Those are already the trip's settings".
    out = _call(_ctx(), "propose_trip_change", {"ops": [{"op": "add_must_visit", "new_place": "p_sainte"}]})
    assert out["ok"] is False and out["problems"][0].startswith("propose_trip_change doesn't take ops;")
    assert "propose_plan_change" in out["problems"][0]
    spec = next(s for s in REGISTRY.specs() if s.name == "propose_trip_change")
    assert "additionalProperties" not in json.dumps(spec.parameters)  # nothing extra sent to the model each call
