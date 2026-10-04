from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

TripType = Literal["destination", "road_trip"]
Pace = Literal["relaxed", "moderate", "packed"]
Visibility = Literal["private", "link", "public"]
StopFrequency = Literal["few", "some", "many"]
RouteStyle = Literal["fastest", "scenic"]


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class TripPreferencesInput(_CamelModel):
    budget: Optional[float] = Field(default=None, ge=0)
    pace: Pace = "moderate"
    trip_styles: list[str] = Field(default_factory=list)
    max_off_path_miles: Optional[float] = Field(default=None, gt=0, le=50)
    preferred_airline: Optional[str] = None
    preferred_hotel: Optional[str] = None
    suggest_hotels: bool = True
    suggest_transport: bool = True
    max_drive_hours_per_day: Optional[float] = Field(default=None, gt=0, le=16)
    stop_frequency: StopFrequency = "some"
    detour_km: Optional[float] = Field(default=None, gt=0, le=50)
    route_style: RouteStyle = "fastest"


class TripPreferencesOut(_CamelModel):
    budget: Optional[float] = None
    pace: Pace = "moderate"
    trip_styles: list[str] = Field(default_factory=list)
    max_off_path_miles: Optional[float] = None
    preferred_airline: Optional[str] = None
    preferred_hotel: Optional[str] = None
    suggest_hotels: bool = True
    suggest_transport: bool = True
    max_drive_hours_per_day: Optional[float] = None
    stop_frequency: StopFrequency = "some"
    detour_km: Optional[float] = None
    route_style: RouteStyle = "fastest"



class TripCreate(_CamelModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    trip_type: TripType
    start_date: date
    end_date: date
    is_round_trip: bool = False
    visibility: Visibility = "private"

    # Destination Trip inputs
    primary_destination: Optional[str] = None
    additional_stops: list[str] = Field(default_factory=list)

    # Road Trip inputs
    starting_city: Optional[str] = None
    ending_city: Optional[str] = None
    stops_along_way: list[str] = Field(default_factory=list)

    preferences: TripPreferencesInput = Field(default_factory=TripPreferencesInput)

    @model_validator(mode="after")
    def _validate_dates_and_destinations(self) -> "TripCreate":
        if not self.name or not self.name.strip():
            raise ValueError("Trip name is required")
        if self.end_date < self.start_date:
            raise ValueError("endDate must be on or after startDate")
        if self.preferences.budget is None or self.preferences.budget <= 0:
            raise ValueError("Budget is required and must be greater than 0")
        if self.trip_type == "destination":
            if not self.primary_destination:
                raise ValueError("primaryDestination is required for a destination trip")
        elif self.trip_type == "road_trip":
            if self.is_round_trip and not self.ending_city and self.starting_city:
                self.ending_city = self.starting_city
            if not self.starting_city or not self.ending_city:
                raise ValueError("startingCity and endingCity are required for a road trip")
        return self


class TripMember(_CamelModel):
    role: str = "owner"
    joined_at: datetime
    sharing_location: bool = False
    last_latitude: Optional[float] = None
    last_longitude: Optional[float] = None


class TripOut(_CamelModel):
    id: str
    name: str
    trip_type: TripType
    start_date: date
    end_date: date
    is_round_trip: bool
    visibility: Visibility
    destination_summary: str

    primary_destination: Optional[str] = None
    additional_stops: list[str] = Field(default_factory=list)

    starting_city: Optional[str] = None
    ending_city: Optional[str] = None
    stops_along_way: list[str] = Field(default_factory=list)

    preferences: TripPreferencesOut
    trip_members: dict[str, TripMember] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    share_link: Optional[str] = None
    packing_list: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_trip_members(cls, data: Any) -> Any:
        if isinstance(data, dict):
            members = data.get("trip_members") or data.get("tripMembers")
            if isinstance(members, list):
                norm: dict[str, Any] = {}
                for idx, m in enumerate(members):
                    if isinstance(m, dict):
                        uid = m.get("userId") or m.get("user_id") or m.get("uid") or f"member_{idx}"
                        norm[uid] = m
                data["trip_members"] = norm
        return data
