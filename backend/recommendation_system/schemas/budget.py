"""What the trip costs each traveler, against their budget (budget/summary.py builds it)."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import Field

from recommendation_system.schemas.common import CamelModel

BudgetStatus = Literal["within", "over", "no_budget"]
TransportKind = Literal["flight", "ground", "fuel", "none"]


class TransportCost(CamelModel):
    """Getting to the trip and back: a round-trip flight (or train/bus when the departure city is close), or a
    road trip's fuel. Estimates from distance, not fares."""

    kind: TransportKind
    usd: float = 0.0
    distance_km: Optional[float] = None  # one way for a flight, the whole drive for fuel
    origin: Optional[str] = None
    destination: Optional[str] = None
    note: str = ""
    # Of usd, what reaching a destination trip's extra destinations comes to (flights between them, or fuel), so a
    # real fare found for the flight home can replace its own share without dropping the side trips.
    side_trips_usd: float = 0.0
    # The side trips' distance estimate, kept when real fares replaced some of it, so a different fare later can be
    # priced against it again (budget/lodging.py side_trips_with_fares). None: side_trips_usd is the estimate.
    side_trips_estimate_usd: Optional[float] = None


class DayCost(CamelModel):
    date: date
    activities_usd: float = 0.0
    meals_usd: float = 0.0
    local_transit_usd: float = 0.0
    total_usd: float = 0.0


class BudgetSummary(CamelModel):
    """Every figure is in USD per traveler, their share of a room included (lodging_usd): the budget is per
    traveler. A room's price is split among the people in it (budget/lodging.py)."""

    budget_usd: Optional[float] = None
    status: BudgetStatus = "no_budget"
    total_usd: float = 0.0
    transport: TransportCost
    activities_usd: float = 0.0
    meals_usd: float = 0.0
    local_transit_usd: float = 0.0
    remaining_usd: Optional[float] = None  # budget - total; negative when over
    # The cheapest version of this plan the planner could make (same days, pace and must-visits): what the
    # budget would need to be when it's over.
    cheapest_plan_usd: Optional[float] = None
    fitted: bool = False  # the plan was changed (cheaper places preferred) to fit the budget
    days: list[DayCost] = Field(default_factory=list)
    # Each traveler's share of the places to stay, in total_usd. None on plans priced before lodging was counted.
    lodging_usd: Optional[float] = None
    lodging_group_usd: Optional[float] = None  # every room, the whole trip
    lodging_room_usd: Optional[float] = None  # one room, the whole trip
    lodging_included: bool = False  # lodging_usd is from the trip's own hotel prices, not the estimate
    travelers: int = 1
    rooms: int = 1
    # Estimates for what the trip itself leaves out, which the page counts in its cost (BudgetTracker.liveTripBudget):
    # getting there priced as if travel suggestions were on (None when they are: `transport` already has it); a
    # night in a mid-range room there; and each traveler's share of that room over the plan's nights (what
    # lodging_usd is when no hotel is priced: suggestions off, or none found).
    transport_estimate: Optional[TransportCost] = None
    lodging_per_night_usd: Optional[float] = None  # one room
    lodging_estimate_usd: Optional[float] = None  # per traveler
    message: str = ""
