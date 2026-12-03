"""A change set: what the assistant proposes to change about a trip, held for the traveler to preview and approve.

Nothing in a change set is applied when it's made. The edit tools build it during a turn (draft.py), the turn saves
it as "pending" with the plan version it was made against, and only the traveler's Apply writes it to the trip; Undo
puts back what it replaced. Story 10's conflict checks read the same type.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import Field

from app.schemas.pinned_items import PinnedItem
from recommendation_system.schemas import Activity, Day, Recommendation
from recommendation_system.schemas.day_reasons import DayReason
from recommendation_system.schemas.common import CamelModel, LatLngOut
from recommendation_system.schemas.plan_edit import PlanEditRequest

# "applying": a change to the trip's settings is being written and the plan made again (it takes a few seconds,
# outside one transaction); a second Apply meanwhile is refused.
ChangeStatus = Literal["pending", "applying", "applied", "discarded", "undone"]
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
    source: Optional[str] = None  # Story 12: "pinned", "user" (the traveler's own) or the planner's; the card marks kept ones


def visit_key(activity: Activity) -> str:
    """Identifies a visit across a change: its place, or for a planner placeholder ("Lunch on the road") its name."""
    return activity.place_id or f"name:{activity.name}"


def visit_view(activity: Activity, change: Optional[VisitChange] = None) -> VisitView:
    return VisitView(
        place_id=activity.place_id, name=activity.name, category=activity.category, start=activity.start_time,
        end=activity.end_time, is_meal=activity.is_meal, must_visit=activity.must_visit,
        image_url=activity.image_url, location=activity.location, change=change, source=activity.source,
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


class PlaceRef(CamelModel):
    place_id: str
    name: str


class TripFieldChanges(CamelModel):
    """New values for the trip's settings, each written by the route that already changes it (/dates, /budget,
    /preferences, /must-visit, /stops, /excluded-locations). Lists are the whole new list. Any of them means planning again."""

    start_date: Optional[date] = None
    end_date: Optional[date] = None
    budget: Optional[float] = None
    pace: Optional[str] = None
    styles: Optional[list[str]] = None
    must_visit: Optional[list[PlaceRef]] = None
    stops: Optional[list[PlaceRef]] = None  # a road trip's stops start to end; a destination trip's, main one first
    excluded: Optional[list[PlaceRef]] = None  # the places the planner leaves out (PUT /excluded-locations)

    def field_paths(self) -> list[str]:
        """The trip document's fields those routes write (besides updatedAt), which Undo puts back."""
        paths: list[str] = []
        if self.start_date is not None:
            paths += ["startDate", "endDate", "pinnedItems"]  # /dates flags the pinned items outside the new dates
        if self.budget is not None:
            paths.append("preferences.budget")
        if self.pace is not None:
            paths.append("preferences.pace")
        if self.styles is not None:
            paths += ["preferences.styles", "preferences.tripStyles"]
        if self.must_visit is not None:
            paths.append("mustVisit")
        if self.stops is not None:
            # The road trip's fields and the destination trip's: Undo deletes those that weren't there before.
            paths += ["stops", "stopsAlongWay", "stopsAlongWayPlaceIds", "additionalStops", "additionalStopPlaceIds"]
        if self.excluded is not None:
            paths += ["excludedLocations", "preferences.excludedLocations"]
        return paths


class RecStatus(CamelModel):
    """A recommendation's status before a change moved it (scheduled <-> suggested), for Undo."""

    place_id: str
    status: str
    scheduled_date: Optional[date] = None


class ConflictView(CamelModel):
    """A conflict as stored and shown on the card (conflicts/check.py): its kind, the exact reason, and the figures
    behind it (minutes, rain chance, amount over budget)."""

    kind: str
    message: str
    day: Optional[int] = None
    detail: dict[str, float | int | str] = Field(default_factory=dict)


class EventLine(CamelModel):
    """An event a change pins, as its card line shows it."""

    title: str
    start: str
    end: str
    venue: str
    sample: bool = False  # from the development fixture, not a real listing


class ProposalLine(CamelModel):
    """One change in a proposal, for its card (Story 12): a day planned again (with its settings and the planner's
    reasons), an event pinned, or another edit or setting in words."""

    kind: Literal["replan", "event", "edit", "settings"]
    text: str
    on_date: Optional[date] = None
    day_number: Optional[int] = None
    pace: Optional[str] = None
    indoor_only: bool = False
    reasons: list[DayReason] = Field(default_factory=list)
    event: Optional[EventLine] = None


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
    # What the change runs into that the traveler should know (a place closed then, a tight connection); it's
    # proposed anyway, since they asked for it.
    warnings: list[str] = Field(default_factory=list)
    conflicts: list[ConflictView] = Field(default_factory=list)  # the warnings, structured (Story 10)
    # Story 10: versions of a conflicted change without its conflicts, each its own pending change set, offered on the
    # same card. Applying one discards the others (and the original); applying the original discards them.
    alternative_ids: list[str] = Field(default_factory=list)
    alternative_of: Optional[str] = None  # set on an alternative: the change it's an alternative to
    label: Optional[str] = None  # an alternative's one-line description ("Louvre Museum on day 3 at 09:00 instead")
    plan_edit: Optional[PlanEditRequest] = None
    # Places the plan edit books that the trip's data doesn't have yet (changes/booking.py): added on Apply.
    new_places: list[Recommendation] = Field(default_factory=list)
    trip_changes: Optional[TripFieldChanges] = None  # applying these plans the trip again
    preview: ChangePreview = Field(default_factory=ChangePreview)
    # Set on Apply, for Undo: the places' statuses a plan edit moved (the days it replaced, and a settings change's
    # trip fields and generation record, are stored apart: repository.py).
    before_recs: list[RecStatus] = Field(default_factory=list)
    applied_at: Optional[datetime] = None
    applied_by: Optional[str] = None
    discarded_at: Optional[datetime] = None
    undone_at: Optional[datetime] = None
    undone_by: Optional[str] = None
    # Not the assistant's: a day planned again by the traveler (recommendation_system/api/regenerate_day.py), applied
    # as it's made, with the days it writes. Undo puts back the days it replaced like any change's.
    kind: Optional[Literal["regenerate_day"]] = None
    replace_days: Optional[list[Day]] = None
    # Story 12, an assistant change: replace_days are days planned again (replan_day) or with an event pinned
    # (propose_event), saved exactly as previewed, each checked against its hash here (Story 11's day_hash); the
    # plan_edit covers the other days. pin_items are the events it pins, added to trip.pinnedItems on Apply.
    replace_hashes: list[str] = Field(default_factory=list)
    pin_items: list[PinnedItem] = Field(default_factory=list)
    lines: list[ProposalLine] = Field(default_factory=list)  # Story 12: one per change, for the card
    left_out: list[str] = Field(default_factory=list)  # Story 12: what the proposal check left out, and why

    @property
    def replans(self) -> bool:
        return self.trip_changes is not None

    @property
    def group_root(self) -> str:
        """The id of the change its card is for: the original, for an alternative."""
        return self.alternative_of or self.id
