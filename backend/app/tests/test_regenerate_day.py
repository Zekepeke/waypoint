"""Story 11: regenerating one day through its service (recommendation_system/api/regenerate_day.py): preview writes
nothing, apply recomputes and checks the preview's hash and the trip's version, writes only that day as an applied
change set, and Undo puts it back. What it can't do yet is refused with a code. The plan comes from the fake places
client; the store is in memory here, and Firestore (the emulator) below."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterator

import pytest
from google.cloud import firestore

from app.errors import (
    DayConstraintsInvalid,
    RegenerateNotStayDay,
    RegeneratePlaceholderPlan,
    RegeneratePreviewChanged,
    RegenerateRoadTrip,
    RegenerateSettingsChanged,
    TripConflict,
)
from recommendation_system.api import regenerate_day as regen
from recommendation_system.api import service as plan_service
from recommendation_system.config import get_recommender_config
from recommendation_system.schemas import Day, GenerateRequest, Recommendation
from recommendation_system.storage import repository as repo
from recommendation_system.tests.integration.test_one_day import REQUEST, _generated
from trip_assistant.changes.repository import FirestoreChangeStore, InMemoryChangeStore
from trip_assistant.changes.service import undo_decision, touched_places
from trip_assistant.tests.helpers import make_trip

CONFIG = get_recommender_config()
DAY = date(2026, 11, 3)
UID = "owner-uid"


def _latest(request: GenerateRequest = REQUEST, **extra: Any) -> dict[str, Any]:
    latest = plan_service._metadata(_generated(), "fingerprint", CONFIG, False, [])
    return {**latest, "status": "complete", "generatedAt": datetime(2026, 10, 1, tzinfo=timezone.utc),
            "request": request.model_dump(by_alias=True, mode="json"), **extra}


def _trip(version: int = 3) -> Any:
    owner = make_trip()
    return owner.model_copy(update={"version": version, "start_date": REQUEST.start_date, "end_date": REQUEST.end_date,
                                    "pinned_items": []})


class FakePlan:
    """The trip's stored plan as the repository functions read it (no database)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, latest: dict[str, Any], current: GenerateRequest = REQUEST):
        self.days = [d.model_copy(deep=True) for d in _generated().days]
        self.recs = [r.model_copy(deep=True) for r in _generated().recommendations]
        self.latest = latest
        monkeypatch.setattr(repo, "load_latest", lambda db, trip_id: self.latest)
        monkeypatch.setattr(repo, "load_days", lambda db, trip_id: [d.model_copy(deep=True) for d in self.days])
        monkeypatch.setattr(repo, "read_pool", lambda db, trip_id, *a, **k: _Pool(self.recs))
        monkeypatch.setattr(regen, "trip_json_to_generate_request", lambda data: current)


class _Pool:
    def __init__(self, recs: list[Recommendation]) -> None:
        self._recs = recs

    def places(self, status: Any = None) -> list[Recommendation]:
        return [r.model_copy(deep=True) for r in self._recs]


def _body(**kw: Any) -> regen.RegenerateDayIn:
    return regen.parse_body(kw, regen.RegenerateDayIn)


@pytest.fixture
def plan(monkeypatch: pytest.MonkeyPatch) -> FakePlan:
    return FakePlan(monkeypatch, _latest())


def _store(plan: FakePlan, trip: Any) -> InMemoryChangeStore:
    store = InMemoryChangeStore()
    store.seed(trip, plan.days, plan.latest, plan.recs)
    return store


def _apply(plan: FakePlan, store: Any, trip: Any, body: dict[str, Any], *, version: int = 3,
           hash_: Any = None) -> regen.RegenerateAppliedOut:
    preview = regen.preview_day(None, trip, DAY, _body(**body), CONFIG)  # type: ignore[arg-type]
    applying = regen.parse_body({**body, "hash": hash_ or preview.hash}, regen.RegenerateApplyIn)
    return regen.apply_day(None, store, trip, DAY, applying, version, UID, CONFIG)  # type: ignore[arg-type]


def test_preview_returns_the_day_its_hash_and_the_diff_and_writes_nothing(plan: FakePlan) -> None:
    before = [d.model_dump() for d in plan.days], [r.model_dump() for r in plan.recs]
    preview = regen.preview_day(None, _trip(), DAY, _body(constraints={"indoorOnly": True}), CONFIG)  # type: ignore[arg-type]
    assert preview.day.date == DAY and preview.hash
    assert [d.date for d in preview.preview.days] == [DAY]
    assert ([d.model_dump() for d in plan.days], [r.model_dump() for r in plan.recs]) == before
    again = regen.preview_day(None, _trip(), DAY, _body(constraints={"indoorOnly": True}), CONFIG)  # type: ignore[arg-type]
    assert again.hash == preview.hash


