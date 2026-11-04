from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class HotelLocation(_CamelModel):
    latitude: float
    longitude: float
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    distance_to_center_km: Optional[float] = None


class HotelOption(_CamelModel):
    id: str
    name: str
    property_type: str = "hotel"  # hotel, motel, hostel, resort, apartment, bed_and_breakfast
    star_rating: Optional[float] = None
    review_score: Optional[float] = None  # 0.0 - 10.0 scale
    review_count: Optional[int] = None
    price_per_night_usd: float
    total_price_usd: float
    currency: str = "USD"
    price_formatted: Optional[str] = None
    is_benchmark_price: bool = False  # True when using market benchmark fallback pricing
    photo_url: Optional[str] = None
    booking_url: Optional[str] = None
    tier: str = "recommended"  # "budget", "recommended", "luxury"
    provider: str = "booking.com"  # "booking.com" or "osm_benchmark"
    amenities: list[str] = Field(default_factory=list)
    location: Optional[HotelLocation] = None
    description: Optional[str] = None


class HotelSearchResponse(_CamelModel):
    has_hotels: bool = False
    destination: str = ""
    check_in_date: Optional[str] = None
    check_out_date: Optional[str] = None
    nights: int = 1
    adults: int = 1
    hotel: Optional[HotelOption] = None
    options: list[HotelOption] = Field(default_factory=list)
    budget_options: list[HotelOption] = Field(default_factory=list)
    recommended_options: list[HotelOption] = Field(default_factory=list)
    luxury_options: list[HotelOption] = Field(default_factory=list)
    provider: str = "osm_benchmark"
    is_fallback: bool = False
    fallback_reason: Optional[str] = None
    # Set only on responses that changed the trip (select, refresh): the trip's version afterwards. Never stored.
    trip_version: Optional[int] = None


class StayHotels(_CamelModel):
    """Hotel suggestions for one place a road trip sleeps: a stop it stays at, or a night on the road."""

    kind: str  # "stop" or "road"
    stop_index: Optional[int] = None
    place_id: Optional[str] = None
    name: str
    latitude: float
    longitude: float
    check_in_date: str
    check_out_date: str
    nights: int
    dates: list[str] = Field(default_factory=list)  # the days whose night is spent here
    hotels: HotelSearchResponse


class TripStayHotels(_CamelModel):
    stays: list[StayHotels] = Field(default_factory=list)


class StayHotelSelect(_CamelModel):
    """Body of PUT /trips/{id}/hotels/stays/select: the hotel picked for the stay that starts on check_in_date."""

    check_in_date: str
    kind: str = "stop"
    hotel_id: str


class HotelSelectRequest(_CamelModel):
    option_index: Optional[int] = None
    hotel_id: Optional[str] = None

