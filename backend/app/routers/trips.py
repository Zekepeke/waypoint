from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import TYPE_CHECKING, Annotated, Callable, Literal, Optional, TypeVar

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from google.cloud.firestore import Client as FirestoreClient
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.dependencies import (
    get_places_service,
    get_weather_service,
    get_wikipedia_service,
    optional_profile,
    require_expected_version,
    require_profile,
    require_trip_role,
)
from app.errors import ErrorResponse, FlightNotFound, RateLimited, TripNotFound, TripTooShort
from app.firebase import get_db
from app.repositories.trip_versions import mutate_trip
from app.premade import featured as featured_trips
from app.config import Settings, get_settings
from app.rate_limit import (
    limit_booking_links,
    limit_flight_search,
    limit_location_reads,
    limit_location_updates,
    limit_places_optional,
)
from app.schemas.flights import FlightBookingLink, FlightRouteResponse, SideTripFlights
from app.schemas.hotels import HotelSearchResponse, HotelSelectRequest, StayHotels, StayHotelSelect, TripStayHotels
from app.services.hotels import drop_excluded_hotels, search_destination_hotels
from app.services.hotels import stay_search
from app.services.hotels.stay_search import excluded_areas as _excluded_areas
from app.services.hotels.stays import pick_hotel
from app.services.rooms import room_guests
from app.services import trip_costs
from app.schemas.members import InviteCreate, InviteOut, TripMembersOut
from app.schemas.places import TripRouteResult
from app.services.duffel import get_destination_flight_route, get_multi_destination_flight_route
from app.services.flights import booking_links
from app.services.flights.ignav import IgnavClient
from app.schemas.trips import (
    AdditionalLocationAdd,
    TripPlacesUpdate,
    BrowsePageOut,
    CollectionRowOut,
    CollectionsOut,
    FinishedUpdate,
    AlbumOut,
    FinalJournalEntryIn,
    JournalEntryIn,
    JournalEntryOut,
    JournalOut,
    WrappedSnapshotIn,
    WrappedSnapshotOut,
    AlbumPhotoOut,
    BrowseTripOut,
    SuggestedPageOut,
    SuggestedTripOut,
    FeaturedTripOut,
    LocationUpdate,
    MemberLocation,
    NameUpdate,
    RoadTripRouteValidationRequest,
    RoadTripRouteValidationResponse,
    SuggestedPlaceOut,
    SuggestionVoteIn,
    SuggestionVotesOut,
    TripCreate,
    TripOut,
    TripSuggestedPlaces,
    VisibilityUpdate,
    DescriptionUpdate,
    TripCopyOut,
    TripCopyRequest,
    RatingIn,
    RatingOut,
)
from app.schemas.trip_stats import OverallTripStatsOut, TripWrappedBenchmarkOut
from app.schemas.users import UserOut
from app.services import access, members as members_service, trip_stats, trips as trips_service
from app.schemas.workspace import TripPreview, TripWorkspace
from app.services.places import PlacesService
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import service as recommender_service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.storage import repository as recommender_repo
from app.services.trip_ended import refuse_ended_trip_edits

if TYPE_CHECKING:
    from recommendation_system.search import PlacesToAvoid

logger = logging.getLogger(__name__)

# How long GET /trips/{id}/workspace waits for a trip's first hotel options before answering without them.
WORKSPACE_HOTELS_BUDGET_S = 1.0
# Hotel searches the workspace stopped waiting for, kept referenced until they finish and store their options.
_background_hotel_searches: set["asyncio.Future[Optional[HotelSearchResponse]]"] = set()

