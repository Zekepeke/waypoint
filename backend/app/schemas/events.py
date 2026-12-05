"""GET /trips/{tripId}/events: events near a trip day (Story 10), from Ticketmaster Discovery."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

EventKind = Literal["music", "sports", "arts", "film", "family", "other"]
# Why the list is empty when it isn't just "nothing on": the page says events aren't available.
UnavailableReason = Literal["not_configured", "provider_error", "no_location"]


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class EventVenue(_CamelModel):
    name: str
    lat: float
    lng: float
    place_id: Optional[str] = None  # the provider's venue id


class EventPriceRange(_CamelModel):
    min: Optional[float] = None
    max: Optional[float] = None
    currency: Optional[str] = None


class EventOut(_CamelModel):
    id: str
    name: str
    url: Optional[str] = None
    image: Optional[str] = None
    venue: EventVenue
    local_date: date
    local_time: Optional[str] = None  # "HH:MM"; None when the time isn't announced (time_tba)
    time_tba: bool = False
    timezone: Optional[str] = None
    classification: EventKind = "other"
    price_range: Optional[EventPriceRange] = None


class EventsResponse(_CamelModel):
    date: date
    events: list[EventOut] = Field(default_factory=list)
    available: bool = True
    reason: Optional[UnavailableReason] = None
    # "sample": production without a Ticketmaster key, the sample events (the page labels them "Sample events").
    # "fixture": the same events in development with EVENTS_FIXTURE, unlabeled.
    source: Literal["ticketmaster", "fixture", "cache", "sample"] = "ticketmaster"