def test_apply_writes_only_that_day_and_undo_puts_it_back(plan: FakePlan) -> None:
    trip = _trip()
    store = _store(plan, trip)
    others_before = [d.model_dump(mode="json") for d in store.plan(trip.id) if d.date != DAY]
    old_day = next(d for d in store.plan(trip.id) if d.date == DAY)
    recs_before = {pid: (r.status, r.scheduled_date) for pid, r in store.recs[trip.id].items()}

    applied = _apply(plan, store, trip, {"constraints": {"pace": "relaxed"}})
    assert applied.version == 4
    after = store.plan(trip.id)
    assert [d.model_dump(mode="json") for d in after if d.date != DAY] == others_before  # byte for byte
    assert next(d for d in after if d.date == DAY).model_dump() == applied.day.model_dump()
    change = store.get(trip.id, applied.change_id)
    assert change is not None and change.status == "applied" and change.kind == "regenerate_day"
    assert change.replace_days is not None and change.replace_days[0].date == DAY
    new_ids = {a.place_id for a in applied.day.activities if a.place_id}
    assert all(store.recs[trip.id][pid].status == "scheduled" for pid in new_ids if pid in store.recs[trip.id])
    assert store.trips[trip.id].version == 4  # an edit: the version moved (and the history keeps the old one)

    store.transact(trip.id, applied.change_id, undo_decision(UID), rec_ids=touched_places)
    restored = store.plan(trip.id)
    assert next(d for d in restored if d.date == DAY).model_dump() == old_day.model_dump()
    assert [d.model_dump(mode="json") for d in restored if d.date != DAY] == others_before
    assert {pid: (r.status, r.scheduled_date) for pid, r in store.recs[trip.id].items()} == recs_before


def test_a_hash_that_doesnt_match_is_409_and_writes_nothing(plan: FakePlan) -> None:
    trip = _trip()
    store = _store(plan, trip)
    with pytest.raises(RegeneratePreviewChanged):
        _apply(plan, store, trip, {}, hash_="not-the-preview")
    assert [d.model_dump() for d in store.plan(trip.id)] == [d.model_dump() for d in plan.days]
    assert store.changes == {}


def test_a_newer_trip_version_is_409(plan: FakePlan) -> None:
    trip = _trip(version=5)
    store = _store(plan, trip)
    with pytest.raises(TripConflict):
        _apply(plan, store, trip, {}, version=3)
    # and when the trip moves on between reading it and the transaction, the proposal is discarded, nothing written
    with pytest.raises(TripConflict):
        _apply(plan, store, _trip(version=3), {}, version=3)
    assert [d.model_dump() for d in store.plan(trip.id)] == [d.model_dump() for d in plan.days]
    assert all(c.status == "discarded" for c in store.changes.values())


def test_exclude_ids_change_the_day(plan: FakePlan) -> None:
    first = regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]
    offered = [a.place_id for a in first.day.activities if a.place_id and not a.is_meal and not a.must_visit]
    second = regen.preview_day(None, _trip(), DAY, _body(excludeIds=offered), CONFIG)  # type: ignore[arg-type]
    assert second.hash != first.hash


def test_places_taken_out_of_the_trip_since_its_plan_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = FakePlan(monkeypatch, _latest())
    first = regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]
    gone = next(a for a in first.day.activities if a.place_id and not a.is_meal and not a.must_visit)
    raw = REQUEST.model_dump(by_alias=True, mode="json")
    raw["preferences"]["excludedActivities"] = [{"placeId": gone.place_id, "name": gone.name}]
    FakePlan(monkeypatch, plain.latest, current=GenerateRequest.model_validate(raw))
    after = regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]
    assert gone.place_id not in {a.place_id for a in after.day.activities}


@pytest.mark.parametrize("raw", [
    {"constraints": {"pace": "packed"}},
    {"constraints": {"indoorOnly": True, "sunny": True}},
    {"constraints": {"avoid": {"categories": ["volcano"]}}},
    {"constraints": {"avoid": {"placeIds": ["nowhere_1"]}}},
    {"surprise": 1},
])
def test_settings_it_cant_use_are_400(plan: FakePlan, raw: dict[str, Any]) -> None:
    with pytest.raises(DayConstraintsInvalid):
        regen.preview_day(None, _trip(), DAY, regen.parse_body(raw, regen.RegenerateDayIn), CONFIG)  # type: ignore[arg-type]


def test_a_road_trip_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    road = REQUEST.model_copy(update={"trip_type": "road_trip"})
    FakePlan(monkeypatch, _latest(road))
    with pytest.raises(RegenerateRoadTrip):
        regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]