router = APIRouter(prefix="/trips", tags=["trips"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits


@router.post(
    "",
    response_model=TripOut,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_trip(
    payload: TripCreate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripOut:
    """Create a new trip owned by the authenticated user."""
    return await trips_service.create_trip(db, caller, payload, places_service)


@router.get(
    "",
    response_model=list[TripOut],
    responses={
        401: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_trips(
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> list[TripOut]:
    """List all trips that the caller owns or belongs to."""
    return trips_service.list_user_trips(db, caller)



Seen = TypeVar("Seen", bound=BaseModel)


# Browse Trips' responses, kept by the CDN and browsers for a short while (the same for everyone, so shared): most
# visits are then answered without reaching the backend or Firestore. A minute, then served stale while it's
# refreshed for up to five more, so an owner's change or a new listing shows within about a minute.
BROWSE_CACHE = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
# Responses that depend on who's asking (a signed-in caller's "is this mine"): never kept by a shared cache.
PERSONAL_CACHE = "private, no-store"


def _cache_publicly(response: Response) -> None:
    response.headers["Cache-Control"] = BROWSE_CACHE


def _as_seen_by(caller: UserOut, trip: TripOut, response: Seen) -> Seen:
    """The response as the caller may see it: everything for the trip's members; for anyone else (a public link,
    Browse Trips) the dates moved to Day 1, Day 2... and hotels and flights generic, prices kept."""
    from app.services import shared_view

    return shared_view.for_visitor(response, trip) if shared_view.hides_details(trip, caller) else response


@router.get(
    "/browse",
    response_model=list[BrowseTripOut],
    responses={
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def browse_trips(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 60,
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
) -> list[BrowseTripOut]:
    """Public trips their owners listed in Browse Trips, newest first. Open to everyone, signed in or not; the same
    for everyone, so the CDN keeps it (BROWSE_CACHE)."""
    _cache_publicly(response)
    return trips_service.list_browse_trips(db, limit)


@router.get(
    "/browse/page",
    response_model=BrowsePageOut,
    responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def browse_trips_page(
    response: Response,
    section: Annotated[Literal["curated", "community", "all", "collection"], Query()] = "all",
    q: Annotated[str, Query(max_length=200)] = "",
    region: Annotated[Optional[Literal["north-america", "latin-america", "europe", "asia", "africa-middle-east",
                                       "oceania"]], Query()] = None,
    styles: Annotated[str, Query(max_length=500, description="Comma-separated: any of them")] = "",
    budget: Annotated[Optional[Literal["budget", "moderate", "premium"]], Query(
        description="The trip's whole budget per traveler: under $1,000, $1,000-3,000, $3,000 and up")] = None,
    min_days: Annotated[Optional[int], Query(alias="minDays", ge=1, le=30)] = None,
    max_days: Annotated[Optional[int], Query(alias="maxDays", ge=1, le=30)] = None,
    trip_type: Annotated[Optional[Literal["road_trip", "destination"]], Query(
        alias="tripType", description="Only road trips, or only destination trips")] = None,
    sort: Annotated[Literal["rating_desc", "rating_asc", "price_asc", "price_desc", "length_asc", "length_desc",
                            "newest", "oldest"], Query(description="Highest rated first unless asked")] = "rating_desc",
    cursor: Annotated[Optional[str], Query(max_length=64, description="nextCursor of the page before")] = None,
    limit: Annotated[int, Query(ge=1, le=48)] = 12,
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
) -> BrowsePageOut:
    """Browse Trips a page at a time: the next `limit` listed trips in the section (curated: Waypoint_Originals';
    community: everyone else's) that match the search and filters, in `sort`'s order (highest rated first by
    default). Open to everyone."""
    from app.services import browse

    filters = browse.Filters(q=q, region=region, styles=[s for s in styles.split(",") if s], budget=budget,
                             min_days=min_days, max_days=max_days, trip_type=trip_type)
    # Every order from the shared listing (services/browse.sorted_page: the browse index, read at most every few
    # minutes), never a read of the trips themselves per page.
    page = browse.sorted_page(db, section, filters, sort, cursor, limit)
    _cache_publicly(response)  # the same for everyone who asks for this page
    return BrowsePageOut(items=page.items, next_cursor=page.next_cursor)


@router.get(
    "/browse/collections",
    response_model=CollectionsOut,
    responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def browse_collections(
    response: Response,
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=24, description="Trips per collection")] = 12,
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
) -> CollectionsOut:
    """Browse Trips' Collections tab in one request: each collection's best rated trips (every curated trip, and
    travelers' rated 4.6 or higher: browse.COLLECTION_MIN_RATING) that match the search, the empty ones left out. Open to everyone; from the shared listing, so no reads
    of its own."""
    from app.services import browse

    rows = browse.collections(db, q, limit)
    _cache_publicly(response)
    return CollectionsOut(collections=[CollectionRowOut(id=r.id, items=r.items, more=r.more) for r in rows])


@router.get(
    "/browse/suggested",
    response_model=SuggestedPageOut,
    responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def browse_suggested(
    q: Annotated[str, Query(max_length=200)] = "",
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
) -> SuggestedPageOut:
    """Suggested for You: the caller's stored list of up to 10 listed trips ranked for them (their profile's styles
    and exclusions, and the trips they've planned), rebuilt only when that changes (services/suggestions.py); or a
    few curated trips when there's nothing to go on (`why` says which). Narrowed by the search."""
    from app.services import suggestions

    page = suggestions.suggestions_for(db, caller, q)
    return SuggestedPageOut(
        items=[SuggestedTripOut(trip=t, reason=r) for t, r in page.items], next_offset=page.next_offset, why=page.why)


@router.get(
    "/featured",
    response_model=list[FeaturedTripOut],
    responses={503: {"model": ErrorResponse}},
)
def featured(
    response: Response,
    db: FirestoreClient = Depends(get_db),
) -> list[FeaturedTripOut]:
    """The premade trips on the landing page, each a public trip anyone can open read-only. Open to everyone. Costs
    one Firestore read per process per hour (app/premade/featured.py), and browsers and the CDN may keep it too."""
    response.headers["Cache-Control"] = "public, max-age=300, s-maxage=3600"
    return featured_trips.list_featured(db)


@router.get(
    "/stats/overall",
    response_model=OverallTripStatsOut,
    summary="Get platform-wide trip aggregate statistics for comparisons and benchmarking",
)
def get_overall_trip_stats(
    response: Response,
    db: FirestoreClient = Depends(get_db),
) -> OverallTripStatsOut:
    """Platform-wide aggregate statistics (average trip length, cost distributions, activity counts,
    road trip vs destination percentages, popular destinations and regions). Used for comparisons in Spotify Wrapped."""
    response.headers["Cache-Control"] = "public, max-age=300, s-maxage=900"
    return trip_stats.get_overall_stats(db)


@router.post(
    "/stats/recompute",
    response_model=OverallTripStatsOut,
    summary="Recompute platform-wide trip aggregate statistics from Firestore and persist to analytics/tripStats",
)
def recompute_overall_trip_stats(
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> OverallTripStatsOut:
    """Recomputes aggregate trip statistics across all trips in Firestore and updates analytics/tripStats."""
    return trip_stats.compute_and_save_overall_stats(db)


@router.post(
    "/validate-route",
    response_model=RoadTripRouteValidationResponse,
    responses={
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def validate_road_trip_route(
    payload: RoadTripRouteValidationRequest,
    places_service: PlacesService = Depends(get_places_service),
) -> RoadTripRouteValidationResponse:
    """Validate that a road trip's destinations and stops have a drivable route between them."""
    return await trips_service.validate_road_trip_route(payload, places_service)


@router.get(
    "/route",
    response_model=TripRouteResult,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_route_query(
    trip: TripOut = Depends(require_trip_role("viewer", trip_id_in="query")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id query parameter."""
    return await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)


def _flight_id(f: FlightRouteResult) -> str:
    if f.id:
        return f.id.strip().upper()
    orig = getattr(getattr(f, "origin_airport", None), "iata", "") or ""
    dest = getattr(getattr(f, "destination_airport", None), "iata", "") or ""
    fn = (f.flight_number or "").strip().replace(" ", "").upper()
    if orig and dest and fn:
        return f"{orig}_{dest}_{fn}"
    return fn


@router.get(
    "/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route between departure city and destination using Ignav (Duffel fallback)",
)
async def get_flight_route_preview(
    request: Request,
    origin: Annotated[Optional[str], Query(description="Departure city name")] = None,
    destination: Annotated[Optional[str], Query(description="Destination city name")] = None,
    departure_date: Annotated[Optional[date], Query(description="Departure date (YYYY-MM-DD)")] = None,
    return_date: Annotated[Optional[date], Query(description="Return date (YYYY-MM-DD)")] = None,
    airline: Annotated[Optional[str], Query(description="Preferred airline")] = None,
    preferred_airlines: Annotated[Optional[list[str]], Query(alias="preferredAirlines",
                                                             description="Preferred airlines")] = None,
    excluded_airlines: Annotated[Optional[list[str]], Query(alias="excludedAirlines",
                                                            description="Airlines to avoid")] = None,
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> FlightRouteResponse:
    """Fetch live flight route, options and waypoints for destination trips via 2-tier Ignav/Duffel system.
    Signed-in callers only; a search counts against the same lookup limit as a trip's flight search (429 past it)."""
    preferred = preferred_airlines or ([airline] if airline else [])
    resp = await _flight_route_preview(origin, destination, departure_date, return_date,
                                       preferred[0] if preferred else None,
                                       count_search=lambda: limit_flight_search(request, caller, settings))
    return resp.for_traveler(preferred, excluded_airlines or [])


async def _flight_route_preview(
    origin: Optional[str], destination: Optional[str], departure_date: Optional[date], return_date: Optional[date],
    airline: Optional[str], count_search: Callable[[], object] = lambda: None,
) -> FlightRouteResponse:
    if not origin or not destination:
        return FlightRouteResponse(has_flight=False, fallback_reason="Origin or destination city missing")
    count_search()  # raises RateLimited past the caller's limit: nothing searched

    try:
        flight = await get_destination_flight_route(
            departure_city=origin,
            destination_city=destination,
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=airline,
        )
        if flight:
            opts = getattr(flight, "_available_options", None) or getattr(flight, "options", None) or [flight]
            unique_opts: list[FlightRouteResult] = []
            seen_ids: set[str] = set()
            for o in opts:
                o_id = _flight_id(o)
                if o_id and o_id in seen_ids:
                    continue
                if o_id:
                    seen_ids.add(o_id)
                unique_opts.append(o)
            opts = unique_opts

            raw_suggs = getattr(flight, "_additional_suggestions", None) or getattr(flight, "additional_suggestions", None) or (opts[1:] if len(opts) > 1 else [])
            active_id = _flight_id(flight)
            sugg_seen: set[str] = {active_id} if active_id else set()
            suggs: list[FlightRouteResult] = []
            for s in raw_suggs:
                s_id = _flight_id(s)
                if s_id and s_id in sugg_seen:
                    continue
                if s_id:
                    sugg_seen.add(s_id)
                suggs.append(s)

            return FlightRouteResponse(
                has_flight=True,
                flight=flight,
                options=opts,
                additional_suggestions=suggs,
                provider=flight.provider or "duffel",
                nearby_origin_used=getattr(flight, "_nearby_origin_used", None) or flight.nearby_origin_used,
                nearby_destination_used=getattr(flight, "_nearby_destination_used", None) or flight.nearby_destination_used,
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or unconfigured")
    except Exception as exc:
        logger.warning("Error fetching flight route preview: %r", exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


class FlightSelectRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    option_index: int = Field(default=0, ge=0)


@router.get(
    "/{trip_id}/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route for a saved destination trip",
)
async def get_trip_flight_route(
    request: Request,
    refresh: Annotated[bool, Query(description="Force re-querying flight providers instead of cached trip plan")] = False,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FlightRouteResponse:
    """Fetch live flight route, airport locations and waypoints for a saved destination trip.
    Checks the trip plan first to avoid redundant external API calls unless refresh=true (owners and editors only:
    it spends provider quota and replaces the stored options and the selection). Flights on the trip's avoided
    airlines are left out of the answer (every option found is stored). A search counts against the caller's
    lookup limit (429 past it); serving what's stored doesn't."""
    resp = await _trip_flight_route(refresh, trip, caller, db,
                                    count_search=lambda: limit_flight_search(request, caller, settings))
    return _as_seen_by(caller, trip, resp.for_traveler(trip.preferences.preferred_airlines,
                                                       trip.preferences.excluded_airlines))


async def _trip_flight_route(
    refresh: bool, trip: TripOut, caller: UserOut, db: FirestoreClient,
    count_search: Callable[[], object] = lambda: None,
) -> FlightRouteResponse:
    trip_id = trip.id
    if refresh:
        access.check_trip_role(trip, caller, "editor")
    if isinstance(trip.flight_route, FlightRouteResponse) and trip.flight_route.booked:
        return trip.flight_route  # booked by the traveler: nothing to search for, whatever the settings
    if not trip.preferences.suggest_transport:  # nothing searched, nothing stored shown
        from app.schemas.flights import FLIGHTS_OFF
        return FlightRouteResponse(has_flight=False, fallback_reason=FLIGHTS_OFF)
    try:
        if trip.trip_type != "destination":
            return FlightRouteResponse(has_flight=False, fallback_reason="Trip is not a destination trip")

        # 1. Check if flight options are already saved in the trip plan
        if not refresh:
            if isinstance(trip.flight_route, FlightRouteResponse) and trip.flight_route.has_flight:
                logger.info("Serving stored flight route & options for trip %s from trip plan", trip_id)
                return trip.flight_route
            try:
                doc = db.collection("trips").document(trip_id).get()
                if doc.exists:
                    data = doc.to_dict() or {}
                    stored_flight = data.get("flightRoute")
                    if stored_flight and isinstance(stored_flight, dict) and stored_flight.get("hasFlight"):
                        logger.info("Serving stored flight route & options for trip %s from trip plan", trip_id)
                        return FlightRouteResponse.model_validate(stored_flight)
            except Exception as read_err:
                logger.warning("Failed reading cached flightRoute for trip %s: %r", trip_id, read_err)

        departure = trip.starting_city or getattr(trip.preferences, "starting_city", None)
        destination = trip.primary_destination or trip.ending_city or (trip.stops[0].name if trip.stops else None)
        # A destination trip flies to its main destination and home again as one round trip; its extra destinations
        # are side trips from there (GET /trips/{id}/flights/side-trips), not stops of this flight.
        if trip.trip_type == "destination":
            dest_cities = [destination] if destination else []
        else:
            dest_cities = [s.name for s in trip.stops] if len(trip.stops) > 1 else ([destination] if destination else [])
        if not departure or not dest_cities:
            return FlightRouteResponse(has_flight=False, fallback_reason="Departure or destination city missing")
        airline = getattr(trip.preferences, "preferred_airline", None)
        count_search()  # raises RateLimited past the caller's limit: nothing searched

        if len(dest_cities) > 1:
            flight = await get_multi_destination_flight_route(
                departure_city=departure,
                destination_cities=dest_cities,
                departure_date=trip.start_date,
                return_date=trip.end_date,
                preferred_airline=airline,
            )
        else:
            flight = await get_destination_flight_route(
                departure_city=departure,
                destination_city=dest_cities[0],
                departure_date=trip.start_date,
                return_date=trip.end_date,
                preferred_airline=airline,
            )
        if flight:
            opts = getattr(flight, "_available_options", None) or getattr(flight, "options", None) or [flight]
            unique_opts: list[FlightRouteResult] = []
            seen_ids: set[str] = set()
            for o in opts:
                o_id = _flight_id(o)
                if o_id and o_id in seen_ids:
                    continue
                if o_id:
                    seen_ids.add(o_id)
                unique_opts.append(o)
            opts = unique_opts

            raw_suggs = getattr(flight, "_additional_suggestions", None) or getattr(flight, "additional_suggestions", None) or (opts[1:] if len(opts) > 1 else [])
            active_id = _flight_id(flight)
            sugg_seen: set[str] = {active_id} if active_id else set()
            suggs: list[FlightRouteResult] = []
            for s in raw_suggs:
                s_id = _flight_id(s)
                if s_id and s_id in sugg_seen:
                    continue
                if s_id:
                    sugg_seen.add(s_id)
                suggs.append(s)

            resp = FlightRouteResponse(
                has_flight=True,
                flight=flight,
                options=opts,
                additional_suggestions=suggs,
                provider=flight.provider or "duffel",
                nearby_origin_used=getattr(flight, "_nearby_origin_used", None) or flight.nearby_origin_used,
                nearby_destination_used=getattr(flight, "_nearby_destination_used", None) or flight.nearby_destination_used,
            )
            # Store flight options and additional suggestions into the trip plan. A first fill is a cache of
            # derived data (no version bump, like weather and photos); a refresh replaces what editors saw, so
            # it bumps the version and the caller learns the new one.
            try:
                stored = resp.model_dump(by_alias=True, mode="json", exclude={"trip_version"})
                if refresh:
                    resp.trip_version = await asyncio.to_thread(
                        mutate_trip, db, trip_id, None, caller.uid,
                        lambda transaction, trip_ref, data: {"flightRoute": stored})
                else:
                    db.collection("trips").document(trip_id).set({"flightRoute": stored}, merge=True)
                logger.info("Persisted flight options into trip plan for %s", trip_id)
            except Exception as store_err:
                logger.warning("Could not persist flightRoute into trip plan for %s: %r", trip_id, store_err)

            return resp
        none_found = FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or unconfigured")
        # Kept as the trip's answer when it had no flight before either (its reason brought up to date); a flight it
        # already has isn't replaced by finding none this time.
        stored_route = trip.flight_route if isinstance(trip.flight_route, FlightRouteResponse) else None
        if stored_route is None or not stored_route.has_flight:
            try:
                db.collection("trips").document(trip_id).set(
                    {"flightRoute": none_found.model_dump(by_alias=True, mode="json", exclude={"trip_version"})},
                    merge=True)
            except Exception as store_err:
                logger.warning("Could not persist flightRoute into trip plan for %s: %r", trip_id, store_err)
        return none_found
    except RateLimited:
        raise
    except Exception as exc:
        logger.warning("Error fetching trip flight route for %s: %r", trip_id, exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


@router.put(
    "/{trip_id}/flight-route/select",
    response_model=FlightRouteResponse,
    summary="Select active flight option in trip plan",
)
async def select_trip_flight_option(
    payload: FlightSelectRequest,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> FlightRouteResponse:
    """Update active flight option in the trip plan. Owners and editors only; 409 if the trip changed since
    expectedVersion. The response carries the trip's new version. optionIndex counts the options as the traveler
    sees them: without those on airlines the trip avoids."""
    chosen_resp: dict[str, FlightRouteResponse] = {}
    avoid = trip.preferences.excluded_airlines

    def apply(transaction: object, trip_ref: object, data: dict) -> dict:
        stored_flight = data.get("flightRoute")
        if not stored_flight or not isinstance(stored_flight, dict):
            raise HTTPException(status_code=400, detail="No flight options stored for this trip")
        flight_resp = FlightRouteResponse.model_validate(stored_flight)
        shown = [o for o in flight_resp.options if not o.flies_with(avoid)]
        if payload.option_index >= len(shown):
            raise HTTPException(status_code=400, detail="Option index out of range")
        flight_resp.flight = shown[payload.option_index]
        flight_resp.picked = True  # the traveler's own choice: kept over a preferred airline's
        flight_resp.additional_suggestions = [opt for opt in flight_resp.options if opt is not flight_resp.flight]
        chosen_resp["value"] = flight_resp
        return {"flightRoute": flight_resp.model_dump(by_alias=True, mode="json", exclude={"trip_version"})}

    version = await asyncio.to_thread(mutate_trip, db, trip.id, expected_version, caller.uid, apply)
    trip_costs.cost_changed(db, trip.id)  # the trip's card shows its total with this flight or hotel
    result = chosen_resp["value"].for_traveler(trip.preferences.preferred_airlines, avoid)
    result.trip_version = version
    return result


@router.get(
    "/hotels",
    response_model=HotelSearchResponse,
    summary="Get hotel options via Booking.com API (with OSM benchmark fallback)",
)
async def get_hotels_preview(
    destination: Annotated[str, Query(description="Destination city or region name")],
    check_in_date: Annotated[Optional[str], Query(description="Check-in date (YYYY-MM-DD)")] = None,
    check_out_date: Annotated[Optional[str], Query(description="Check-out date (YYYY-MM-DD)")] = None,
    adults: Annotated[int, Query(ge=1, le=10, description="Number of adult guests")] = 1,
    lat: Annotated[Optional[float], Query(description="Destination latitude")] = None,
    lng: Annotated[Optional[float], Query(description="Destination longitude")] = None,
    accommodations: Annotated[Optional[list[str]], Query(description="Preferred accommodation types")] = None,
    excluded_accommodations: Annotated[Optional[list[str]], Query(description="Excluded accommodation types")] = None,
) -> HotelSearchResponse:
    """Fetch hotel accommodation options using Booking.com API (or OpenStreetMap benchmark fallback)."""
    if not destination or not destination.strip():
        return HotelSearchResponse(has_hotels=False, fallback_reason="Destination missing")
    try:
        return await search_destination_hotels(
            destination=destination.strip(),
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            adults=adults,
            lat=lat,
            lng=lng,
            accommodations=accommodations,
            excluded_accommodations=excluded_accommodations,
        )
    except Exception as exc:
        logger.warning("Error fetching hotel options: %r", exc)
        return HotelSearchResponse(has_hotels=False, fallback_reason=str(exc))


@router.get(
    "/{trip_id}/hotels",
    response_model=HotelSearchResponse,
    summary="Get hotel options for a saved trip",
)
async def get_trip_hotels(
    refresh: Annotated[bool, Query(description="Force re-querying hotel providers")] = False,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
    places_client: PlacesClient = Depends(get_places_client),
) -> HotelSearchResponse:
    """Hotel options for a saved trip, without any in a place the traveler excluded."""
    resp = await _load_trip_hotels(refresh, trip, caller, db)
    return _as_seen_by(caller, trip, drop_excluded_hotels(resp, await _excluded_areas(trip, places_client)))


async def _load_trip_hotels(
    refresh: bool, trip: TripOut, caller: Optional[UserOut], db: FirestoreClient,
) -> HotelSearchResponse:
    """Fetch hotel accommodations for a saved trip from plan cache or live providers. refresh=true is for owners
    and editors only: it spends provider quota and replaces the stored options and the selection."""
    trip_id = trip.id
    if refresh:
        access.check_trip_role(trip, caller, "editor")
    try:

        # 1. Extract preferences from trip and/or user profile
        prefs_acc = trip.preferences.accommodations if trip.preferences else []
        prefs_exc = getattr(trip.preferences, "excluded_accommodations", []) or []
        if not prefs_acc and caller and caller.preferences and caller.preferences.accommodations:
            prefs_acc = caller.preferences.accommodations
        if not prefs_exc and caller and caller.preferences and getattr(caller.preferences, "excluded_accommodations", None):
            prefs_exc = caller.preferences.excluded_accommodations

        # 2. Options already stored on the trip (loaded with it, so no second read). An empty result is stored too,
        # for the same destination and dates, so a trip with no hotels isn't searched again on every visit.
        stored_hotels = trip.hotel_options
        if not refresh and stored_hotels is not None:
            same_trip = (stored_hotels.check_in_date == (trip.start_date.isoformat() if trip.start_date else None)
                         and stored_hotels.check_out_date == (trip.end_date.isoformat() if trip.end_date else None))
            if not stored_hotels.has_hotels and same_trip:
                return stored_hotels
            # If cached options don't violate current excluded accommodations, return cached
            if stored_hotels.has_hotels and (not prefs_exc or not any(
                any(exc.lower() in (opt.property_type or "").lower() for exc in prefs_exc)
                for opt in stored_hotels.options
            )):
                logger.info("Serving stored hotel options for trip %s", trip_id)
                return stored_hotels

        # 3. Extract destination and dates from trip
        # Where the traveler sleeps: a destination trip's destination, a road trip's final stop.
        if trip.trip_type == "road_trip":
            dest = trip.ending_city or (trip.stops[-1].name if trip.stops else "")
        else:
            dest = trip.primary_destination or (trip.stops[0].name if trip.stops else "")
        dest = (dest or trip.destination_summary or "").strip()

        if not dest:
            return HotelSearchResponse(has_hotels=False, fallback_reason="No destination found for this trip")

        check_in = trip.start_date.isoformat() if trip.start_date else None
        check_out = trip.end_date.isoformat() if trip.end_date else None

        resp = await search_destination_hotels(
            destination=dest,
            check_in_date=check_in,
            check_out_date=check_out,
            adults=room_guests(trip),  # prices are for one room, for the people sharing it
            accommodations=prefs_acc,
            excluded_accommodations=prefs_exc,
        )

        resp.check_in_date = resp.check_in_date or check_in  # what an empty result is matched on next time
        resp.check_out_date = resp.check_out_date or check_out
        if resp.has_hotels or not refresh:
            try:
                stored = resp.model_dump(by_alias=True, mode="json", exclude={"trip_version"})
                if refresh:
                    resp.trip_version = await asyncio.to_thread(
                        mutate_trip, db, trip_id, None, caller.uid,
                        lambda transaction, trip_ref, data: {"hotelOptions": stored})
                else:
                    db.collection("trips").document(trip_id).set({"hotelOptions": stored}, merge=True)
                logger.info("Persisted hotel options for trip %s", trip_id)
            except Exception as store_err:
                logger.warning("Could not persist hotelOptions for trip %s: %r", trip_id, store_err)

        return resp
    except Exception as exc:
        logger.warning("Error fetching trip hotels for %s: %r", trip_id, exc)
        return HotelSearchResponse(has_hotels=False, fallback_reason=str(exc))


@router.get(
    "/{trip_id}/suggested-places",
    response_model=TripSuggestedPlaces,
    summary="Cities and national parks worth adding to the trip as stops",
)
async def get_trip_suggested_places(
    trip: TripOut = Depends(require_trip_role("viewer")),
    db: FirestoreClient = Depends(get_db),
    places_client: PlacesClient = Depends(get_places_client),
) -> TripSuggestedPlaces:
    """Places worth a stop of their own (search/suggested_places.py): within reach of the destinations on a
    destination trip; along the road, and the very best around its stops and nights, on a road trip. Found when the
    plan is made and stored with it, so this is a read: places added to the trip or excluded since are left out.
    A plan made before they were stored has them worked out now, from its stops. From the stored list of destinations
    (worldwide), so no place searches are made; where it covers nothing near the trip, none are offered and `note`
    says so."""
    from recommendation_system.domain import LatLng
    from recommendation_system.search import PlacesToAvoid
    from recommendation_system.search.suggested_places import suggest_places
    from scheduling.trip_input_adapter import extract_excluded_places

    latest = await asyncio.to_thread(recommender_repo.load_latest, db, trip.id)
    plan_stops = [s for s in (latest or {}).get("stops", []) if (s.get("location") or {}).get("lat") is not None]
    if not plan_stops:
        return TripSuggestedPlaces(note="Suggestions appear once the trip's plan is made.")
    excluded = extract_excluded_places(trip.model_dump(by_alias=True))
    avoid = PlacesToAvoid.of(excluded, asyncio.ensure_future(_excluded_areas(trip, places_client)))
    no_list = "There's no list of cities and parks to suggest around this trip yet."
    if "suggestedPlaces" in (latest or {}):
        stored = latest.get("suggestedPlaces")
        if stored is None:
            return TripSuggestedPlaces(note=no_list)
        if any(not (s.get("imageUrl") or s.get("photoChecked")) for s in stored):
            # photos found since the plan was saved (by generation running late, or the list as it was opened)
            photos = await asyncio.to_thread(recommender_repo.load_place_photos, db, trip.id)
            stored = recommender_repo.with_photos([dict(s) for s in stored], photos)
        return TripSuggestedPlaces(places=await _still_suggested(
            [SuggestedPlaceOut.model_validate(s) for s in stored], trip, avoid))
    points = [LatLng(float(s["location"]["lat"]), float(s["location"]["lng"])) for s in plan_stops]
    route: Optional[list[LatLng]] = None
    if trip.trip_type == "road_trip":
        order = trips_service.drive_order(latest or {}, len(plan_stops),
                                          trip.round_trip is True or trip.is_round_trip is True)
        points = [points[i] for i in order if i < len(points)]
        saved = await asyncio.to_thread(trips_service._saved_route_or_none, db, trip.id)
        saved_points = ((saved or {}).get("route") or {}).get("points") or []
        if len(saved_points) >= 2:
            route = [LatLng(float(p["lat"]), float(p["lng"])) for p in saved_points]
    found = await suggest_places(trip.trip_type, points, places_client, get_recommender_config(), route=route,
                                 excluded=avoid)
    if found is None:
        return TripSuggestedPlaces(note=no_list)
    return TripSuggestedPlaces(places=await _still_suggested(
        [SuggestedPlaceOut.model_validate(s.to_json()) for s in found], trip, avoid))


async def _still_suggested(places: list[SuggestedPlaceOut], trip: TripOut,
                           avoid: "PlacesToAvoid") -> list[SuggestedPlaceOut]:
    """The suggestions less those the trip has taken on since they were found (by name: an added place gets the
    location search's id, not the list's) and those the traveler has excluded since."""
    from recommendation_system.domain import LatLng, Place

    def plain(name: Optional[str]) -> str:
        return (name or "").split(",")[0].strip().casefold()

    on_trip = {plain(n) for n in [*(s.name for s in trip.stops), *trip.additional_stops, *trip.stops_along_way,
                                  trip.primary_destination, trip.starting_city, trip.ending_city] if n}
    areas = await avoid.resolved_areas()
    return [p for p in places
            if plain(p.name) not in on_trip
            and avoid.allows(Place(id=p.place_id, name=p.name, location=LatLng(p.latitude, p.longitude)), areas)]


@router.post(
    "/{trip_id}/additional-locations",
    response_model=TripOut,
    summary="Add a suggested city or park to the trip as a stop",
)
async def add_trip_additional_location(
    payload: AdditionalLocationAdd,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    places_client: PlacesClient = Depends(get_places_client),
) -> TripOut:
    """Add one of the trip's suggested places (GET /suggested-places): an additional destination on a destination
    trip, a stop along the way (where it adds the least driving) on a road trip. It is found by name with the
    location search, as the trip form would (422 if it can't be), then saved with the form's fields that list it.
    Owners and editors only; 409 if the trip changed since expectedVersion. Generate again afterwards."""
    from recommendation_system.domain import LatLng
    from app.repositories import trips as trips_repo
    from app.services import additional_locations

    at = LatLng(payload.latitude, payload.longitude)
    stop = await additional_locations.find_stop(places_client, payload.name, at)
    if trip.trip_type == "destination":
        fields = additional_locations.destination_fields(trip, stop)
    else:
        latest = await asyncio.to_thread(recommender_repo.load_latest, db, trip.id)
        located = {s["placeId"]: LatLng(float(s["location"]["lat"]), float(s["location"]["lng"]))
                   for s in (latest or {}).get("stops", [])
                   if s.get("placeId") and (s.get("location") or {}).get("lat") is not None}
        fields = additional_locations.road_trip_fields(trip, stop, at, located,
                                                       get_recommender_config().limits.max_stops)
    updated = await asyncio.to_thread(trips_repo.set_fields, db, trip.id, fields, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/places",
    response_model=TripOut,
    summary="Replace the trip's additional destinations or stops along the way",
)
def update_trip_places(
    payload: TripPlacesUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """The trip's places besides its main ones, as the form lists them: a destination trip's additional
    destinations, a road trip's stops along the way (its start and end stay). The whole list, in order: places left
    out are removed and new ones added. 422 for a place listed twice, or one more than a trip can have. Owners and
    editors only; 409 if the trip changed since expectedVersion. Generate again afterwards (the form does)."""
    from app.repositories import trips as trips_repo
    from app.services import additional_locations

    limit = get_recommender_config().limits.max_stops
    fields = (additional_locations.destination_places_fields(trip, payload.places, limit)
              if trip.trip_type == "destination"
              else additional_locations.road_trip_places_fields(trip, payload.places, limit))
    updated = trips_repo.set_fields(db, trip.id, fields, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.get(
    "/{trip_id}/flights/side-trips",
    response_model=SideTripFlights,
    summary="Flights to a destination trip's extra destinations, or why they are driven",
)
async def get_trip_side_trip_flights(
    refresh: Annotated[bool, Query(description="Search the flights again (owners and editors)")] = False,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> SideTripFlights:
    """For a destination trip with more than one destination: the main destination is the hub, and each extra is a
    flight from it (one extra: a round trip; several: one-way hops, the last back to the hub). If any leg has no flight
    the extras are driven instead, `mode` is "road", and `note` says why. Searched once and kept with the trip."""
    if refresh:
        access.check_trip_role(trip, caller, "editor")
    if not trip.preferences.suggest_transport:  # flight suggestions off: none searched or shown
        return SideTripFlights()
    from datetime import timedelta

    from scheduling.trip_input_adapter import extract_stops_from_trip_json

    # The stops as the plan sees them: the main destination, then the extras the trip was saved with.
    names = [s.name for s in extract_stops_from_trip_json(trip.model_dump(by_alias=True))]
    if trip.trip_type != "destination" or len(names) < 2:
        return SideTripFlights()

    from app.services.flights.side_trips import resolve_side_trips

    days = (trip.end_date - trip.start_date).days + 1
    try:
        found = await resolve_side_trips(
            db, trip.id, trip.side_trip_flights, names[0], names[1:],
            [trip.start_date + timedelta(days=i) for i in range(days)],
            getattr(trip.preferences, "preferred_airline", None), refresh=refresh)
    except TripTooShort:
        return SideTripFlights()
    return _as_seen_by(caller, trip, (found or SideTripFlights()).for_traveler(
        trip.preferences.preferred_airlines, trip.preferences.excluded_airlines))


class SideTripFlightSelect(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    leg_index: int = Field(ge=0)
    option_index: int = Field(default=0, ge=0)


@router.put(
    "/{trip_id}/flights/side-trips/select",
    response_model=SideTripFlights,
    summary="Pick the flight for one of a destination trip's side-trip legs",
)
async def select_side_trip_flight(
    payload: SideTripFlightSelect,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> SideTripFlights:
    """Keep a flight picked for a side-trip leg (GET /flights/side-trips) with the trip, as the main flight's pick is:
    the planning page, the calendar's flights and the cost tracker read it from there. optionIndex counts the leg's
    options as the traveler sees them: without those on airlines the trip avoids. Owners and editors only; 409 if the
    trip changed since expectedVersion. The pick stands until the side trips are searched again (other dates or
    places)."""
    avoid = trip.preferences.excluded_airlines
    chosen: dict[str, SideTripFlights] = {}

    def apply(transaction: object, trip_ref: object, data: dict) -> dict:
        stored = data.get("sideTripFlights")
        if not stored or not isinstance(stored, dict):
            raise HTTPException(status_code=400, detail="No side-trip flights stored for this trip")
        flights = SideTripFlights.model_validate(stored)
        leg = next((l for l in flights.legs if l.index == payload.leg_index), None)
        if leg is None:
            raise HTTPException(status_code=400, detail="Leg index out of range")
        shown = [o for o in leg.options if not o.flies_with(avoid)]
        if payload.option_index >= len(shown):
            raise HTTPException(status_code=400, detail="Option index out of range")
        leg.flight = shown[payload.option_index]
        leg.picked = True
        chosen["value"] = flights
        return {"sideTripFlights": flights.model_dump(by_alias=True, mode="json", exclude={"trip_version"})}

    version = await asyncio.to_thread(mutate_trip, db, trip.id, expected_version, caller.uid, apply)
    trip_costs.cost_changed(db, trip.id)  # the trip's card shows its total with this flight or hotel
    result = chosen["value"].for_traveler(trip.preferences.preferred_airlines, avoid)
    result.trip_version = version
    return result


@router.post(
    "/{trip_id}/flights/{flight_id}/booking-link",
    response_model=FlightBookingLink,
    summary="Where to book one of the trip's flights",
)
async def get_flight_booking_link(
    flight_id: Annotated[str, Path(min_length=1, max_length=200)],
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(limit_booking_links),
    ignav: IgnavClient = Depends(booking_links.get_booking_client),
) -> FlightBookingLink:
    """A direct airline (or agency) link for the trip's flight `flight_id` (its main flight, an option found for it,
    or a side trip's), looked up on Ignav when Book is tapped: by the flight's ignav_id, then by its details. When
    neither finds one, a Google Flights search for the route and date, with fallback=true. `partial` means the link
    books only the flight out of a round trip. Anyone who sees the trip's flights (members; others see generic ones,
    so for them no flight is found: 404 FLIGHT_NOT_FOUND). Counts against BOOKING_LINKS_PER_MINUTE (429 past it)."""
    from app.services import shared_view

    if shared_view.hides_details(trip, caller):
        raise FlightNotFound()
    return await booking_links.booking_link(booking_links.find_trip_flight(trip, flight_id), ignav)


@router.get(
    "/{trip_id}/hotels/stays",
    response_model=TripStayHotels,
    summary="Get hotel options for each place a road trip sleeps",
)
async def get_trip_stay_hotels(
    refresh: Annotated[bool, Query(description="Search every stay again (owners and editors; keeps no picks)")] = False,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
    places_client: PlacesClient = Depends(get_places_client),
    places_service: PlacesService = Depends(get_places_service),
) -> TripStayHotels:
    """Hotel options for every place the plan sleeps, with coordinates for the map and the dates each covers. A road
    trip: each stop it spends days or a night at and each night on the road. A destination trip: each destination, the
    main one and every extra (the main one is two stays when a side trip splits its days). Saved on the trip, with the
    traveler's picks: a stay the plan still has (same place and nights) is read back, and only new ones are searched.
    Needs a generated plan; without one there are no stays."""
    if not getattr(trip.preferences, "suggest_hotels", True):
        return TripStayHotels()
    if refresh:
        access.check_trip_role(trip, caller, "editor")
    return _as_seen_by(caller, trip,
                       await stay_search.stay_hotels(db, trip, caller, places_client, places_service, refresh))


@router.put(
    "/{trip_id}/hotels/stays/select",
    response_model=StayHotels,
    summary="Pick the hotel for one place a road trip sleeps",
)
async def select_trip_stay_hotel(
    payload: StayHotelSelect,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> StayHotels:
    """Save the traveler's pick for the stay that starts on checkInDate. Owners and editors only; 409 if the trip
    changed since expectedVersion. The response carries the trip's new version in hotels.tripVersion."""
    chosen: dict[str, StayHotels] = {}

    def apply(transaction: object, trip_ref: object, data: dict) -> dict:
        saved = [StayHotels.model_validate(h) for h in data.get("stayHotels") or []]
        updated = pick_hotel(saved, payload.check_in_date, payload.kind, payload.hotel_id)
        if updated is None:
            raise HTTPException(status_code=400, detail="No such stay or hotel option saved for this trip")
        chosen["value"] = next(h for h in updated if h.check_in_date == payload.check_in_date and h.kind == payload.kind)
        return {"stayHotels": [h.model_dump(by_alias=True, mode="json") for h in updated]}

    version = await asyncio.to_thread(mutate_trip, db, trip.id, expected_version, caller.uid, apply)
    trip_costs.cost_changed(db, trip.id)  # the trip's card shows its total with this flight or hotel
    result = chosen["value"]
    result.hotels.trip_version = version
    return result


@router.put(
    "/{trip_id}/hotels/select",
    response_model=HotelSearchResponse,
    summary="Select active hotel accommodation option in trip plan",
)
async def select_trip_hotel(
    payload: HotelSelectRequest,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> HotelSearchResponse:
    """Update active hotel selection in the trip plan. Owners and editors only; 409 if the trip changed since
    expectedVersion. The response carries the trip's new version."""
    chosen_resp: dict[str, HotelSearchResponse] = {}

    def apply(transaction: object, trip_ref: object, data: dict) -> dict:
        stored_hotels = data.get("hotelOptions")
        if not stored_hotels or not isinstance(stored_hotels, dict):
            raise HTTPException(status_code=400, detail="No hotel options stored for this trip")
        hotel_resp = HotelSearchResponse.model_validate(stored_hotels)
        if not hotel_resp.options:
            raise HTTPException(status_code=400, detail="No hotel options available")

        chosen = None
        if payload.hotel_id:
            chosen = next((opt for opt in hotel_resp.options if opt.id == payload.hotel_id), None)
        elif payload.option_index is not None and 0 <= payload.option_index < len(hotel_resp.options):
            chosen = hotel_resp.options[payload.option_index]
        if not chosen:
            raise HTTPException(status_code=400, detail="Hotel option not found")

        hotel_resp.hotel = chosen
        chosen_resp["value"] = hotel_resp
        return {"hotelOptions": hotel_resp.model_dump(by_alias=True, mode="json", exclude={"trip_version"})}

    version = await asyncio.to_thread(mutate_trip, db, trip.id, expected_version, caller.uid, apply)
    trip_costs.cost_changed(db, trip.id)  # the trip's card shows its total with this flight or hotel
    result = chosen_resp["value"]
    result.trip_version = version
    return result


@router.get(
    "/{trip_id}",
    response_model=TripOut,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_trip(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
) -> TripOut:
    """Fetch details of a specific trip. Members, and anyone at all if the trip is public or link-shared (who see it
    without its dates or real hotels and flights: app/services/shared_view.py)."""
    return _as_seen_by(caller, trip, trip)


@router.get(
    "/{trip_id}/benchmark",
    response_model=TripWrappedBenchmarkOut,
    summary="Benchmark an individual trip against platform averages to produce Spotify Wrapped statistics",
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def get_trip_wrapped_benchmark(
    trip: TripOut = Depends(require_trip_role("viewer")),
    db: FirestoreClient = Depends(get_db),
) -> TripWrappedBenchmarkOut:
    """Benchmark a trip against platform-wide metrics (length, budget, pace, distance, memories) to compute
    percentiles and Wrapped superlatives (e.g., 'Top 5% budget', 'The Grand Expedition', 'Energizer Bunny')."""
    return trip_stats.get_trip_benchmark(db, trip)


@router.put(
    "/{trip_id}/name",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def rename_trip(
    payload: NameUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Rename the trip (1-100 characters). Owners and editors only. 409 trip_conflict if the trip is no longer at
    expectedVersion."""
    recommender_service.wait_for_pending_save_sync(trip.id)  # a generation still saving bumps the version first
    return trips_service.rename_trip(db, caller, trip.id, payload.name, expected_version)


@router.put(
    "/{trip_id}/finished",
    response_model=TripOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}},
)
def set_trip_finished(
    payload: FinishedUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Finish the trip's planning (owners and editors), the same as POST /trips/{tripId}/start: from then on its
    people open the trip itself, day by day, and its shared photo album rather than the planner. Or take it back to
    planning (the owner only), which starts its days over. 409 trip_conflict if the trip
    is no longer at expectedVersion. The others on the trip are told, as for any edit."""
    from datetime import timezone

    from app.errors import OwnerOnly, TripNotFound
    from app.repositories import trip_versions as versions, trips as trips_repo

    from app.services import travel

    if not payload.finished and trip.trip_members[caller.uid].role != "owner":
        raise OwnerOnly("Only the trip's owner can take it back to planning.")
    recommender_service.wait_for_pending_save_sync(trip.id)  # a generation still saving bumps the version first
    def apply(_t, _ref, data):  # type: ignore[no-untyped-def]
        if not payload.finished:
            return {**travel.planning_fields(), "wrappedBenchmark": None}  # its days start over when it's started again
        if data.get("finishedAt"):
            return {}  # already started: its days stay where they are
        return travel.started_fields(caller.uid, datetime.now(timezone.utc))

    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply)
    updated = trips_repo.get_trip(db, trip.id)
    if updated is None:
        raise TripNotFound()
    if payload.finished:
        try:
            trip_stats.compute_and_save_trip_benchmark(db, updated)
        except Exception as exc:
            logger.warning("Could not compute and save initial wrappedBenchmark for finished trip %s: %s", trip.id, exc)
        from app.services import trip_publishing

        trip_publishing.publish_quietly(db, trip.id)  # listed? Browse Trips keeps the plan as planned, apart from it
        updated = trips_repo.get_trip(db, trip.id) or updated
    return updated


@router.post(
    "/{trip_id}/end",
    response_model=TripOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}},
)
def end_trip(
    trip: TripOut = Depends(require_trip_role("member")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """End the trip for good, for everyone on it (any member, once its planning is finished): from then on nothing on
    it can be changed, its plan, album, journal, ratings and reviews (app/services/trip_ended.py), and it goes on to
    its review. It can't be undone. Whoever ends it rates it first (PUT .../trip-review; 409 TRIP_REVIEW_NEEDED until
    they have). 409
    TRIP_NOT_FINISHED while it's still being planned, TRIP_ENDED if it already has been, trip_conflict
    if it's no longer at expectedVersion."""
    from datetime import timezone

    from app.errors import TripEnded, TripNotFinished, TripNotFound
    from app.repositories import trip_versions as versions, trips as trips_repo
    from app.services import travel

    if trip.ended_at is not None:
        raise TripEnded()
    if trip.finished_at is None:
        raise TripNotFinished("Finish the trip's planning before ending it.")
    travel.require_trip_review(db, trip, caller)  # 409 TRIP_REVIEW_NEEDED: the owner rates the trip first

    def apply(_t, _ref, data):  # type: ignore[no-untyped-def]
        if data.get("endedAt"):
            raise TripEnded()  # ended meanwhile, by another tab
        return {"endedAt": datetime.now(timezone.utc), "endedBy": caller.uid}

    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply)
    updated = trips_repo.get_trip(db, trip.id)
    if updated is None:
        raise TripNotFound()
    try:
        trip_stats.compute_and_save_trip_benchmark(db, updated)
    except Exception as exc:
        logger.warning("Could not compute and save wrappedBenchmark for ended trip %s: %s", trip.id, exc)
    return updated


@router.put(
    "/{trip_id}/visibility",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def set_trip_visibility(
    trip_id: Annotated[str, Path()],
    payload: VisibilityUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Let anyone with the trip's link view it (read-only), or make it private again; optionally list it in
    Browse Trips. Owners only."""
    return trips_service.set_trip_public(db, caller, trip_id, payload.is_public, payload.is_listed)


@router.put(
    "/{trip_id}/description",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def set_trip_description(
    trip_id: Annotated[str, Path()],
    payload: DescriptionUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """What the trip is about, shown on its Browse Trips card (at most 500 characters; blank clears it). Owners
    only, like listing the trip."""
    return trips_service.set_trip_description(db, caller, trip_id, payload.description)


@router.post(
    "/{trip_id}/copy",
    response_model=TripCopyOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def copy_trip(
    payload: TripCopyRequest,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    places_client: PlacesClient = Depends(get_places_client),
) -> TripCopyOut:
    """Copy a trip the caller can see (a premade or community trip, or their own) into a new private trip they own,
    on their dates (at least as many days as the original: 422 TRIP_TOO_SHORT otherwise), with flight and hotel
    suggestions on or off. Signed-in users only. See app/services/trip_copies.py for what comes along."""
    from starlette.concurrency import run_in_threadpool

    from app.services import trip_copies

    await recommender_service.wait_for_pending_save(trip.id)  # copy a plan that's finished saving
    # A new departure city keeps the plan; only getting there is priced again, from where the city is (one cached
    # lookup). Not found: the copy is made all the same, without that cost.
    departure = None
    if (trip.trip_type == "destination" and payload.starting_city_place_id
            and payload.starting_city_place_id != trip.starting_city_place_id):
        try:
            departure = await places_client.place_area(payload.starting_city_place_id, -1, payload.starting_city or "")
        except Exception as exc:
            logger.warning("Couldn't load the copy's departure city %s: %r", payload.starting_city_place_id, exc)
    created, plan_copied = await run_in_threadpool(
        trip_copies.copy_trip, db, caller, trip, start_date=payload.start_date, end_date=payload.end_date,
        suggest_hotels=payload.suggest_hotels, suggest_transport=payload.suggest_transport,
        starting_city=payload.starting_city, starting_city_place_id=payload.starting_city_place_id,
        departure=departure)
    from app.services import suggestions

    suggestions.mark_stale(db, [caller.uid])  # the copy is their trip now: it counts toward their suggestions
    return TripCopyOut(trip=created, plan_copied=plan_copied)


@router.get(
    "/{trip_id}/rating",
    response_model=RatingOut,
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_trip_rating(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> RatingOut:
    """The trip's ratings (average and count), and the caller's own rating of it if they've rated it."""
    from app.services import ratings

    mine = ratings.my_rating(db, trip.id, caller.uid) if caller.uid and caller.uid != "guest" else None
    totals = ratings.Totals(trip.rating_sum, trip.rating_count)
    return RatingOut(my_rating=mine, average=totals.average, count=totals.count)


@router.put(
    "/{trip_id}/rating",
    response_model=RatingOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)
def rate_trip(
    payload: RatingIn,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> RatingOut:
    """Rate a shared trip from 1 to 5 stars, in half stars (rating again replaces it). Signed in, and not on the
    trip. Returns the trip's ratings now."""
    from app.errors import RatingInvalid
    from app.services import ratings

    if not ratings.valid_stars(payload.stars):
        raise RatingInvalid()
    totals = ratings.rate(db, trip, caller, payload.stars)
    return RatingOut(my_rating=payload.stars, average=totals.average, count=totals.count)


@router.put(
    "/{trip_id}/photo",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_trip_photo(
    request: Request,
    photo: UploadFile = File(...),
    trip: TripOut = Depends(require_trip_role("editor")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Give the trip a photo of its own: a JPEG, PNG or WebP of at most 400 KB and 2400 px on its longest side
    (the page compresses it first). Checked from its bytes; anything else is refused and nothing changes. Owners and
    editors only."""
    from starlette.concurrency import run_in_threadpool

    from app.errors import TripNotFound, TripPhotoTooLarge
    from app.repositories import trips as trips_repo
    from app.services import trip_photos

    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > trip_photos.MAX_BYTES + 16 * 1024:
        raise TripPhotoTooLarge()
    data = await photo.read(trip_photos.MAX_BYTES + 1)  # one byte past the cap is enough to know it's over
    content_type, width, height = trip_photos.check_photo(data)
    saved_at = await run_in_threadpool(
        trip_photos.save_photo, db, trip.id, data, content_type, width, height, caller.uid)
    # The version in the address makes each new photo a new URL, so browsers and CDNs can keep one for good.
    url = f"{str(request.base_url).rstrip('/')}/trips/{trip.id}/photo?v={int(saved_at.timestamp() * 1000)}"
    updated = await run_in_threadpool(trips_repo.set_image, db, trip.id, url)
    if updated is None:
        raise TripNotFound()
    return updated


@router.get("/{trip_id}/photo", responses={404: {"model": ErrorResponse}})
def get_trip_photo(trip_id: Annotated[str, Path()], db: FirestoreClient = Depends(get_db)) -> Response:
    """The photo the trip's owner or an editor chose. Open to anyone with the trip's id (an <img> sends no token),
    like the rest of a trip's pictures; each new photo has a new address, so it's cached for good."""
    from app.errors import TripPhotoNotFound
    from app.services import trip_photos

    found = trip_photos.load_photo(db, trip_id)
    if found is None:
        raise TripPhotoNotFound()
    data, content_type = found
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# --- The trip's shared photo album (services/trip_album.py): its members only ---

@router.get(
    "/{trip_id}/album",
    response_model=AlbumOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_trip_album(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> AlbumOut:
    """The album's photos (their details; each image is .../album/{photoId}/image), by day. The trip's members only."""
    from app.services import trip_album

    trip_album.check_member(trip, caller)
    photos = trip_album.list_photos(db, trip.id)
    return AlbumOut(photos=photos, remaining=max(0, trip_album.MAX_PHOTOS - len(photos)))


@router.post(
    "/{trip_id}/album",
    response_model=AlbumPhotoOut,
    status_code=status.HTTP_201_CREATED,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}, 413: {"model": ErrorResponse}, 415: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)
async def add_trip_album_photo(
    request: Request,
    photo: UploadFile = File(...),
    day: Optional[int] = Form(default=None, ge=1, le=60),
    taken_at: Optional[datetime] = Form(default=None, alias="takenAt"),
    location: Optional[str] = Form(default=None, max_length=1000, description="JSON: {name, placeId?, lat?, lng?}"),
    caption: Optional[str] = Form(default=None, max_length=300),
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> AlbumPhotoOut:
    """Add a photo to the album: a JPEG, PNG or WebP of at most 900 KB and 2400 px on its longest side (the page
    compresses it first), with the day it's from, when it was taken, where, and a caption, any of them optional.
    Checked from its bytes; anything else is refused and nothing is saved. The trip's members only."""
    from starlette.concurrency import run_in_threadpool

    from app.errors import AlbumLocationInvalid, TripPhotoTooLarge
    from app.schemas.trips import AlbumLocation
    from app.services import trip_album

    trip_album.check_member(trip, caller)
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > trip_album.MAX_BYTES + 32 * 1024:
        raise TripPhotoTooLarge("That photo is too large, even compressed. Choose a smaller one.")
    data = await photo.read(trip_album.MAX_BYTES + 1)
    where: Optional[AlbumLocation] = None
    if location:
        try:
            where = AlbumLocation.model_validate_json(location)
        except ValueError as exc:
            raise AlbumLocationInvalid() from exc
    if taken_at is not None and taken_at.tzinfo is None:  # a camera's clock has no zone: kept as it reads
        from datetime import timezone

        taken_at = taken_at.replace(tzinfo=timezone.utc)
    return await run_in_threadpool(trip_album.add_photo, db, trip, caller, data, day=day, taken_at=taken_at,
                                   location=where, caption=caption)


@router.get(
    "/{trip_id}/album/{photo_id}/image",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_trip_album_image(
    photo_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")],
    size: Annotated[Literal["thumb", "full"], Query()] = "full",
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """A photo from the album (or its thumbnail), for a signed-in member only. A photo never changes once added, so
    the member's browser keeps it."""
    from app.services import trip_album

    trip_album.check_member(trip, caller)
    data, content_type = trip_album.load_image(db, trip.id, photo_id, size)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get(
    "/{trip_id}/album/download",
    responses={200: {"content": {"application/zip": {}}}, 401: {"model": ErrorResponse},
               403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def download_trip_album(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> StreamingResponse:
    """Every photo in the album at full size, as a zip (streamed), named by day and place, with their captions in
    captions.txt. The trip's members only; still works once the trip has ended."""
    from app.services import trip_album, trip_export

    trip_album.check_member(trip, caller)
    name = f"{trip_export.safe_name(trip.name or 'Trip')} - Photos.zip"
    return StreamingResponse(trip_export.album_zip(db, trip), media_type="application/zip",
                             headers=trip_export.attachment(name))


@router.delete(
    "/{trip_id}/album/{photo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def delete_trip_album_photo(
    photo_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")],
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Take a photo out of the album: whoever added it, or the trip's owner."""
    from app.services import trip_album

    trip_album.remove_photo(db, trip, caller, photo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{trip_id}/memories/download",
    responses={200: {"content": {"application/zip": {}}}, 401: {"model": ErrorResponse},
               403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def download_trip_memories(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> StreamingResponse:
    """The trip's photos and journal in one zip (streamed), in a folder named after the trip: <Trip>/Photos, every
    photo in the album with captions.txt, and <Trip>/Journal, a .docx for each entry the caller can see (the shared
    ones and their own personal ones). The trip's members only; still works once the trip has ended."""
    from app.services import trip_album, trip_export

    trip_album.check_member(trip, caller)
    return StreamingResponse(trip_export.memories_zip(db, trip, caller.uid), media_type="application/zip",
                             headers=trip_export.attachment(f"{trip_export.trip_folder(trip)}.zip"))


# --- The trip's shared journal (services/trip_journal.py): its members only, beside the photo album ---

@router.get(
    "/{trip_id}/journal",
    response_model=JournalOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_trip_journal(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> JournalOut:
    """The journal's entries, by day. The trip's members only."""
    from app.services import trip_album, trip_journal

    trip_album.check_member(trip, caller)
    return JournalOut(entries=trip_journal.list_entries(db, trip.id, caller_uid=caller.uid))


@router.post(
    "/{trip_id}/journal",
    response_model=JournalEntryOut,
    status_code=status.HTTP_201_CREATED,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def add_trip_journal_entry(
    payload: JournalEntryIn,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> JournalEntryOut:
    """Write a journal entry (1-2,000 characters), with the day it's about and the place, both optional. The trip's
    members only, once its planning is finished."""
    from app.services import trip_journal

    return trip_journal.add_entry(db, trip, caller, payload.text, payload.day, payload.location, is_shared=payload.is_shared)


@router.get(
    "/{trip_id}/journal/download",
    responses={200: {"content": {"application/zip": {}}}, 401: {"model": ErrorResponse},
               403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def download_trip_journal(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """The journal as a zip with one Word document (.docx) per entry: the shared entries and the caller's own
    personal ones. The trip's members only; still works once the trip has ended."""
    from app.services import trip_album, trip_export

    trip_album.check_member(trip, caller)
    name = f"{trip_export.safe_name(trip.name or 'Trip')} - Journal.zip"
    return Response(content=trip_export.journal_zip(db, trip, caller.uid), media_type="application/zip",
                    headers=trip_export.attachment(name))


@router.put(
    "/{trip_id}/journal/final",
    response_model=JournalEntryOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def save_final_journal_entry(
    payload: FinalJournalEntryIn,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> JournalEntryOut:
    """Write or rewrite the caller's final entry about the trip (one each, about the whole trip; written as they wrap
    it up). Removed like any entry (DELETE .../journal/{id}). The trip's members only, while it's on: 409 TRIP_ENDED
    once it has ended."""
    from app.services import trip_journal

    return trip_journal.save_final_entry(db, trip, caller, payload.text, is_shared=payload.is_shared)


@router.delete(
    "/{trip_id}/journal/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def delete_trip_journal_entry(
    entry_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")],
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Take a journal entry out: whoever wrote it, or the trip's owner."""
    from app.services import trip_journal

    trip_journal.remove_entry(db, trip, caller, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- A traveler's Trip Wrapped (services/trip_wrapped.py): made once, after the trip, and kept ---

@router.get(
    "/{trip_id}/wrapped",
    response_model=WrappedSnapshotOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_trip_wrapped(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> WrappedSnapshotOut:
    """The caller's kept Trip Wrapped for this trip, or an empty one (snapshot null) if it hasn't been made yet."""
    from app.services import trip_wrapped

    kept = trip_wrapped.get_wrapped(db, trip, caller)
    return WrappedSnapshotOut.model_validate(kept) if kept else WrappedSnapshotOut()


@router.put(
    "/{trip_id}/wrapped",
    response_model=WrappedSnapshotOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               409: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)
def save_trip_wrapped(
    payload: WrappedSnapshotIn,
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> WrappedSnapshotOut:
    """Keep the caller's Trip Wrapped the first time it's made (the trip must have ended). If one is already kept,
    it stays, and is what's returned: a Wrapped is made once."""
    from app.services import trip_wrapped

    return WrappedSnapshotOut.model_validate(trip_wrapped.save_wrapped(db, trip, caller, payload.snapshot))


@router.get(
    "/{trip_id}/preview",
    response_model=TripPreview,
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def get_trip_preview(
    response: Response,
    trip_id: str,
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripPreview:
    """A trip as Browse Trips and the homepage show it: the trip and its plan as a visitor sees them, its route and
    ratings, and whether the caller is on it. One read: its stored preview (services/browse_index.py), kept up to
    date in the background as the trip changes. A trip with none yet (or a private one, for its members) has it
    worked out now, and a public one's is kept for next time. 404/403 as GET /trips/{id}."""
    from app.services import browse_index

    stored = await asyncio.to_thread(browse_index.read_preview, db, trip_id)
    if stored is None:
        trip = await asyncio.to_thread(access.load_trip_for_role, db, caller, trip_id, "viewer")
        stored = await asyncio.to_thread(
            browse_index.store_preview if trip.is_public else browse_index.build_preview, db, trip)
    seen = stored["workspace"]
    signed_out = caller.uid == "guest"
    # Signed out it's the same for everyone (a public trip as a visitor sees it): the CDN keeps it. Signed in it says
    # whether the trip is the caller's, so no shared cache may keep it.
    response.headers["Cache-Control"] = BROWSE_CACHE if signed_out and stored.get("format") else PERSONAL_CACHE
    if signed_out:
        response.headers["Vary"] = "Authorization"
    return TripPreview(trip=seen["trip"], plan=seen["plan"], route=seen.get("route"), rating=stored.get("rating") or {},
                       mine=not signed_out and caller.uid in (stored.get("memberIds") or []))


@router.get(
    "/{trip_id}/workspace",
    response_model=TripWorkspace,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_workspace(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
    places_client: PlacesClient = Depends(get_places_client),
) -> TripWorkspace:
    """The trip, its plan (as GET /trips/{id}/plan) and, for road trips, its route (as GET /trips/{id}/route) in one
    round trip: what the planning page needs to show a trip. The trip and plan are read side by side."""
    # require_trip_role has already failed the request with a 404/403, so no plan data goes to someone who can't
    # see it.
    trip_id = trip.id
    if await recommender_service.wait_for_pending_save(trip_id):  # a generation just saved: the version moved with it
        trip = await asyncio.to_thread(trips_service.get_trip, db, caller, trip_id)

    # A trip with hotels on but none picked yet gets its first options, looked for alongside reading the plan (not
    # after it). Only for its members: a visitor's look never searches, or writes to someone else's trip.
    from app.services import shared_view

    async def first_hotels() -> Optional[HotelSearchResponse]:
        dest = (
            trip.primary_destination
            or (trip.additional_stops[0] if trip.additional_stops else None)
            or (trip.stops[0].name if trip.stops else None)
            or ""
        )
        if not dest:
            return None
        try:
            found = await search_destination_hotels(
                destination=dest,
                check_in_date=trip.start_date.isoformat() if trip.start_date else None,
                check_out_date=trip.end_date.isoformat() if trip.end_date else None,
                adults=room_guests(trip),  # prices are for one room, for the people sharing it
                accommodations=trip.preferences.accommodations,
                excluded_accommodations=getattr(trip.preferences, "excluded_accommodations", None),
            )
        except Exception as h_err:
            logger.warning("Could not pre-fetch hotel options for workspace %s: %r", trip_id, h_err)
            return None
        return found if found.has_hotels else None

    wants_hotels = (getattr(trip.preferences, "suggest_hotels", True)
                    and (not trip.hotel_options or not trip.hotel_options.has_hotels)
                    and not shared_view.hides_details(trip, caller))
    hotels_task = asyncio.ensure_future(first_hotels()) if wants_hotels else None

    async def road_route() -> Optional[TripRouteResult]:
        try:
            return await trips_service.get_trip_route(db, caller, trip_id, places_service, trip=trip)
        except Exception as exc:  # the page draws the plan without the route line, as when GET /route fails
            logger.warning("No route for trip %s's workspace: %r", trip_id, exc)
            return None

    # A road trip's route reads only the trip and what's stored with it (usually the saved route itself), not the
    # plan read below, so it's looked up alongside the plan instead of after it.
    route_task = asyncio.ensure_future(road_route()) if trip.trip_type != "destination" else None
    try:
        plan = await recommender_service.get_plan_for_trip(
            db, trip_id, weather_service=weather_service, wikipedia_service=wikipedia_service)
    except BaseException:
        if route_task is not None:
            route_task.cancel()
        raise
    plan = plan.model_copy(update={
        "version": trip.version,
        # activities taken out since the plan was made aren't suggested again
        "suggestions": recommender_service.without_left_out(plan.suggestions, trip.preferences.excluded_activities)})
    route: Optional[TripRouteResult] = None
    if route_task is not None:
        if len(plan.stops or trip.stops) >= 2:
            route = await route_task
        else:  # fewer than two stops: nothing to draw, as before
            route_task.cancel()

    if hotels_task is not None:
        def keep_hotels(hotel_resp: HotelSearchResponse) -> None:
            asyncio.create_task(
                asyncio.to_thread(
                    lambda: db.collection("trips").document(trip_id).set(
                        {"hotelOptions": hotel_resp.model_dump(by_alias=True, mode="json")},
                        merge=True,
                    )
                )
            )

        # The trip and its plan don't wait on a slow hotel search (providers can take several seconds): past the
        # budget the page gets them without hotels, and asks GET /trips/{id}/hotels itself, which joins this search
        # (HotelService shares one running). The search goes on and its options are stored with the trip.
        await asyncio.wait({hotels_task}, timeout=WORKSPACE_HOTELS_BUDGET_S)
        if hotels_task.done():
            hotel_resp = hotels_task.result()
            if hotel_resp is not None:
                trip.hotel_options = hotel_resp
                keep_hotels(hotel_resp)
        else:
            _background_hotel_searches.add(hotels_task)

            def keep_unless_stored(found: HotelSearchResponse) -> None:
                # The page's own lookup (GET /trips/{id}/hotels) may have stored its options meanwhile: those stay.
                # A trip deleted meanwhile isn't written back into being.
                ref = db.collection("trips").document(trip_id)
                snap = ref.get(["hotelOptions"])
                if snap.exists and not (snap.to_dict() or {}).get("hotelOptions"):
                    ref.set({"hotelOptions": found.model_dump(by_alias=True, mode="json")}, merge=True)

            def finished(task: "asyncio.Future[Optional[HotelSearchResponse]]") -> None:
                _background_hotel_searches.discard(task)
                if not task.cancelled() and task.exception() is None and (found := task.result()) is not None:
                    stored = asyncio.ensure_future(asyncio.to_thread(keep_unless_stored, found))
                    _background_hotel_searches.add(stored)
                    stored.add_done_callback(_background_hotel_searches.discard)

            hotels_task.add_done_callback(finished)

    if trip.hotel_options is not None and trip.excluded_locations:  # only the response drops them; the stored ones stay
        trip = trip.model_copy(update={"hotel_options": drop_excluded_hotels(
            trip.hotel_options, await _excluded_areas(trip, places_client))})
    recommender_service.convert_legacy_styles(db, trip, plan.days)  # a trip from before derivedStyles gets them now
    return _as_seen_by(caller, trip, TripWorkspace(trip=trip, plan=plan, route=route))


@router.get(
    "/{trip_id}/route",
    response_model=TripRouteResult,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_route_path(
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id path parameter."""
    return await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)



@router.delete(
    "/{trip_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def delete_trip(
    trip: TripOut = Depends(require_trip_role("owner")),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Delete a trip by ID. Owners only."""
    trips_service.delete_trip(db, trip.id, members=list(trip.trip_members), trip=trip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_MEMBER_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member, or owner_only on owner-only routes."},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


@router.get("/{trip_id}/members", response_model=TripMembersOut, responses=_MEMBER_ERRORS)
def list_trip_members(
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> TripMembersOut:
    """The trip's members (owner first) and its pending invites. Members only."""
    return members_service.list_members(db, trip)


@router.delete("/{trip_id}/members/{user_id}", response_model=TripOut, responses=_MEMBER_ERRORS)
def remove_trip_member(
    user_id: Annotated[str, Path()],
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Remove a collaborator, or leave the trip yourself. Owners can remove anyone but an owner, while the trip is
    being planned or is on; once it has ended its people are final (409 TRIP_ENDED), though anyone can still leave.
    Removing someone who isn't a member is not an error: it just cancels their pending invite."""
    if trip.ended_at is not None and user_id != caller.uid:
        from app.errors import TripEnded

        raise TripEnded("This trip has ended, so its members can't be changed. You can still leave it.")
    return trips_service.remove_trip_member(db, caller, trip, user_id)


@router.post(
    "/{trip_id}/invites",
    response_model=InviteOut,
    status_code=201,
    responses={**_MEMBER_ERRORS, 400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def invite_to_trip(
    payload: InviteCreate,
    trip: TripOut = Depends(require_trip_role("owner")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> InviteOut:
    """Invite a user to join the trip as an editor. Owners only. Inviting again replaces the earlier invite."""
    return members_service.invite_user(db, caller, trip, payload.uid)


@router.put(
    "/{trip_id}/location",
    response_model=MemberLocation,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def share_location(
    trip_id: Annotated[str, Path()],
    payload: LocationUpdate,
    caller: UserOut = Depends(limit_location_updates),
    db: FirestoreClient = Depends(get_db),
) -> MemberLocation:
    """Share the caller's current position with the trip's members (turns sharing on). Members only."""
    return trips_service.share_location(db, caller, trip_id, payload)


@router.delete(
    "/{trip_id}/location",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def stop_sharing_location(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Stop sharing the caller's location with this trip and delete their last position. Members only."""
    trips_service.stop_sharing_location(db, caller, trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{trip_id}/locations",
    response_model=list[MemberLocation],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_shared_locations(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(limit_location_reads),
    db: FirestoreClient = Depends(get_db),
) -> list[MemberLocation]:
    """Last shared position of every member sharing their location, with when it was sent. Members only."""
    return trips_service.list_shared_locations(db, caller, trip_id)


@router.get(
    "/{trip_id}/suggestion-votes",
    response_model=SuggestionVotesOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_suggestion_votes(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> SuggestionVotesOut:
    """Every member's vote on the trip's suggested activities. Members only. The planner listens to
    trips/{id}/live/votes instead; this is the same data through the API."""
    return trips_service.list_suggestion_votes(db, caller, trip_id)


@router.put(
    "/{trip_id}/suggestion-votes",
    response_model=SuggestionVotesOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def vote_on_suggestion(
    trip_id: Annotated[str, Path()],
    payload: SuggestionVoteIn,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> SuggestionVotesOut:
    """Vote for a suggested activity (vote null takes the vote back), and get every vote back. Members only; a vote
    doesn't change the trip's version. A vote that gives the place a majority of the trip's members (more than half)
    adds it to the must-visit list, which does: see mustVisitAdded / mustVisitError in the response."""
    return await trips_service.vote_on_suggestion(db, caller, trip_id, payload, client, config)


