"""Story 11: a day's reasons (why it's planned as it is) go wherever the day goes: saved and read back, a copied
trip (its dates moved, the dates in the reasons too), a stored version of the trip, and the days a change replaced.
A day stored before reasons existed reads with none."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from google.cloud import firestore

from app.repositories import trip_history as history
from app.services.shared_view import shift_dates
from recommendation_system.schemas import Day, DayReason, DayReasonCode, DayWeather, GenerateRequest
from recommendation_system.storage import repository as repo
from trip_assistant.changes.repository import _day_doc

RAINY, DRY = date(2026, 12, 5), date(2026, 12, 6)


def _day() -> Day:
    return Day(date=RAINY, day_index=1, kind="explore", stop_index=0, stop_name="Barcelona",
               weather=DayWeather(source="forecast", max_precipitation_chance=90, sunset="2026-12-05T17:24"),
               reasons=[DayReason(code=DayReasonCode.RAIN_MOVED,
                                  params={"from": RAINY.isoformat(), "to": DRY.isoformat(), "chance": 90}),
                        DayReason(code=DayReasonCode.SUNSET, params={"time": "17:24"}),
                        DayReason(code=DayReasonCode.MUST_VISIT_IN_RAIN, params={"place": "Park Güell"})])


def test_reasons_are_stored_camel_case_and_read_back() -> None:
    doc = _day().model_dump(by_alias=True, mode="json")
    assert doc["reasons"][0] == {"code": "rain_moved", "params": {"from": "2026-12-05", "to": "2026-12-06", "chance": 90}}
    assert Day.model_validate(doc).reasons == _day().reasons


def test_a_day_stored_before_reasons_reads_with_none() -> None:
    doc = _day().model_dump(by_alias=True, mode="json")
    del doc["reasons"]
    assert Day.model_validate(doc).reasons == []


def test_a_copied_trip_moves_the_dates_in_its_reasons() -> None:
    moved = Day.model_validate(shift_dates(_day().model_dump(by_alias=True, mode="json"), timedelta(days=-7)))
    assert moved.date == date(2026, 12, 12)
    assert moved.reasons[0].params == {"from": "2026-12-12", "to": "2026-12-13", "chance": 90}
    assert moved.reasons[1].params == {"time": "17:24"}  # a time of day isn't a date


def test_a_stored_version_keeps_the_reasons() -> None:
    content = history.content_of({"name": "Trip"}, [_day().model_dump(by_alias=True, mode="json")])
    assert history.parse_days(history.unpack(history.pack(content)))[0].reasons == _day().reasons


def test_the_days_a_change_replaced_keep_their_reasons() -> None:
    assert Day.model_validate(_day_doc(_day())).reasons == _day().reasons


def test_reasons_survive_saving_the_plan_and_reading_it_again(emulator_db: firestore.Client) -> None:
    trip_id = f"reasons-{datetime.now().timestamp()}"
    request = GenerateRequest.model_validate({"tripType": "destination", "startDate": "2026-12-05",
                                              "endDate": "2026-12-06", "stops": [{"placeId": "b", "name": "Barcelona"}]})
    repo.save_generation(emulator_db, trip_id, request=request, recommendations=[], days=[_day()], metadata={},
                         generated_at=datetime.now(timezone.utc))
    assert repo.load_days(emulator_db, trip_id)[0].reasons == _day().reasons
