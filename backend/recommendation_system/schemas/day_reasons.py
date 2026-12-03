"""Why a day is planned the way it is (Story 11): reasons the planner gives at the point it decides, shown under the
day's weather. Codes only, with their figures; the client words them (frontend lib/dayReasons.ts). Dates in params
are ISO ("2026-12-05") so copying a trip to new dates moves them too (shared_view.shift_dates); times are "HH:MM"."""

from __future__ import annotations

from enum import Enum
from typing import Union

from pydantic import Field

from recommendation_system.schemas.common import CamelModel


class DayReasonCode(str, Enum):
    # A rainy forecast date traded its outdoor day with a drier one (stay.py). params: from (the rainy date), to (the
    # drier date the outdoor day went to), chance (the rainy date's chance of rain). On both days.
    RAIN_MOVED = "rain_moved"
    # Outdoor places were kept out of the day's rainy hours (day_clock.py). params: from, to ("HH:MM", the rain).
    RAIN_INDOOR_HOURS = "rain_indoor_hours"
    # A must-visit outdoor place is planned while it rains (it's never dropped). params: place.
    MUST_VISIT_IN_RAIN = "must_visit_in_rain"
    # Places that need daylight were ended before sunset. params: time ("HH:MM", the sunset).
    SUNSET = "sunset"
    # The day was planned with weather typical for its date, not a forecast (too far ahead).
    TYPICAL_WEATHER = "typical_weather"
    # One day planned again with the traveler's settings (Phase 5). params: pace, indoor_only.
    REGENERATED = "regenerated"


ReasonParam = Union[str, float, int, bool]


class DayReason(CamelModel):
    code: DayReasonCode
    params: dict[str, ReasonParam] = Field(default_factory=dict)
