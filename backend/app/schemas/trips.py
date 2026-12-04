from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, computed_field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.schemas.flights import FlightRouteResponse, SideTripFlights, sync_preferred_airlines
from app.schemas.hotels import HotelSearchResponse, StayHotels
from app.services import must_visit_rules as rules
from app.services.content_filter import allowed_trip_name

# A trip's name as a traveler gives it (creating, editing or renaming the trip): others see it on invites, Browse
# Trips and copies, so no profanity or slurs (services/content_filter.py).
TripName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
                     AfterValidator(allowed_trip_name)]
from recommendation_system.config import get_recommender_config
from recommendation_system.schemas.request import check_off_path
from app.schemas.pinned_items import PinnedItem

TripType = Literal["destination", "road_trip"]
Pace = Literal["relaxed", "moderate", "packed"]
Visibility = Literal["private", "link", "public"]
StopFrequency = Literal["few", "some", "many"]
RouteStyle = Literal["fastest", "scenic"]


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PlaceItem(_CamelModel):
    place_id: str
    name: str
    description: Optional[str] = None
    types: list[str] = Field(default_factory=list)


def _only_places(value: Any) -> Any:
    """Excluded activities as places; anything else saved there (an early draft stored bare names) is dropped."""
    return [v for v in value if isinstance(v, (dict, PlaceItem))] if isinstance(value, list) else value


class TripPreferencesInput(_CamelModel):
    budget: Optional[float] = Field(default=None, ge=0)
    pace: Pace = "moderate"
    styles: list[str] = Field(default_factory=list)
    trip_styles: list[str] = Field(default_factory=list)
    accommodations: list[str] = Field(default_factory=list)
    excluded_accommodations: list[str] = Field(default_factory=list)
    max_off_path_miles: Optional[float] = Field(default=None, ge=0)  # legacy; detourKm wins
    # What the creation form also asks for, kept so editing the trip shows them (not used by planning yet).
    activities: list[str] = Field(default_factory=list)
    activity_requests: Optional[str] = Field(default=None, max_length=1000)
    accommodation_requests: Optional[str] = Field(default=None, max_length=1000)
    daily_driving_distance: Optional[float] = Field(default=None, gt=0, le=1500)  # miles, road trips
    preferred_airline: Optional[str] = None  # the first of preferred_airlines, for what reads only one
    preferred_airlines: list[str] = Field(default_factory=list)
    preferred_hotel: Optional[str] = None
    suggest_hotels: bool = True
    suggest_transport: bool = True
    max_drive_hours_per_day: Optional[float] = Field(default=None, gt=0, le=16)
    stop_frequency: StopFrequency = "some"
    # How far off the trip the traveler will go, km: off the route on a road trip, past the destination's bounds on a
    # destination trip. Bounds per trip type in the recommender's off_path config (checked by TripCreate).
    detour_km: Optional[float] = Field(default=None, ge=0)
    route_style: RouteStyle = "fastest"
    # Set when the traveler narrows detourKm after picking must-visits: the range those were accepted under, so
    # they stay on the trip (PUT /trips/{tripId}/preferences). Never set by trip creation.
    must_visit_detour_km: Optional[float] = Field(default=None, ge=0)
    excluded_locations: list[PlaceItem] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    # Single places (a museum, a restaurant) left out of the plan by id and name. Unlike excluded locations,
    # nothing around them is: excluding one sight doesn't empty the streets near it.
    excluded_activities: list[PlaceItem] = Field(default_factory=list)
    excluded_airlines: list[str] = Field(default_factory=list)  # flights on these are never offered

    _activities_are_places = field_validator("excluded_activities", mode="before")(_only_places)

    @property
    def off_path_km(self) -> Optional[float]:
        if self.detour_km is not None:
            return self.detour_km
        return None if self.max_off_path_miles is None else round(self.max_off_path_miles * 1.60934, 1)

    @model_validator(mode="after")
    def _sync_styles(self) -> "TripPreferencesInput":
        if self.styles and not self.trip_styles:
            self.trip_styles = self.styles
        elif self.trip_styles and not self.styles:
            self.styles = self.trip_styles
        self.preferred_airlines, self.preferred_airline = sync_preferred_airlines(
            self.preferred_airlines, self.preferred_airline)
        return self


