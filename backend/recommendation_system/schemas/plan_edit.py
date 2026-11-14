"""Body of PUT /trips/{tripId}/plan/days: the traveler's own edits to the generated itinerary."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Optional

from pydantic import Field, StringConstraints, model_validator

from recommendation_system.schemas.common import CamelModel, PlaceId, ShortText

# "HH:MM", 00:00 - 23:59: a visit can't run past midnight (the next day is its own plan).
ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
MAX_VISITS_PER_DAY = 30


class PlannedVisitIn(CamelModel):
    """One visit as the traveler arranged it. Only which place, its order and its times come from the client:
    everything shown about the place is rebuilt on the server from the trip's own scored places."""

    place_id: Optional[PlaceId] = None  # None: a placeholder the planner made (e.g. "Lunch on the road")
    # A pinned stop (an event at a fixed time), named by its item. Sent back as it was: it can't be moved or retimed.
    # Clients that leave it out are matched to it by name.
    pinned_id: Optional[PlaceId] = None
    name: ShortText
    is_meal: bool = False
    start_time: ClockTime
    end_time: ClockTime

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> "PlannedVisitIn":
        if self.end_time <= self.start_time:
            raise ValueError(f"{self.name} must end after it starts")
        return self


class DayEditIn(CamelModel):
    date: date
    activities: list[PlannedVisitIn] = Field(default_factory=list, max_length=MAX_VISITS_PER_DAY)


class PlanEditRequest(CamelModel):
    """Every day of the plan, in its new order. Days can't be added or removed, only their visits."""

    days: list[DayEditIn] = Field(min_length=1, max_length=60)
