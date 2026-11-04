"""What generation did with each must-visit place: planned, or left out and why (Story 13)."""

from __future__ import annotations

from typing import Literal, Optional

from recommendation_system.schemas.common import CamelModel

MustVisitStatus = Literal["scheduled", "unscheduled"]
MustVisitReason = Literal["not_found", "is_area", "outside_trip", "closed_on_trip_dates", "no_room"]

# Plain-language text for the UI, one per reason code. Chosen by the planner's own code, never by a model.
REASON_TEXT: dict[str, str] = {
    "not_found": "We couldn't find this place anymore.",
    "is_area": "This is a town or region. Add it as a stop instead.",
    "outside_trip": "It's outside the area this trip covers.",
    "closed_on_trip_dates": "It's closed on every day of the trip.",
    "no_room": "No day had room for it.",
}


class MustVisitResult(CamelModel):
    place_id: str
    name: str
    status: MustVisitStatus
    reason: Optional[MustVisitReason] = None  # only when unscheduled
    reason_text: Optional[str] = None
    # Only when scheduled: the id of the itinerary stop that is this place, which can differ from `placeId` (the id it
    # was picked by) when search also found it under another id. Lets a page tie a stop back to the member's entry.
    planned_place_id: Optional[str] = None

    @classmethod
    def scheduled(cls, place_id: str, name: str, planned_place_id: Optional[str] = None) -> "MustVisitResult":
        return cls(place_id=place_id, name=name, status="scheduled", planned_place_id=planned_place_id or place_id)

    @classmethod
    def unscheduled(cls, place_id: str, name: str, reason: MustVisitReason) -> "MustVisitResult":
        return cls(place_id=place_id, name=name, status="unscheduled", reason=reason, reason_text=REASON_TEXT[reason])