class TripPreferencesOut(_CamelModel):
    budget: Optional[float] = None
    pace: Pace = "moderate"
    styles: list[str] = Field(default_factory=list)
    trip_styles: list[str] = Field(default_factory=list)
    accommodations: list[str] = Field(default_factory=list)
    excluded_accommodations: list[str] = Field(default_factory=list)
    max_off_path_miles: Optional[float] = None
    activities: list[str] = Field(default_factory=list)
    activity_requests: Optional[str] = None
    accommodation_requests: Optional[str] = None
    daily_driving_distance: Optional[float] = None
    preferred_airline: Optional[str] = None
    preferred_airlines: list[str] = Field(default_factory=list)  # saved trips with one airline read it as the list
    preferred_hotel: Optional[str] = None
    suggest_hotels: bool = True
    suggest_transport: bool = True
    max_drive_hours_per_day: Optional[float] = None
    stop_frequency: StopFrequency = "some"
    detour_km: Optional[float] = None
    route_style: RouteStyle = "fastest"
    must_visit_detour_km: Optional[float] = None
    excluded_locations: list[PlaceItem] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    excluded_activities: list[PlaceItem] = Field(default_factory=list)
    excluded_airlines: list[str] = Field(default_factory=list)

    _activities_are_places = field_validator("excluded_activities", mode="before")(_only_places)

    @model_validator(mode="after")
    def _one_airline_or_several(self) -> "TripPreferencesOut":
        self.preferred_airlines, self.preferred_airline = sync_preferred_airlines(
            self.preferred_airlines, self.preferred_airline)
        return self


class LatLngIn(_CamelModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class MustVisitPlace(_CamelModel):
    """A specific place the traveler wants on the trip no matter what (from POST /locations/must-visit/search)."""

    place_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,512}$")]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    address: Optional[str] = None
    location: Optional[LatLngIn] = None
    types: list[str] = Field(default_factory=list)
    primary_type: Optional[str] = None
    # Set by the backend, never taken from a request: who added it and when. Read from a trip, an old entry without
    # them is filled in (id = its place id, added by the owner) by TripOut.
    id: Optional[str] = None
    added_by: Optional[str] = None  # uid of the trip member who added it
    added_by_username: Optional[str] = None
    added_at: Optional[datetime] = None
    added_by_vote: Optional[bool] = None  # a majority of the group voted for it (Story 41)


class MustVisitAdd(_CamelModel):
    """Body of POST /trips/{tripId}/must-visit: one place picked from the must-visit search. The backend loads the
    place itself, so only its id is used (the name is for messages)."""

    place_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,512}$")]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class MustVisitList(_CamelModel):
    """GET /trips/{tripId}/must-visit: the trip's shared list, each entry with who added it."""

    must_visit: list[MustVisitPlace] = Field(default_factory=list)
    version: int = 0


class MustVisitUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/must-visit: the trip's whole must-visit list."""

    must_visit: list[MustVisitPlace] = Field(default_factory=list)


class NameUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/name: the trip's new name (same rules as when it was created)."""

    name: TripName


class StopsUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/stops: a road trip's whole list of stops, start to end, each from the location
    search (place id and name)."""

    stops: list[PlaceItem] = Field(min_length=2, max_length=20)


class TripCopyRequest(_CamelModel):
    """Body of POST /trips/{tripId}/copy: the copy's dates (at least as many days as the original) and whether it
    suggests flights and hotels."""

    start_date: date
    end_date: date
    suggest_hotels: bool = True
    suggest_transport: bool = True
    # A destination trip's new departure city (where its flights leave from), picked from the place search; left out
    # to keep the original's.
    starting_city: Optional[str] = Field(default=None, min_length=1, max_length=200)
    starting_city_place_id: Optional[str] = Field(default=None, min_length=1, max_length=300)

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> "TripCopyRequest":
        if (self.starting_city is None) != (self.starting_city_place_id is None):
            raise ValueError("startingCity and startingCityPlaceId go together")
        if self.end_date < self.start_date:
            raise ValueError("endDate must be on or after startDate")
        return self


class TripCopyOut(_CamelModel):
    """The new trip, and whether the original's plan came with it (False: generate one for the new dates)."""

    trip: TripOut
    plan_copied: bool


TRIP_DESCRIPTION_MAX = 500


class DescriptionUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/description: what the trip is about, for people browsing it. Blank clears it."""

    description: str = Field(default="", max_length=TRIP_DESCRIPTION_MAX)


class VisibilityUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/visibility: whether anyone with the trip's link can view it, and whether it's
    listed in Browse Trips (left out: unchanged). A listed trip must be public; making it private unlists it."""

    is_public: bool
    is_listed: Optional[bool] = None

    @model_validator(mode="after")
    def _listed_needs_public(self) -> "VisibilityUpdate":
        if self.is_listed and not self.is_public:
            raise ValueError("Only a public trip can be listed in Browse Trips")
        return self


BudgetBand = Literal["budget", "moderate", "premium"]


class MapPoint(_CamelModel):
    lat: float
    lng: float


