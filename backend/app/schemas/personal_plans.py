"""A member's private plan for one trip day (Story 14), next to the group itinerary."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import Field

from recommendation_system.schemas import Activity
from recommendation_system.schemas.common import CamelModel
from recommendation_system.schemas.plan_edit import MAX_VISITS_PER_DAY, PlannedVisitIn


class PersonalPlanUpdate(CamelModel):
    """Body of PUT: the day's visits as the traveler arranged them. Same shape and rules as one day of
    PUT /trips/{id}/plan/days: only the place, its order and its times come from the client."""

    activities: list[PlannedVisitIn] = Field(default_factory=list, max_length=MAX_VISITS_PER_DAY)


class PersonalPlanOut(CamelModel):
    day_id: date
    # The group day's stop when this plan was made, and now. They differ after a regeneration moved the stops, and
    # the page says so instead of presenting the plan as current.
    stop_name: str
    group_stop_name: str
    stop_changed: bool
    activities: list[Activity]
    updated_at: datetime


class PersonalPlansOut(CamelModel):
    plans: list[PersonalPlanOut]
