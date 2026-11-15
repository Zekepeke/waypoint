"""The version history's pure parts: packing a version, telling versions apart, and saying what changed."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from app.repositories import trip_history as history
from recommendation_system.schemas import Activity, Day


def visit(place_id: str, start: str = "09:00", end: str = "10:00") -> Activity:
    return Activity(place_id=place_id, name=place_id.title(), category="museum", start_time=start, end_time=end)


def day(index: int, *visits: Activity) -> Day:
    return Day(date=date(2026, 11, 2 + index), day_index=index, kind="explore", stop_name="Rome",
               activities=list(visits))


def content(days: list[Day], **trip: Any) -> dict[str, Any]:
    return {"trip": {"name": "Rome", "startDate": "2026-11-02", "endDate": "2026-11-04", **trip},
            "days": [d.model_dump(by_alias=True, mode="json") for d in days]}


def test_a_version_packs_and_unpacks_with_its_timestamps():
    at = datetime(2026, 11, 1, 12, 30, tzinfo=timezone.utc)
    packed = content([day(0, visit("colosseum"))], mustVisit=[{"name": "Pantheon", "addedAt": at}])
    unpacked = history.unpack(history.pack(packed))
    assert unpacked["trip"]["mustVisit"][0]["addedAt"] == at
    assert history.parse_days(unpacked)[0].activities[0].place_id == "colosseum"


def test_content_keeps_only_the_versioned_fields_with_days_in_date_order():
    data = {"name": "Rome", "tripMembers": {"u": {}}, "version": 4, "preferences": {"pace": "relaxed"}}
    kept = history.content_of(data, [{"date": "2026-11-03"}, {"date": "2026-11-02"}])
    assert kept["trip"] == {"name": "Rome", "preferences": {"pace": "relaxed"}}
    assert [d["date"] for d in kept["days"]] == ["2026-11-02", "2026-11-03"]


def test_a_version_too_big_for_a_document_is_kept_without_its_flight_and_hotel_searches():
    import os

    big = content([day(0, visit("colosseum"))], hotelOptions={"blob": os.urandom(1_000_000).hex()})
    blob, partial = history._fitted(big)
    assert partial and len(blob) <= history.MAX_VERSION_BYTES
    assert "hotelOptions" not in history.unpack(blob)["trip"]


def test_weather_and_photos_alone_dont_make_a_new_version():
    a = content([day(0, visit("colosseum"))])
    with_photo = day(0, visit("colosseum"))
    with_photo.activities[0].image_url = "https://example.com/c.jpg"
    assert history.same_content(a, content([with_photo]))
    assert not history.same_content(a, content([day(0, visit("colosseum", "10:00", "11:00"))]))
    assert not history.same_content(a, content([day(0, visit("colosseum"))], name="Roma"))


def test_comparing_days_marks_how_the_other_version_differs_from_the_trip_now():
    now = [day(0, visit("colosseum"), visit("forum")), day(1, visit("vatican"))]
    then = [day(0, visit("colosseum", "10:00", "11:00"), visit("vatican")), day(1, visit("pantheon"))]
    diffs = {d.day_number: d for d in history.compare_days(now, then)}

    first = diffs[1]
    assert [(v.place_id, v.change) for v in first.after] == [("colosseum", "retimed"), ("vatican", "moved")]
    assert [(v.place_id, v.change) for v in first.before] == [("colosseum", None), ("forum", "removed")]
    second = diffs[2]
    assert [(v.place_id, v.change) for v in second.after] == [("pantheon", "added")]
    assert [(v.place_id, v.change) for v in second.before] == [("vatican", "moved")]


def test_days_are_matched_by_number_so_a_version_from_before_the_dates_moved_lines_up():
    now = [day(0, visit("colosseum"))]
    then = [day(0, visit("colosseum")).model_copy(update={"date": date(2026, 12, 1)})]
    assert history.compare_days(now, then) == []


def test_a_shorter_version_shows_the_extra_days_stops_as_not_in_it():
    diffs = history.compare_days([day(0, visit("colosseum")), day(1, visit("vatican"))], [day(0, visit("colosseum"))])
    assert len(diffs) == 1 and diffs[0].day_number == 2
    assert diffs[0].after == [] and [v.change for v in diffs[0].before] == ["removed"]


def test_the_summary_says_what_an_edit_changed():
    before = content([day(0, visit("colosseum")), day(1, visit("vatican"))], mustVisit=[{"name": "Forum"}])
    after = content([day(0, visit("colosseum"), visit("pantheon")), day(1)], name="Roma",
                    mustVisit=[{"name": "Forum"}, {"name": "Pantheon"}])
    assert history.summarize(before, after) == [
        "Renamed the trip to Roma", "Added Pantheon to must-visits", "Added Pantheon to Day 1",
        "Removed Vatican from Day 2",
    ]


def test_a_long_summary_is_cut_short():
    before = content([day(0)])
    after = content([day(0, *(visit(f"place{i}", f"{9 + i}:00", f"{9 + i}:30") for i in range(6)))])
    lines = history.summarize(before, after)
    assert lines == ["Added Place0 to Day 1", "Added Place1 to Day 1", "Added Place2 to Day 1", "…and 3 more changes"]


def test_the_first_version_is_the_trip_being_created_or_planned():
    assert history.summarize(None, content([])) == ["Created the trip"]
    assert history.summarize(None, content([day(0, visit("colosseum"))])) == ["Planned the trip"]


def test_changes_to_dates_budget_and_pace_are_named():
    before = content([], preferences={"budget": 1000, "pace": "moderate"})
    after = content([], startDate="2026-11-09", endDate="2026-11-11", preferences={"budget": 800, "pace": "moderate"})
    assert history.summarize(before, after) == [
        "Changed the dates to 2026-11-09 to 2026-11-11", "Changed the budget to 800"]


def test_a_trip_from_before_the_history_reads_its_last_edit_from_its_version_fields():
    at = datetime(2026, 10, 1, tzinfo=timezone.utc)
    assert history.last_edit({"version": 3, "updatedBy": "u1", "updatedAt": at}) == {
        "version": 3, "by": "u1", "at": at, "label": None}