def test_the_way_home_is_refused(plan: FakePlan) -> None:
    home = next(d for d in plan.days if d.kind == "departure")
    with pytest.raises(RegenerateNotStayDay):
        regen.preview_day(None, _trip(), home.date, _body(), CONFIG)  # type: ignore[arg-type]
    plan.days = [d.model_copy(update={"kind": "transit"}) if d.date == DAY else d for d in plan.days]
    with pytest.raises(RegenerateNotStayDay):
        regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]


def test_a_placeholder_plan_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    latest = _latest()
    latest["stops"] = [{**s, "location": {"lat": 39.8283, "lng": -98.5795}} for s in latest["stops"]]
    FakePlan(monkeypatch, latest)
    with pytest.raises(RegeneratePlaceholderPlan):
        regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]


@pytest.mark.parametrize("change", [
    {"endDate": "2026-11-07"},
    {"preferences": {"styles": ["museums"], "pace": "moderate"}},
    {"preferences": {"styles": ["nature", "sightseeing", "museums"], "pace": "packed"}},
    {"mustVisit": []},
    {"excludedPlaces": [{"placeId": "x1", "name": "Somewhere"}]},
])
def test_a_trip_changed_since_its_plan_asks_for_a_full_regeneration(monkeypatch: pytest.MonkeyPatch,
                                                                     change: dict[str, Any]) -> None:
    current = GenerateRequest.model_validate({**REQUEST.model_dump(by_alias=True, mode="json"), **change})
    FakePlan(monkeypatch, _latest(), current=current)
    with pytest.raises(RegenerateSettingsChanged):
        regen.preview_day(None, _trip(), DAY, _body(), CONFIG)  # type: ignore[arg-type]


# ---- on the emulator ------------------------------------------------------------------------------------------------

