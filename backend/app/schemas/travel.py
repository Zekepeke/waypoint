"""Traveling mode's check-offs and place reviews (Sprint 3, Story 5): requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from app.schemas.trips import DayCompletion, TripStatus

CheckoffScope = Literal["group", "mine"]
MAX_REVIEW_CHARS = 2000


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class CheckoffOut(_CamelModel):
    """An activity checked off: on the group's plan (everyone sees it) or on the caller's own plan of that day."""

    scope: CheckoffScope
    day: int
    # The activity's key, as the planner's stops are keyed: its place id, "pin-{pinnedId}", or "act-{day}-{n}".
    activity_key: str
    name: str
    checked_at: datetime
    checked_by: str
    checked_by_username: Optional[str] = None


class TravelStateOut(_CamelModel):
    """GET /trips/{tripId}/travel: where the trip is and what's checked off (the group's, and the caller's own)."""

    status: TripStatus
    current_day: Optional[int] = None
    total_days: int
    completed_days: dict[str, DayCompletion] = Field(default_factory=dict)
    checkoffs: list[CheckoffOut] = Field(default_factory=list)
    version: int = 0


class PlaceReviewIn(_CamelModel):
    """Body of PUT /trips/{tripId}/reviews/{activityKey}: whole stars, 1 to 5, and a written review if they like (a
    rating alone is enough: the end-of-trip wrap-up asks for stars on every place)."""

    stars: int = Field(ge=1, le=5, strict=True)
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_REVIEW_CHARS)] = ""


class PlaceReviewOut(_CamelModel):
    activity_key: str
    place_name: str
    day: Optional[int] = None
    uid: str
    username: Optional[str] = None
    stars: int
    text: str
    created_at: datetime
    updated_at: datetime


class PlaceRating(_CamelModel):
    """A place's reviews on this trip, totalled."""

    average: float
    count: int


class PlaceReviewsOut(_CamelModel):
    """GET /trips/{tripId}/reviews: every review on the trip (newest first), and each place's average."""

    reviews: list[PlaceReviewOut] = Field(default_factory=list)
    places: dict[str, PlaceRating] = Field(default_factory=dict)


ActivityKeyStr = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,512}$")]


class TripReviewIn(_CamelModel):
    """Body of PUT /trips/{tripId}/trip-review: a member's rating of the whole trip (1-5 whole stars), their closing
    thoughts if they like, and their one favorite activity of it (its activity key; null for none)."""

    stars: int = Field(ge=1, le=5, strict=True)
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_REVIEW_CHARS)] = ""
    favorite_key: Optional[ActivityKeyStr] = None


class TripReviewOut(_CamelModel):
    uid: str
    username: Optional[str] = None
    stars: int
    text: str = ""
    # Their one favorite activity of the trip, when they picked one: its key, name and the day it's on.
    favorite_key: Optional[str] = None
    favorite_name: Optional[str] = None
    favorite_day: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class FavoriteTally(_CamelModel):
    """An activity members picked as their favorite of the trip, and who did."""

    name: str
    day: Optional[int] = None
    count: int
    uids: list[str] = Field(default_factory=list)


class TripReviewsOut(_CamelModel):
    """GET /trips/{tripId}/trip-review: every member's rating of the trip (newest first), the group's average, and
    the caller's own (None until they've rated it)."""

    reviews: list[TripReviewOut] = Field(default_factory=list)
    mine: Optional[TripReviewOut] = None
    average: Optional[float] = None
    count: int = 0
    # Each activity someone picked as their favorite, by activity key.
    favorites: dict[str, FavoriteTally] = Field(default_factory=dict)
