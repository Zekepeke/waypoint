"""A trip day as the model names it (a day number, or a date), checked against the trip's dates and plan (Story 12).
Anything that isn't one of the trip's days comes back as a sentence the traveler can read, never an exception."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Optional, Union

from app.schemas.trips import TripOut
from recommendation_system.schemas import Day


def _when(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def find_day(trip: TripOut, days: Sequence[Day], number: Optional[int], on: Optional[date]) -> Union[Day, str]:
    """The planned day `number` (Day 1 is the first date) or on `on`; else why there isn't one."""
    span = f"{_when(trip.start_date)} to {_when(trip.end_date)}"
    if on is not None:
        if not trip.start_date <= on <= trip.end_date:
            return f"{_when(on)} isn't one of this trip's days ({span})."
        found = next((d for d in days if d.date == on), None)
    elif number is not None:
        found = next((d for d in days if d.day_index + 1 == number), None)
        if found is None:
            return f"This trip has no day {number}: it has {len(days)} days ({span})."
    else:
        return "Say which day: a day number or a date."
    return found if found is not None else f"This trip's plan has nothing on {_when(on or trip.start_date)}."


def day_name(trip: TripOut, number: Optional[int], on: Optional[date]) -> str:
    """A trip day as a step label names it: its weekday ("Friday"), or "day 9" when it isn't one of the trip's."""
    when = on if on is not None else (trip.start_date + timedelta(days=number - 1) if number else None)
    if when is None or not trip.start_date <= when <= trip.end_date:
        return f"day {number}" if number else "a day"
    return when.strftime("%A")
