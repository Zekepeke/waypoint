from __future__ import annotations

from typing import Optional

from app.schemas.places import TripRouteResult
from app.schemas.trips import TripOut
from recommendation_system.schemas import TripPlanResponse
from recommendation_system.schemas.common import CamelModel


class TripWorkspace(CamelModel):
    """Everything the planning page shows for a trip, in one response."""

    trip: TripOut
    plan: TripPlanResponse
    # Road trips with 2+ stops; None for destination trips, or when the route can't be drawn right now.
    route: Optional[TripRouteResult] = None


class PreviewRating(CamelModel):
    average: Optional[float] = None
    count: int = 0


class TripPreview(CamelModel):
    """A trip as Browse Trips and the homepage show it (GET /trips/{tripId}/preview), stored whole so opening it is one
    read (services/browse_index.py): the trip and its plan as a visitor sees them, its route, its ratings, and whether
    the caller is on it."""

    trip: TripOut
    plan: TripPlanResponse
    route: Optional[TripRouteResult] = None
    rating: PreviewRating = PreviewRating()
    mine: bool = False
