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
