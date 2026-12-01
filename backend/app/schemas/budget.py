"""What a trip costs its group (Story S3-6): the plan's per-traveler estimate, with each room's hotel price split among
the people in it, added up for everyone and for each member (app/services/trip_costs.py builds it)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from app.schemas.trips import _CamelModel

CostKey = Literal["flights", "side_trips", "lodging", "food", "activities", "transit"]


class CostLine(_CamelModel):
    """One kind of cost: what each traveler pays for it and what it comes to for the group."""

    key: CostKey
    label: str
    per_person_usd: float  # on average: a room's share differs with how many share it
    group_usd: float
    estimated: bool = True  # from distance and price levels, not the trip's own fares or hotel prices
    note: str = ""


class RoomCost(_CamelModel):
    id: str
    name: str
    member_ids: list[str]
    stay_usd: Optional[float] = None  # the room for the whole trip (None: no lodging estimate)
    per_member_usd: Optional[float] = None


class MemberShare(_CamelModel):
    user_id: str
    username: Optional[str] = None
    room_id: Optional[str] = None
    lodging_usd: float = 0.0  # their room's price over the people in it
    share_usd: float  # everything else per traveler, plus lodging_usd


class TripCostEstimate(_CamelModel):
    travelers: int
    budget_per_person_usd: Optional[float] = None
    group_budget_usd: Optional[float] = None
    status: Literal["within", "over", "no_budget", "no_plan"] = "no_plan"
    per_person_usd: float = 0.0  # on average
    group_usd: float = 0.0
    lines: list[CostLine] = Field(default_factory=list)
    rooms: list[RoomCost] = Field(default_factory=list)
    members: list[MemberShare] = Field(default_factory=list)
    lodging_included: bool = False  # lodging is the trip's hotel prices, not the estimate
    message: str = ""
    trip_version: Optional[int] = None  # set when the call changed the trip (rooms arranged): its new version
