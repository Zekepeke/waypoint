from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import Field

from app.schemas.users import _CamelModel
from trip_assistant.changes.models import DayDiff, FieldDiff


class TripVersionOut(_CamelModel):
    """One version in a trip's history: the edit that made it, who and when, and what it changed."""

    version: int
    by: Optional[str] = None
    by_name: Optional[str] = None  # their username when they made it (None for a member whose profile is gone)
    at: Optional[datetime] = None
    summary: list[str] = Field(default_factory=list)
    restored_from: Optional[int] = None  # a restore: the version it put back
    partial: bool = False  # saved without the trip's flight and hotel searches (too big); restoring keeps the trip's
    is_current: bool = False  # the trip as it is now


class TripVersionsOut(_CamelModel):
    """Newest first; the first is the trip as it is now."""

    versions: list[TripVersionOut]


class TripVersionPreviewOut(_CamelModel):
    """An earlier version as the trip planner previews it: each day that differs from the trip now (matched by day
    number; `after` is the version's day, its visits marked by how they differ, `before` the trip's visits it doesn't
    have) and the trip settings that differ."""

    version: TripVersionOut
    days: list[DayDiff] = Field(default_factory=list)
    fields: list[FieldDiff] = Field(default_factory=list)
    must_visit: list[dict[str, Any]] = Field(default_factory=list)  # the version's must-visit list, as the trip stores it


class TripVersionRestoreOut(_CamelModel):
    """The trip's version after the restore (the restore is a new version itself)."""

    version: int