class BrowseTripOut(_CamelModel):
    """A trip listed in Browse Trips (GET /trips/browse). Only what a stranger may see: no members' emails or ids,
    and no budget, only how it spends per day (budget_band) to filter by."""

    id: str
    name: str
    trip_type: TripType
    start_date: date
    end_date: date
    destination_summary: str
    description: Optional[str] = None
    owner_username: Optional[str] = None
    pace: Pace = "moderate"
    styles: list[str] = Field(default_factory=list)
    # The owner chose no styles, so `styles` are the ones its plan shows (TripOut.derived_styles).
    styles_inferred: bool = False
    # Where the trip goes, for a map preview: its stops in order (TripOut.map_points); [] when not known yet.
    map_points: list[MapPoint] = Field(default_factory=list)
    image_url: Optional[str] = None
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None  # the photo's page (its license and author), for the credit's link
    # Travelers' ratings of the trip (app/services/ratings.py): their average, 1-5, and how many; None with none.
    rating_average: Optional[float] = None
    rating_count: int = 0
    # The trip's whole budget per traveler, as a band (app/services/trips.budget_band); None when it has no budget.
    budget_band: Optional[BudgetBand] = None
    # What the trip comes to for one traveler, as its plan is (the preview's total: its visits, meals and getting
    # around, plus estimates for places to stay and travel there and back), not the budget its owner set. None
    # until its preview has been built (services/browse_index.py).
    cost_usd: Optional[float] = None
    # What its plan spends a day (TripOut.daily_cost_usd): only for recommending it (services/browse.py), never sent.
    daily_cost_usd: Optional[float] = Field(default=None, exclude=True)
    updated_at: datetime


class BrowsePageOut(_CamelModel):
    """A page of Browse Trips (GET /trips/browse/page): the next trips that match, and where the next page starts
    (None: no more)."""

    items: list[BrowseTripOut]
    next_cursor: Optional[str] = None


class SuggestedTripOut(_CamelModel):
    trip: BrowseTripOut
    reason: str


class CollectionRowOut(_CamelModel):
    """One of Browse Trips' collections (frontend/src/lib/browseCollections.ts names them): its best rated trips,
    and whether it has more than these."""

    id: str
    items: list[BrowseTripOut]
    more: bool = False


class CollectionsOut(_CamelModel):
    """Browse Trips' Collections tab in one response (GET /trips/browse/collections): every collection with trips."""

    collections: list[CollectionRowOut]


class SuggestedPageOut(_CamelModel):
    """A page of Suggested for You (GET /trips/browse/suggested). `why`: there are no picks of the traveler's own
    (signed_out, no_taste: no styles or trips to go on, no_match: nothing listed matches), and these are a few
    curated trips instead; None when they're the traveler's own picks."""

    items: list[SuggestedTripOut]
    next_offset: Optional[int] = None
    why: Optional[Literal["signed_out", "no_taste", "no_match"]] = None


class RatingIn(_CamelModel):
    """Body of PUT /trips/{tripId}/rating: 1 to 5 stars, in half stars."""

    stars: float


class RatingOut(_CamelModel):
    """The caller's rating of the trip (None: not rated yet) and the trip's ratings now."""

    my_rating: Optional[float] = None
    average: Optional[float] = None
    count: int = 0


class FeaturedRoutePoint(_CamelModel):
    lat: float
    lng: float


class FeaturedTripOut(_CamelModel):
    """A premade trip as the landing page's card shows it (GET /trips/featured): counted from the trip's own plan
    when it was seeded (app/premade/build.py), so the card and the trip it opens agree."""

    id: str
    name: str
    trip_type: TripType
    destination_summary: str
    days: int
    stops: int
    route: list[FeaturedRoutePoint] = Field(default_factory=list)


class BudgetUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/budget: one traveler's budget for the trip, USD."""

    budget: float = Field(gt=0, le=1_000_000)


class PreferencesUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/preferences: any of the trip's pace, styles, off-path distance (km),
    accommodations, preferred airline, activities, the form's free-text requests and daily driving distance (null
    clears the optional ones). Fields left out are kept."""

    pace: Optional[Pace] = None
    styles: Optional[list[str]] = None
    detour_km: Optional[float] = Field(default=None, ge=0)
    accommodations: Optional[list[str]] = None
    preferred_airline: Optional[str] = None
    preferred_airlines: Optional[list[str]] = None  # replaces preferred_airline (it becomes the first)
    activities: Optional[list[str]] = None
    activity_requests: Optional[str] = Field(default=None, max_length=1000)
    accommodation_requests: Optional[str] = Field(default=None, max_length=1000)
    daily_driving_distance: Optional[float] = Field(default=None, gt=0, le=1500)
    excluded_locations: Optional[list[PlaceItem]] = None
    excluded_styles: Optional[list[str]] = None
    excluded_accommodations: Optional[list[str]] = None
    excluded_activities: Optional[list[PlaceItem]] = None
    excluded_airlines: Optional[list[str]] = None
    suggest_hotels: Optional[bool] = None
    suggest_transport: Optional[bool] = None

    @model_validator(mode="after")
    def _validate(self) -> "PreferencesUpdate":
        if not self.model_fields_set:
            raise ValueError("Change at least one preference.")
        if self.styles is not None:
            known = get_recommender_config().styles
            unknown = [s for s in self.styles if s not in known]
            if unknown:
                raise ValueError(f"Unknown trip styles: {', '.join(unknown)}.")
            if not self.styles:
                raise ValueError("Pick at least one trip style.")
            self.styles = list(dict.fromkeys(self.styles))
        return self


class ExcludedLocationsUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/excluded-locations: the trip's excluded locations."""

    excluded_locations: list[PlaceItem] = Field(default_factory=list)


class DatesUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/dates: new start and end dates for the trip."""

    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _validate_dates(self) -> "DatesUpdate":
        check_dates(self.start_date, self.end_date)
        return self


def check_dates(start_date: date, end_date: date) -> None:
    """Validate that a trip's date range is ordered and within the maximum trip length."""
    if end_date < start_date:
        raise ValueError("Return date cannot be earlier than departure date.")
    days = (end_date - start_date).days + 1
    max_days = get_recommender_config().limits.max_trip_days
    if days > max_days:
        raise ValueError(f"Trips are limited to at most {max_days} days.")


def check_budget(budget: float, start_date: date, end_date: date) -> None:
    """A budget has to be one a trip can be planned around: not $10 for a week."""
    days = (end_date - start_date).days + 1
    floor = get_recommender_config().budget.min_per_day_usd * days
    if budget < floor:
        raise ValueError(f"A budget of ${budget:,.0f} is too low to plan {days} day{'s' if days != 1 else ''} "
                         f"around. Enter at least ${floor:,.0f}.")



class TripCreate(_CamelModel):
    name: TripName
    trip_type: TripType
    start_date: date
    end_date: date
    is_round_trip: bool = False
    round_trip: Optional[bool] = None
    visibility: Visibility = "private"
    is_public: bool = False
    shared_user_ids: list[str] = Field(default_factory=list)
    is_shared_on_homepage: bool = False

    # Stops array (matches recommendation system StopInput)
    stops: list[PlaceItem] = Field(default_factory=list)

    # Destination Trip inputs
    primary_destination: Optional[str] = None
    primary_destination_place_id: Optional[str] = None
    additional_stops: list[str] = Field(default_factory=list)
    additional_stop_place_ids: list[str] = Field(default_factory=list)

    # Road Trip inputs
    starting_city: Optional[str] = None
    starting_city_place_id: Optional[str] = None
    ending_city: Optional[str] = None
    ending_city_place_id: Optional[str] = None
    stops_along_way: list[str] = Field(default_factory=list)
    stops_along_way_place_ids: list[str] = Field(default_factory=list)

    # Verified structured stops
    verified_stops: list[PlaceItem] = Field(default_factory=list)

    must_visit: list[MustVisitPlace] = Field(default_factory=list)

    excluded_locations: list[PlaceItem] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    excluded_accommodations: list[str] = Field(default_factory=list)

    image_url: Optional[str] = None
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    flight_route: Optional[FlightRouteResponse] = None
    hotel_options: Optional[HotelSearchResponse] = None

    preferences: TripPreferencesInput = Field(default_factory=TripPreferencesInput)

    @model_validator(mode="after")
    def _validate_dates_and_destinations(self) -> "TripCreate":
        if self.excluded_locations and not self.preferences.excluded_locations:
            self.preferences.excluded_locations = self.excluded_locations
        elif self.preferences.excluded_locations and not self.excluded_locations:
            self.excluded_locations = self.preferences.excluded_locations
        if self.excluded_styles and not self.preferences.excluded_styles:
            self.preferences.excluded_styles = self.excluded_styles
        elif self.preferences.excluded_styles and not self.excluded_styles:
            self.excluded_styles = self.preferences.excluded_styles
        if self.excluded_accommodations and not self.preferences.excluded_accommodations:
            self.preferences.excluded_accommodations = self.excluded_accommodations
        elif self.preferences.excluded_accommodations and not self.excluded_accommodations:
            self.excluded_accommodations = self.preferences.excluded_accommodations
        if not self.name or not self.name.strip():
            raise ValueError("Trip name is required")
        if self.end_date < self.start_date:
            raise ValueError("endDate must be on or after startDate")
        if self.preferences.budget is None or self.preferences.budget <= 0:
            raise ValueError("Budget is required and must be greater than 0")
        check_budget(self.preferences.budget, self.start_date, self.end_date)
        check_off_path(self.trip_type, self.preferences.off_path_km)

        if self.round_trip is not None:
            self.is_round_trip = self.round_trip
        else:
            self.round_trip = self.is_round_trip

        if self.is_public:
            self.visibility = "public"
        elif self.visibility == "public":
            self.is_public = True

        if self.trip_type == "destination":
            if not self.primary_destination or not self.primary_destination.strip():
                raise ValueError("primaryDestination is required for a destination trip")
            if (
                self.starting_city
                and self.primary_destination
                and self.starting_city.strip().lower() == self.primary_destination.strip().lower()
            ):
                raise ValueError("Destination cannot be the same as the starting city")
            if (
                self.starting_city_place_id
                and self.primary_destination_place_id
                and not self.starting_city_place_id.startswith(("start_", "dest_"))
                and self.starting_city_place_id == self.primary_destination_place_id
            ):
                raise ValueError("Destination cannot be the same as the starting city")
            if (
                (self.primary_destination_place_id and self.primary_destination_place_id.startswith("custom_"))
                or (self.starting_city_place_id and self.starting_city_place_id.startswith("custom_"))
            ):
                raise ValueError("Please select a valid, verified destination from the location search")
            if not self.stops and self.primary_destination:
                pid = self.primary_destination_place_id or "dest_place_id"
                self.stops = [PlaceItem(place_id=pid, name=self.primary_destination)]
        elif self.trip_type == "road_trip":
            if self.is_round_trip and not self.ending_city and self.starting_city:
                self.ending_city = self.starting_city
                if not self.ending_city_place_id and self.starting_city_place_id:
                    self.ending_city_place_id = self.starting_city_place_id
            if not self.starting_city or not self.ending_city:
                raise ValueError("startingCity and endingCity are required for a road trip")
            if not self.stops and self.starting_city and self.ending_city:
                stops_list = [
                    PlaceItem(place_id=self.starting_city_place_id or "start_city_id", name=self.starting_city)
                ]
                for idx, w_name in enumerate(self.stops_along_way):
                    pid = (
                        self.stops_along_way_place_ids[idx]
                        if idx < len(self.stops_along_way_place_ids)
                        else f"waypoint_{idx + 1}"
                    )
                    stops_list.append(PlaceItem(place_id=pid, name=w_name))
                stops_list.append(
                    PlaceItem(place_id=self.ending_city_place_id or "end_city_id", name=self.ending_city)
                )
                self.stops = stops_list
        return self