@pytest.fixture
def stored(emulator_db: firestore.Client, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, FirestoreChangeStore]]:
    """The fake plan saved for a real trip document on the emulator."""
    trip = _trip(version=0).model_copy(update={"id": f"regen-{datetime.now().timestamp()}"})
    emulator_db.collection("trips").document(trip.id).set(trip.model_dump(by_alias=True, mode="json", exclude={"id"}))
    repo.save_generation(emulator_db, trip.id, request=REQUEST, recommendations=list(_generated().recommendations),
                         days=list(_generated().days), metadata={k: v for k, v in _latest().items()
                                                                 if k not in ("status", "generatedAt", "request")},
                         generated_at=datetime(2026, 10, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(regen, "trip_json_to_generate_request", lambda data: REQUEST)
    yield trip, FirestoreChangeStore(emulator_db)


def test_apply_and_undo_on_firestore(emulator_db: firestore.Client, stored: tuple[Any, FirestoreChangeStore]) -> None:
    trip, store = stored
    before = [d.model_dump(mode="json") for d in repo.load_days(emulator_db, trip.id)]
    preview = regen.preview_day(emulator_db, trip, DAY, _body(constraints={"indoorOnly": True}), CONFIG)
    body = regen.parse_body({"constraints": {"indoorOnly": True}, "hash": preview.hash}, regen.RegenerateApplyIn)
    applied = regen.apply_day(emulator_db, store, trip, DAY, body, 0, UID, CONFIG)  # type: ignore[arg-type]

    after = repo.load_days(emulator_db, trip.id)
    assert [d.model_dump(mode="json") for d in after if d.date != DAY] == [d for d in before if d["date"] != DAY.isoformat()]
    assert next(d for d in after if d.date == DAY).model_dump() == preview.day.model_dump()
    trip_doc = emulator_db.collection("trips").document(trip.id).get().to_dict() or {}
    assert trip_doc["version"] == 1 and trip_doc["lastEdit"]["label"] == "Rebuilt a day"
    assert list(emulator_db.collection("trips").document(trip.id).collection("history").list_documents())

    store.transact(trip.id, applied.change_id, undo_decision(UID), rec_ids=touched_places)
    assert [d.model_dump(mode="json") for d in repo.load_days(emulator_db, trip.id)] == before


def test_a_stale_preview_or_version_is_409_on_firestore(emulator_db: firestore.Client,
                                                        stored: tuple[Any, FirestoreChangeStore]) -> None:
    trip, store = stored
    before = [d.model_dump(mode="json") for d in repo.load_days(emulator_db, trip.id)]
    with pytest.raises(RegeneratePreviewChanged):
        regen.apply_day(emulator_db, store, trip, DAY,  # type: ignore[arg-type]
                        regen.parse_body({"hash": "stale"}, regen.RegenerateApplyIn), 0, UID, CONFIG)
    preview = regen.preview_day(emulator_db, trip, DAY, _body(), CONFIG)
    emulator_db.collection("trips").document(trip.id).update({"version": 1})  # someone else edited meanwhile
    with pytest.raises(TripConflict):
        regen.apply_day(emulator_db, store, trip, DAY,  # type: ignore[arg-type]
                        regen.parse_body({"hash": preview.hash}, regen.RegenerateApplyIn), 0, UID, CONFIG)
    assert [d.model_dump(mode="json") for d in repo.load_days(emulator_db, trip.id)] == before


# ---- the routes -----------------------------------------------------------------------------------------------------

def test_the_routes_need_an_editor_and_answer_with_codes(plan: FakePlan, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.repositories import trips as trips_repo
    from recommendation_system.api import router as plan_router
    from trip_assistant.tests.helpers import make_profile

    def trip_as(role: str) -> Any:
        return make_trip(members={"uid-1": role}).model_copy(update={
            "version": 3, "start_date": REQUEST.start_date, "end_date": REQUEST.end_date, "pinned_items": []})

    store = InMemoryChangeStore()
    store.seed(trip_as("editor"), plan.days, plan.latest, plan.recs)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile("uid-1")
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[plan_router.get_change_store] = lambda: store
    api = TestClient(app)
    base = f"/trips/{trip_as('editor').id}/plan/days/{DAY.isoformat()}/regenerate"
    try:
        monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: trip_as("viewer"))
        assert api.post(f"{base}/preview", json={}).status_code == 403
        assert api.post(f"{base}/apply?expectedVersion=3", json={"hash": "x"}).status_code == 403

        monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: trip_as("editor"))
        bad = api.post(f"{base}/preview", json={"constraints": {"pace": "packed"}})
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "DAY_CONSTRAINTS_INVALID"
        preview = api.post(f"{base}/preview", json={"constraints": {"indoorOnly": True}})
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["day"]["date"] == DAY.isoformat() and body["hash"] and body["preview"]["days"]
        assert api.post(f"{base}/apply", json={"hash": body["hash"]}).status_code == 400  # no expectedVersion

        stale = api.post(f"{base}/apply?expectedVersion=3", json={"hash": "stale"})
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "REGENERATE_PREVIEW_CHANGED"
        applied = api.post(f"{base}/apply?expectedVersion=3",
                           json={"constraints": {"indoorOnly": True}, "hash": body["hash"]})
        assert applied.status_code == 200, applied.text
        assert applied.json()["version"] == 4 and applied.json()["changeId"]

        home = next(d for d in plan.days if d.kind == "departure").date.isoformat()
        refused = api.post(f"/trips/{trip_as('editor').id}/plan/days/{home}/regenerate/preview", json={})
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "REGENERATE_NOT_STAY_DAY"
    finally:
        app.dependency_overrides.clear()


def test_a_day_left_with_only_meals_is_400(plan: FakePlan) -> None:
    """Nothing fits (every place excluded, even the day's own): refused with a reason, never an empty day."""
    from app.errors import RegenerateTooFewPlaces

    day = next(d for d in plan.days if d.kind == "explore" and not any(a.must_visit for a in d.activities))
    everything = [r.place_id for r in plan.recs if r.category not in CONFIG.meals.categories][:200]
    with pytest.raises(RegenerateTooFewPlaces) as raised:
        regen.preview_day(None, _trip(), day.date,  # type: ignore[arg-type]
                          _body(constraints={"indoorOnly": True}, excludeIds=everything), CONFIG)
    from app.errors import _ERRORS
    status, code, message, _ = _ERRORS[type(raised.value)]
    assert (status, code) == (400, "REGENERATE_TOO_FEW_PLACES")
    assert message == "Not enough places nearby fit these settings. Try without Indoor only."


def test_rebuilding_days_is_rate_limited_per_person_with_a_plain_message(plan: FakePlan,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.config import get_settings
    from app.firebase import get_db
    from app.main import app
    from app.repositories import trips as trips_repo
    from recommendation_system.api import router as plan_router
    from trip_assistant.tests.helpers import make_profile

    trip = make_trip(members={"uid-1": "editor"}).model_copy(update={
        "version": 3, "start_date": REQUEST.start_date, "end_date": REQUEST.end_date, "pinned_items": []})
    store = InMemoryChangeStore()
    store.seed(trip, plan.days, plan.latest, plan.recs)
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: trip)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile("uid-1")
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[plan_router.get_change_store] = lambda: store
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update={"day_regenerations_per_minute": 2})
    api = TestClient(app)
    base = f"/trips/{trip.id}/plan/days/{DAY.isoformat()}/regenerate"
    try:
        assert api.post(f"{base}/preview", json={}).status_code == 200
        assert api.post(f"{base}/preview", json={}).status_code == 200
        refused = api.post(f"{base}/apply?expectedVersion=3", json={"hash": "x"})  # previews and applies count together
        assert refused.status_code == 429
        assert refused.json()["error"] == {
            "code": "RATE_LIMITED", "field": None,
            "message": "You're rebuilding days faster than we can keep up. Try again in about a minute."}
    finally:
        app.dependency_overrides.clear()
