"""A change set: what the assistant proposes to change about a trip, held for the traveler to preview and approve.

Nothing in a change set is applied when it's made. The edit tools build it during a turn (draft.py), the turn saves
it as "pending" with the plan version it was made against, and only the traveler's Apply writes it to the trip; Undo
puts back what it replaced. Story 10's conflict checks read the same type.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import Field

from recommendation_system.schemas import Activity
from recommendation_system.schemas.common import CamelModel, LatLngOut
from recommendation_system.schemas.plan_edit import PlanEditRequest

ChangeStatus = Literal["pending", "applied", "discarded", "undone"]
VisitChange = Literal["added", "removed", "moved", "retimed"]


class VisitView(CamelModel):
    """One visit as the preview card and the map show it."""

    place_id: Optional[str] = None
    name: str
    category: str
    start: str
    end: str
    is_meal: bool = False
    must_visit: bool = False
    image_url: Optional[str] = None
    location: Optional[LatLngOut] = None
    change: Optional[VisitChange] = None  # how this visit differs from the plan as it is


def visit_key(activity: Activity) -> str:
    """Identifies a visit across a change: its place, or for a planner placeholder ("Lunch on the road") its name."""
    return activity.place_id or f"name:{activity.name}"


def visit_view(activity: Activity, change: Optional[VisitChange] = None) -> VisitView:
    return VisitView(
        place_id=activity.place_id, name=activity.name, category=activity.category, start=activity.start_time,
        end=activity.end_time, is_meal=activity.is_meal, must_visit=activity.must_visit,
        image_url=activity.image_url, location=activity.location, change=change,
    )


class DayDiff(CamelModel):
    """One changed day: the visits before and after (after marks what's added, moved or retimed; removed visits are
    listed with change="removed" in before)."""

    date: date
    day_number: int
    stop_name: str
    before: list[VisitView] = Field(default_factory=list)
    after: list[VisitView] = Field(default_factory=list)


class FieldDiff(CamelModel):
    """A changed trip setting, in words: "Dates", "Nov 2 - Nov 4" -> "Nov 9 - Nov 11"."""

    field: str
    label: str
    before: str
    after: str


class ChangePreview(CamelModel):
    days: list[DayDiff] = Field(default_factory=list)
    fields: list[FieldDiff] = Field(default_factory=list)


class RecStatus(CamelModel):
    """A recommendation's status before a change moved it (scheduled <-> suggested), for Undo."""

    place_id: str
    status: str
    scheduled_date: Optional[date] = None


class ChangeSet(CamelModel):
    id: str
    trip_id: str
    conversation_id: str
    created_by: str
    created_at: datetime
    status: ChangeStatus = "pending"
    base_version: str  # plan_version it was made against: Apply refuses if the trip moved on
    after_version: Optional[str] = None  # plan_version right after Apply: Undo refuses if the trip moved on again
    summary: list[str] = Field(default_factory=list)  # the change log, one line per change
    plan_edit: Optional[PlanEditRequest] = None
    preview: ChangePreview = Field(default_factory=ChangePreview)
    before_recs: list[RecStatus] = Field(default_factory=list)  # set on Apply; the days it replaced are stored apart
    applied_at: Optional[datetime] = None
    applied_by: Optional[str] = None
    discarded_at: Optional[datetime] = None
    undone_at: Optional[datetime] = None
    undone_by: Optional[str] = None