class TripMember(_CamelModel):
    user_id: Optional[str] = None
    username: Optional[str] = None
    # No email: a trip's members are shown to everyone who can view it (public trips included). Old trips still
    # store one on the member record; it is simply never returned.
    photo_url: Optional[str] = None
    role: str = "owner"
    joined_at: datetime
    sharing_location: bool = False
    last_latitude: Optional[float] = None
    last_longitude: Optional[float] = None


class Room(_CamelModel):
    """Who shares a room on the trip (Story S3-6): its hotel's price for a room is split among the people in it.
    Stored on the trip only once an editor arranges them (PUT /trips/{id}/rooms); until then, and for members who
    joined since, app/services/rooms.effective_rooms pairs people up."""

    id: str = Field(min_length=1, max_length=40)
    name: str = Field(default="", max_length=40)
    member_ids: list[str] = Field(default_factory=list, max_length=20)


class RoomsUpdate(_CamelModel):
    rooms: list[Room] = Field(min_length=1, max_length=50)


class LocationUpdate(_CamelModel):
    """A member's current position while they share it with the trip (story 38)."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: Optional[float] = Field(default=None, ge=0, description="Accuracy radius in meters")


class MemberLocation(_CamelModel):
    user_id: str
    username: Optional[str] = None
    latitude: float
    longitude: float
    accuracy: Optional[float] = None
    updated_at: datetime


class SuggestionVoteIn(_CamelModel):
    """A member's vote for one of the trip's suggested activities (Story 41); vote None takes it back. The place's
    name and position are used only if this vote gives it a majority, to add it to the must-visit list."""

    place_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    vote: Optional[Literal["up"]] = None
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


class SuggestionVotesOut(_CamelModel):
    """Every member's vote on the trip's suggestions: {placeId: {uid: "up"}}. Current members only. `picked` maps the
    suggestions a majority voted for to the must-visit place each became (only while it's on the list). After a vote that gave a place its
    majority, `mustVisitAdded` is the must-visit place added, or `mustVisitError` says why it couldn't be; after one
    that took it below a majority, `mustVisitRemoved` names the group pick taken off the list."""

    votes: dict[str, dict[str, Literal["up"]]]
    picked: dict[str, str] = Field(default_factory=dict)
    vetoed: list[str] = Field(default_factory=list)  # suggestions whose must-visit the owner removed (a veto)
    must_visit_added: Optional[MustVisitPlace] = None
    must_visit_error: Optional[str] = None
    must_visit_removed: Optional[str] = None  # the name of a group pick this vote left below a majority


class DayCompletion(_CamelModel):
    """A trip day the travelers finished (POST /trips/{tripId}/travel/days/{day}/finish): when, and by whom."""

    at: datetime
    by: str


TripStatus = Literal["planning", "traveling", "completed"]


class TripOut(_CamelModel):
    id: str
    name: str
    trip_type: TripType
    start_date: date
    end_date: date
    is_round_trip: bool
    round_trip: bool = False
    visibility: Visibility
    is_public: bool = False
    shared_user_ids: list[str] = Field(default_factory=list)
    is_shared_on_homepage: bool = False
    destination_summary: str
    # The owner's words about the trip, shown on its Browse Trips card (PUT /trips/{tripId}/description).
    description: Optional[str] = None
    # A copy made from another trip (POST /trips/{id}/copy): the trip it was copied from.
    copied_from: Optional[str] = None
    # A listed trip whose planning is finished is listed as a separate published copy (services/trip_publishing.py):
    # on the trip, that copy's id; on the copy, the trip it was published from.
    published_as: Optional[str] = None
    published_from: Optional[str] = None

    stops: list[PlaceItem] = Field(default_factory=list)
    primary_destination: Optional[str] = None
    primary_destination_place_id: Optional[str] = None
    additional_stops: list[str] = Field(default_factory=list)
    additional_stop_place_ids: list[str] = Field(default_factory=list)

    starting_city: Optional[str] = None
    starting_city_place_id: Optional[str] = None
    ending_city: Optional[str] = None
    ending_city_place_id: Optional[str] = None
    stops_along_way: list[str] = Field(default_factory=list)
    stops_along_way_place_ids: list[str] = Field(default_factory=list)

    verified_stops: list[PlaceItem] = Field(default_factory=list)

    must_visit: list[MustVisitPlace] = Field(default_factory=list)
    excluded_locations: list[PlaceItem] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    # Things at a fixed time on a trip day (Story 10, app/schemas/pinned_items.py). Never searched for.
    pinned_items: list[PinnedItem] = Field(default_factory=list)

    preferences: TripPreferencesOut
    trip_members: dict[str, TripMember] = Field(default_factory=dict)
    # How its people share rooms, when an editor has arranged them (app/services/rooms.py); None: paired up.
    rooms: Optional[list[Room]] = None
    created_at: datetime
    updated_at: datetime
    # Bumped by every edit to the trip or its plan (repositories/trip_versions.py); edits must send the one they saw.
    version: int = 0
    updated_by: Optional[str] = None
    share_link: Optional[str] = None
    packing_list: list[str] = Field(default_factory=list)
    image_url: Optional[str] = None
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    flight_route: Optional[FlightRouteResponse] = None
    hotel_options: Optional[HotelSearchResponse] = None
    # A road trip's hotels for each place it sleeps (GET /trips/{id}/hotels/stays), saved with the traveler's picks.
    stay_hotels: list[StayHotels] = Field(default_factory=list)
    # A destination trip's flights to its extra destinations (GET /trips/{id}/flights/side-trips), or why it drives.
    side_trip_flights: Optional[SideTripFlights] = None
    # The styles the trip's plan shows (recommendation_system/trip_styles.py), for Browse Trips when it was made
    # without choosing any. Worked out whenever its plan is generated or edited; None on a trip whose plan hasn't
    # been since this was added (a legacy trip: filled in when its plan is next read, or by
    # scripts/backfill_trip_styles.py). [] when the plan is too small to say.
    derived_styles: Optional[list[str]] = None
    # What its plan spends a day on the ground for one traveler (visits, meals, getting around; not getting there or
    # lodging), from recommendation_system.budget.daily_cost_usd. None until a plan with costs is made or read.
    daily_cost_usd: Optional[float] = None
    # What the trip comes to per traveler, flights and their share of a room included (estimated when not priced),
    # from recommendation_system.budget.total_cost_usd: what trips are matched by. None until a plan with costs is
    # made. Kept current when a flight, hotel or the rooms change (app/services/trip_costs.refresh_cost_usd).
    cost_usd: Optional[float] = None
    # The stops' points in driving order, for Browse Trips' map preview (app/services/trip_preview.py). None on a trip
    # whose plan hasn't been generated or read since this was added (filled in like derived_styles).
    map_points: Optional[list[MapPoint]] = None
    # Travelers' ratings, totalled (app/services/ratings.py): what listings show the average of.
    rating_sum: float = 0.0
    rating_count: int = 0
    # When its planning was finished (PUT /trips/{tripId}/finished): from then on its people see the trip itself
    # and its shared photo album, not the planner. None while it's being planned.
    finished_at: Optional[datetime] = None
    finished_by: Optional[str] = None
    # When the trip was ended for good (POST /trips/{tripId}/end, the owner only, once it's finished): nothing on it
    # can be changed from then on (app/services/trip_ended.py), and it goes on to its review.
    ended_at: Optional[datetime] = None
    ended_by: Optional[str] = None
    # Traveling mode (Sprint 3, Story 5; app/services/travel.py): the day the travelers are on, from 1 (None while
    # it's being planned), and the days they've finished, by day number ("1", "2", ...). Finishing the last day
    # ends the trip.
    current_day: Optional[int] = None
    completed_days: dict[str, DayCompletion] = Field(default_factory=dict)
    # Set only on what a visitor (not a member) is sent: its dates are moved and its hotels and flights are generic
    # (app/services/shared_view.py), so the page shows Day 1, Day 2... and "Hotel" / "Flight".
    details_hidden: bool = False

    @model_validator(mode="before")
    @classmethod
    def _normalize_trip_members(cls, data: Any) -> Any:
        if isinstance(data, dict):
            ex = data.get("excluded_locations") or data.get("excludedLocations")
            ex_st = data.get("excluded_styles") or data.get("excludedStyles")
            prefs = data.get("preferences")
            if isinstance(prefs, dict):
                p_ex = prefs.get("excluded_locations") or prefs.get("excludedLocations")
                if ex and not p_ex:
                    prefs["excludedLocations"] = ex
                elif p_ex and not ex:
                    data["excludedLocations"] = p_ex
                p_ex_st = prefs.get("excluded_styles") or prefs.get("excludedStyles")
                if ex_st and not p_ex_st:
                    prefs["excludedStyles"] = ex_st
                elif p_ex_st and not ex_st:
                    data["excludedStyles"] = p_ex_st
            members = data.get("trip_members") or data.get("tripMembers")
            if isinstance(members, list):
                norm: dict[str, Any] = {}
                for idx, m in enumerate(members):
                    if isinstance(m, dict):
                        uid = m.get("userId") or m.get("user_id") or m.get("uid") or f"member_{idx}"
                        norm[uid] = m
                data["trip_members"] = norm
        return data

    @model_validator(mode="after")
    def _attribute_must_visits(self) -> "TripOut":
        """Fill in what entries stored before Story 13 lack (id, who added them: the owner) and show each adder's
        current username."""
        if not self.must_visit:
            return self
        members = {uid: {"role": m.role, "username": m.username} for uid, m in self.trip_members.items()}
        self.must_visit = [
            m.model_copy(update={
                "id": rules.entry_id(m.model_dump()),
                "added_by": rules.entry_added_by(m.model_dump(), members),
                "added_by_username": rules.entry_username(m.model_dump(), members),
            })
            for m in self.must_visit
        ]
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> TripStatus:
        """Where the trip is: being planned; traveling (started, finishedAt set); or completed (ended)."""
        if self.ended_at is not None:
            return "completed"
        return "traveling" if self.finished_at is not None else "planning"

    @model_validator(mode="after")
    def _day_one_when_started_before_days(self) -> "TripOut":
        """A trip started before traveling mode kept its days (only finishedAt set) is on its first day."""
        if self.finished_at is not None and self.ended_at is None and self.current_day is None:
            self.current_day = 1
        return self

    @model_validator(mode="after")
    def _without_avoided_airlines(self) -> "TripOut":
        """The flights as the traveler sees them: none when they switched flight suggestions off, none on an airline
        they avoid, and whether the chosen one is on an airline they prefer (FlightRouteResponse.for_traveler). Firestore keeps every option found, so un-avoiding an
        airline brings its flights back without a new search."""
        prefs = self.preferences
        if not prefs.suggest_transport:
            # Flights switched off: none shown, those found before included (they stay stored for switching back).
            from app.schemas.flights import FLIGHTS_OFF
            if self.flight_route is not None and not self.flight_route.booked:  # a booked one isn't a suggestion
                self.flight_route = FlightRouteResponse(has_flight=False, fallback_reason=FLIGHTS_OFF)
            if self.side_trip_flights is not None:
                self.side_trip_flights = SideTripFlights()
            return self
        if self.flight_route is not None:
            self.flight_route = self.flight_route.for_traveler(prefs.preferred_airlines, prefs.excluded_airlines)
        if self.side_trip_flights is not None:
            self.side_trip_flights = self.side_trip_flights.for_traveler(
                prefs.preferred_airlines, prefs.excluded_airlines)
        return self


class RoadTripRouteValidationRequest(_CamelModel):
    trip_type: TripType = "road_trip"
    starting_city: Optional[str] = None
    starting_city_place_id: Optional[str] = None
    ending_city: Optional[str] = None
    ending_city_place_id: Optional[str] = None
    stops_along_way: list[str] = Field(default_factory=list)
    stops_along_way_place_ids: list[str] = Field(default_factory=list)
    is_round_trip: bool = False
    stops: list[PlaceItem] = Field(default_factory=list)


class RoadTripRouteValidationResponse(_CamelModel):
    valid: bool = True
    message: Optional[str] = None



class SuggestedPlaceOut(_CamelModel):
    """A city or national park worth adding to the trip as a stop of its own."""
    place_id: str
    name: str
    latitude: float
    longitude: float
    kind: Literal["city", "park"]
    reason: str  # what draws people there, in a few words
    summary: Optional[str] = None
    population: Optional[int] = None
    # Destination trips: km from the main destination. Road trips: km off the road, and how far along the drive.
    distance_km: float
    along_km: Optional[float] = None
    # How it rated in the stored list (places/destination_rules.py): 0-100, and "major", "medium" or "small" (cities
    # by size), "town" (a smaller place known for tourism) or "sight" (a park or famous sight).
    score: Optional[float] = None
    tier: Optional[Literal["major", "medium", "small", "town", "sight"]] = None
    # Its photo, found once and kept with the plan (or that none was: the card shows a map), so opening the list
    # looks nothing up again.
    image_url: Optional[str] = None
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    photo_checked: bool = False


class TripSuggestedPlaces(_CamelModel):
    places: list[SuggestedPlaceOut] = Field(default_factory=list)
    note: Optional[str] = None  # why there are none, when that's not just "none found"


class TripPlacesUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/places: the trip's places besides its main ones, as the trip's form lists them, in
    order, each from the location search. A destination trip's additional destinations, or a road trip's stops along
    the way (between its start and end). The whole list: a place left out is removed, a new one added."""

    places: list[PlaceItem] = Field(default_factory=list, max_length=18)


class AdditionalLocationAdd(_CamelModel):
    """Body of POST /trips/{tripId}/additional-locations: a suggested city or park (GET .../suggested-places)."""
    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class FinishedUpdate(_CamelModel):
    """Body of PUT /trips/{tripId}/finished: planning done (the trip view and its photo album from now on), or
    back to planning."""

    finished: bool


class AlbumLocation(_CamelModel):
    """Where an album photo was taken: one of the trip's places (by its id), or a name the traveler typed; and
    where on the map, when known (from the photo, or the place)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    place_id: Optional[str] = Field(default=None, max_length=300)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)


class AlbumPhotoOut(_CamelModel):
    """A photo in a trip's shared album (GET /trips/{tripId}/album). Its image is GET .../album/{id}/image."""

    id: str
    # Which day of the trip it's from (1 = the first), and when it was taken, when known.
    day: Optional[int] = None
    taken_at: Optional[datetime] = None
    location: Optional[AlbumLocation] = None
    caption: Optional[str] = None
    width: int
    height: int
    uploaded_by: str
    uploaded_by_username: Optional[str] = None
    created_at: datetime


class AlbumOut(_CamelModel):
    photos: list[AlbumPhotoOut]
    # How many more the album can take.
    remaining: int


class JournalEntryIn(_CamelModel):
    """Body of POST /trips/{tripId}/journal: what the traveler wrote, the day it's about, and where (both optional)."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    day: Optional[int] = Field(default=None, ge=1, le=60)
    location: Optional[AlbumLocation] = None
    is_shared: bool = Field(default=True)


class JournalEntryOut(_CamelModel):
    """An entry in a trip's shared journal (GET /trips/{tripId}/journal)."""

    id: str
    text: str
    day: Optional[int] = None
    location: Optional[AlbumLocation] = None
    is_shared: bool = Field(default=True)
    # A member's final entry, written as they wrap the trip up (one each; listed after every day's).
    is_final: bool = False
    created_by: str
    created_by_username: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class FinalJournalEntryIn(_CamelModel):
    """Body of PUT /trips/{tripId}/journal/final: the member's final entry about the trip (1-2,000 characters), shared
    with the group or kept to themselves."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    is_shared: bool = Field(default=True)


class JournalOut(_CamelModel):
    entries: list[JournalEntryOut]


class WrappedSnapshotIn(_CamelModel):
    """What a traveler's Trip Wrapped was made from, as the page had it (app/services/trip_wrapped.py)."""
    snapshot: dict[str, Any]


class WrappedSnapshotOut(_CamelModel):
    """A traveler's kept Trip Wrapped; `snapshot` is null until it has been made."""
    snapshot: Optional[dict[str, Any]] = None
    generated_at: Optional[str] = None
