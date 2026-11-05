"""Opening hours: open, closed or unknown (never assumed open), including spans past midnight and TomTom's week."""

from datetime import date

import pytest

from recommendation_system.places.tomtom import week_periods
from trip_assistant.context.hours import hours_on, is_open_at, periods_for

MONDAY = date(2026, 11, 2)
TUESDAY = date(2026, 11, 3)


@pytest.mark.parametrize(
    ("hours", "day", "start", "end", "expected"),
    [
        ("Mo-Fr 09:00-18:00", MONDAY, "10:00", None, True),
        ("Mo-Fr 09:00-18:00", MONDAY, "18:30", None, False),
        ("Mo-Fr 09:00-18:00", MONDAY, "17:00", "18:30", False),  # closes mid-visit
        ("Tu-Su 09:30-18:00", MONDAY, "12:00", None, False),  # closed Mondays
        ("Mo-Su 18:00-02:00", TUESDAY, "01:00", None, True),  # Monday night's span, past midnight
        ("Mo-Su 18:00-02:00", MONDAY, "23:30", "00:30", True),  # a visit that crosses midnight
        ("Mo-Su 18:00-02:00", MONDAY, "03:00", None, False),
        ("24/7", MONDAY, "04:00", None, True),
        (None, MONDAY, "12:00", None, None),  # unknown, not open
        ("by appointment", MONDAY, "12:00", None, None),  # unreadable: unknown
    ],
)
def test_is_open_at(hours: str | None, day: date, start: str, end: str | None, expected: bool | None) -> None:
    """Opening-hours text answers whether a place is open on a given day and time, or 'unknown' with no hours."""
    assert is_open_at(periods_for(hours), day, start, end) is expected


def test_closed_every_day_is_closed_not_unknown() -> None:
    assert is_open_at([], MONDAY, "12:00") is False
    assert hours_on([], MONDAY) == []


def test_stored_periods_win_over_the_text() -> None:
    """Structured opening periods saved with a place take priority over its hours text."""
    periods = [{"open": {"day": 1, "hour": 8, "minute": 0}, "close": {"day": 1, "hour": 9, "minute": 0}}]
    assert periods_for("Mo-Su 00:00-24:00", periods) == periods


def test_hours_on_a_day() -> None:
    """A day's hours are listed right, including split hours, hours past midnight, closed days and 24/7."""
    assert hours_on(periods_for("Mo 10:00-14:00,16:00-20:00; Tu-Su 10:00-18:00"), MONDAY) == ["10:00-14:00", "16:00-20:00"]
    assert hours_on(periods_for("Mo-Su 18:00-02:00"), MONDAY) == ["18:00-02:00 (next day)"]
    assert hours_on(periods_for("Tu-Su 09:30-18:00"), MONDAY) == []
    assert hours_on(periods_for("24/7"), MONDAY) == ["open 24 hours"]
    assert hours_on(None, MONDAY) is None


def _range(start_date: str, start: str, end_date: str, end: str) -> dict[str, object]:
    sh, sm = start.split(":")
    eh, em = end.split(":")
    return {
        "startTime": {"date": start_date, "hour": int(sh), "minute": int(sm)},
        "endTime": {"date": end_date, "hour": int(eh), "minute": int(em)},
    }


def test_tomtom_week_becomes_a_typical_week() -> None:
    # Fetched on Saturday 2026-10-24; open 11:00-16:45 every day but Tuesday 27th, late on Friday.
    """TomTom's next-seven-days hours become a weekly pattern that works for any trip date."""
    week = {"mode": "nextSevenDays", "timeRanges": [
        _range("2026-10-24", "11:00", "2026-10-24", "16:45"),
        _range("2026-10-25", "11:00", "2026-10-25", "16:45"),
        _range("2026-10-26", "11:00", "2026-10-26", "16:45"),
        _range("2026-10-28", "11:00", "2026-10-28", "16:45"),
        _range("2026-10-29", "11:00", "2026-10-29", "16:45"),
        _range("2026-10-30", "18:00", "2026-10-31", "01:00"),
    ]}
    periods = week_periods(week)
    assert is_open_at(periods, MONDAY, "12:00") is True  # Mondays, from Monday the 26th
    assert is_open_at(periods, TUESDAY, "12:00") is False  # no Tuesday in the week: closed Tuesdays
    assert is_open_at(periods, date(2026, 11, 7), "00:30") is True  # Friday's span into Saturday
    assert hours_on(periods, date(2026, 11, 6)) == ["18:00-01:00 (next day)"]


def test_tomtom_late_nights_split_at_midnight_are_joined() -> None:
    # Mon-Wed lunch, Friday 11:00 to midnight, then Saturday 00:00-02:00 and 09:00-02:00 (Sunday).
    week = {"mode": "nextSevenDays", "timeRanges": [
        _range("2026-10-26", "11:00", "2026-10-26", "15:00"),
        _range("2026-10-27", "11:00", "2026-10-27", "15:00"),
        _range("2026-10-28", "11:00", "2026-10-28", "15:00"),
        _range("2026-10-30", "11:00", "2026-10-31", "00:00"),
        _range("2026-10-31", "00:00", "2026-10-31", "02:00"),
        _range("2026-10-31", "09:00", "2026-11-01", "02:00"),
    ]}
    periods = week_periods(week)
    assert hours_on(periods, date(2026, 11, 6)) == ["11:00-02:00 (next day)"]  # a Friday
    assert hours_on(periods, date(2026, 11, 7)) == ["09:00-02:00 (next day)"]  # Saturday
    assert is_open_at(periods, date(2026, 11, 7), "01:30") is True  # Friday night, past midnight


def test_tomtom_week_starting_with_last_nights_tail_is_joined() -> None:
    # Fetched on a Saturday: the first range is Friday night's 00:00-01:00, the Friday span itself comes last.
    days = ["2026-10-31", "2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    ranges = [_range("2026-10-31", "00:00", "2026-10-31", "01:00")]
    for today, tomorrow in zip(days, days[1:] + ["2026-11-07"]):
        ranges.append(_range(today, "11:00", tomorrow, "00:00"))
        if tomorrow != "2026-11-07":
            ranges.append(_range(tomorrow, "00:00", tomorrow, "01:00"))
    periods = week_periods({"mode": "nextSevenDays", "timeRanges": ranges})
    assert periods is not None and len(periods) == 7  # one span a day, no leftover 00:00-01:00 tails
    assert hours_on(periods, date(2026, 11, 7)) == ["11:00-01:00 (next day)"]


def test_a_week_with_too_few_days_is_unknown_not_mostly_closed() -> None:
    # Hours for two days only: more likely an odd week than "closed the other five days".
    week = {"mode": "nextSevenDays", "timeRanges": [
        _range("2026-10-31", "11:00", "2026-10-31", "16:00"),
        _range("2026-11-01", "11:00", "2026-11-01", "16:00"),
    ]}
    assert week_periods(week) is None


def test_tomtom_without_ranges_is_unknown() -> None:
    assert week_periods(None) is None
    assert week_periods({"mode": "nextSevenDays", "timeRanges": []}) is None
    assert week_periods({"mode": "nextSevenDays", "timeRanges": [{"startTime": {}}]}) is None
