"""Location pickers: the only way a stop gets into a trip is by picking one of /autocomplete's options,
and the only way a must-visit does is by picking one of /must-visit/search's."""

from __future__ import annotations

import asyncio
import logging
import time
from itertools import zip_longest
from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.dependencies import get_wikipedia_service
from app.firebase import get_db
from app.repositories import trips as trips_repo
from app.errors import DomainError, ErrorResponse, LocationNotFound, PlacesUnavailable
from app.rate_limit import limit_photos_optional, limit_places
from app.schemas.users import UserOut
from app.services import access
from app.services.wikipedia import WikipediaService
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_photo_finder, get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.domain import LatLng, Place
from recommendation_system.domain.trip import LocationOption
from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.schemas import LatLngOut, LocationOptionOut, LocationOptions
from recommendation_system.schemas.must_visit import (
    PhotoPlace,
    PlacePhotosRequest,
    PlacePhotosResponse,
    MustVisitCheck,
    MustVisitOption,
    MustVisitOutside,
    MustVisitSearchRequest,
    MustVisitSearchResponse,
    MustVisitTripContext,
    MustVisitValidateRequest,
    MustVisitValidateResponse,
    PlacePhotoOut,
)
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.storage import repository as repo
from recommendation_system.search.must_visit import Placement, TripArea, build_trip_area, classify

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/locations", tags=["recommendations"])

# Who was found allowed to store photos on which trip, and until when: a plan scrolled through sends dozens of photo
# batches, and checking each against the trip doc was a read apiece. Someone taken off the trip can store photos
# (only ones the backend found) for at most this long after.
_PHOTO_ACCESS_S = 300.0
_photo_access: dict[tuple[str, str], float] = {}

# Offered when autocomplete is unavailable or finds nothing. OpenStreetMap relation ids, as the frontend's
# popular destinations and Photon autocomplete use.
FALLBACK_VERIFIED_PLACES: list[LocationOption] = [
    LocationOption(place_id="osm_R71525", name="Paris", description="Paris, France", types=["city", "area"]),
    LocationOption(place_id="osm_R347950", name="Barcelona", description="Barcelona, Spain", types=["city", "area"]),
    LocationOption(place_id="osm_R5750005", name="Sydney", description="Sydney NSW, Australia", types=["city", "area"]),
    LocationOption(place_id="osm_R1543125", name="Tokyo", description="Tokyo, Japan", types=["city", "area"]),
    LocationOption(place_id="osm_R175905", name="New York", description="New York, NY, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R122604", name="Chicago", description="Chicago, IL, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R197472", name="Nashville", description="Nashville, TN, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R131885", name="New Orleans", description="New Orleans, LA, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R6571629", name="Dallas", description="Dallas, TX, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R127730", name="West Lafayette", description="West Lafayette, IN, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R207359", name="Los Angeles", description="Los Angeles, CA, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R111968", name="San Francisco", description="San Francisco, CA, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R237385", name="Seattle", description="Seattle, WA, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R1216769", name="Miami", description="Miami, FL, USA", types=["city", "area"]),
    LocationOption(place_id="osm_R175342", name="London", description="London, UK", types=["city", "area"]),
    LocationOption(place_id="osm_R41485", name="Rome", description="Rome, Italy", types=["city", "area"]),
]


@router.get(
    "/autocomplete",
    response_model=LocationOptions,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def autocomplete(
    q: Annotated[str, Query(min_length=2, max_length=100)],
    fast: bool = False,
    _: UserOut = Depends(limit_places),
    client: PlacesClient = Depends(get_places_client),
) -> LocationOptions:
    """Verified cities, regions and parks matching what the user has typed so far.

    Businesses that share a name ("FC Barcelona", "Barcelona airport") are filtered out.
    Send the picked option's placeId and name as a stop to POST /trips/{tripId}/generate.
    With fast=true it answers in about 0.2 s: the full list if it's in by then, else instant suggestions
    (complete=false) whose picked placeId goes through GET /locations/resolve first; ask again without `fast` for
    the full list (it waits for the search already running).
    """
    complete = True
    try:
        if fast and isinstance(client, OpenDataPlacesClient):
            options, complete = await client.autocomplete_fast(q)
        else:
            options = await client.autocomplete(q)
    except PlacesUnavailable:
        options = []

    if not options:
        query_lower = q.lower()
        options = [
            p for p in FALLBACK_VERIFIED_PLACES
            if query_lower in p.name.lower() or query_lower in p.description.lower()
        ]

    return LocationOptions(items=[
        LocationOptionOut(place_id=o.place_id, name=o.name, description=o.description, types=o.types)
        for o in options
    ], complete=complete)


@router.get(
    "/resolve",
    response_model=LocationOptionOut,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def resolve_location(
    place_id: Annotated[str, Query(alias="placeId", min_length=1, max_length=100)],
    _: UserOut = Depends(limit_places),
    client: PlacesClient = Depends(get_places_client),
) -> LocationOptionOut:
    """The verified place an instant suggestion (autocomplete with fast=true) stands for, to send as a stop.
    422 LOCATION_NOT_FOUND when it can't be matched (or the suggestion is over an hour old): search again."""
    option = await client.resolve_option(place_id) if isinstance(client, OpenDataPlacesClient) else None
    if option is None:
        raise LocationNotFound("That place couldn't be verified. Please search for it again.")
    return LocationOptionOut(place_id=option.place_id, name=option.name, description=option.description,
                             types=option.types)


_MUST_VISIT_ERRORS = {
    401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
    429: {"model": ErrorResponse}, 503: {"model": ErrorResponse},
}


async def _trip_area(ctx: MustVisitTripContext, client: PlacesClient, config: RecommenderConfig) -> TripArea:
    return await build_trip_area(ctx.trip_type, ctx.stops, ctx.round_trip, ctx.detour_km, client, config)


def _destination_boxes(area: TripArea) -> list[tuple[LatLng, LatLng]]:
    """Each destination's own search box on a trip to more than one (none otherwise: the trip's one box is used)."""
    if area.trip_type != "destination" or len(area.stops) < 2:
        return []
    boxes = [b for s in area.stops if (b := area.must_visit_bounds(s)) is not None]
    return boxes if len(boxes) == len(area.stops) else []


def _in_turn(lists: list[list[Place]]) -> list[Place]:
    """The lists' places taken in turn (each one's first, then each one's second...)."""
    return [place for rank in zip_longest(*lists) for place in rank if place is not None]


def _sort_results(
    places: list[Place], area: TripArea, config: RecommenderConfig,
    items: list[MustVisitOption], outside: list[MustVisitOutside], seen: set[str],
) -> None:
    for place in places:
        if place.id in seen:
            continue
        seen.add(place.id)
        verdict = classify(place, area, config)
        if isinstance(verdict, Placement):
            items.append(MustVisitOption(
                place_id=place.id, name=place.name, address=place.address,
                location=LatLngOut(lat=place.location.lat, lng=place.location.lng), types=list(place.types),
                primary_type=place.primary_type, hint=verdict.hint,
            ))
        else:
            outside.append(MustVisitOutside(place_id=place.id, name=place.name, address=place.address,
                                            reason=verdict.reason))


@router.post("/must-visit/search", response_model=MustVisitSearchResponse, responses=_MUST_VISIT_ERRORS)
async def search_must_visit(
    body: MustVisitSearchRequest,
    _: UserOut = Depends(limit_places),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> MustVisitSearchResponse:
    """Specific places (sights, restaurants, parks...) matching `q` that are on this trip: inside the
    destination, or for a road trip in one of its stops or near enough to the route.

    Matches elsewhere come back in `outside` with the reason, e.g. the Eiffel Tower on a Barcelona trip.
    Send a picked item's placeId and name as a must-visit when creating or generating the trip.
    Searches go to Photon (OpenStreetMap, free); stops and the route come from a cache after the first."""
    area = await _trip_area(body, client, config)
    limit = config.must_visit.search_results
    items: list[MustVisitOption] = []
    outside: list[MustVisitOutside] = []
    seen: set[str] = set()
    # In the trip's box, and anywhere (ranked toward the trip) at the same time: the second finds the place
    # the traveler likely meant when it's off the trip ("Santa Monica Pier" on a Texas drive), so it can be
    # explained instead of only showing whatever in the box shares its name.
    # A trip to several destinations is searched in each one's own box: one box around all of them (Dallas and
    # Sydney) is half the world, where a search's few results can all be elsewhere ("opera house" found in Hanoi and
    # Paris, not Sydney). Each destination's best matches come first, taken in turn.
    boxes = _destination_boxes(area) or [area.search_bounds()]
    *found, anywhere = await asyncio.gather(*(client.search_places(body.q, box) for box in boxes),
                                            client.search_places(body.q, None, near=area.center),
                                            return_exceptions=True)
    lists = [f for f in found if not isinstance(f, BaseException)]
    if not lists:
        failure = found[0]
        assert isinstance(failure, BaseException)
        raise failure
    _sort_results(_in_turn(lists), area, config, items, outside, seen)
    if not isinstance(anywhere, BaseException):
        _sort_results(anywhere, area, config, items, outside, seen)
    return MustVisitSearchResponse(items=items[:limit], outside=outside[:limit])


@router.post("/must-visit/validate", response_model=MustVisitValidateResponse, responses=_MUST_VISIT_ERRORS)
async def validate_must_visit(
    body: MustVisitValidateRequest,
    _: UserOut = Depends(limit_places),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> MustVisitValidateResponse:
    """Re-check picked must-visits against the trip, e.g. after the traveler changes the destination.

    Uses the coordinates the picker already has, so it costs no place lookups (generation loads and checks
    every must-visit again, so this is guidance, not the final word)."""
    area = await _trip_area(body, client, config)
    results: list[MustVisitCheck] = []
    for picked in {p.place_id: p for p in body.places}.values():
        place = Place(id=picked.place_id, name="", location=LatLng(picked.location.lat, picked.location.lng))
        verdict = classify(place, area, config)
        if isinstance(verdict, Placement):
            results.append(MustVisitCheck(place_id=picked.place_id, ok=True, hint=verdict.hint))
        else:
            results.append(MustVisitCheck(place_id=picked.place_id, ok=False, reason=verdict.reason))
    return MustVisitValidateResponse(results=results)


@router.get("/place-photo", response_model=PlacePhotoOut, responses={429: {"model": ErrorResponse}})
async def place_photo(
    name: Annotated[str, Query(min_length=1, max_length=200)],
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
    _: UserOut = Depends(limit_photos_optional),
    finder: PlacePhotoFinder = Depends(get_photo_finder),
) -> PlacePhotoOut:
    """A real photo of this specific place for its card: a Wikimedia Commons photo that names it, else a
    Mapillary street-level photo facing it. Nulls when there's neither; the card then shows a map of the
    exact spot. Free sources, cached; never fails the page (a source that's down just means no photo)."""
    photo = await finder.find(name, LatLng(lat, lng))
    if photo is None:
        return PlacePhotoOut()
    return PlacePhotoOut(image_url=photo.url, source=photo.source, credit=photo.credit, credit_url=photo.credit_url)


@router.post("/place-photos", response_model=PlacePhotosResponse, responses={429: {"model": ErrorResponse}})
async def place_photos(
    payload: PlacePhotosRequest,
    background: BackgroundTasks,
    caller: UserOut = Depends(limit_photos_optional),
    finder: PlacePhotoFinder = Depends(get_photo_finder),
) -> PlacePhotosResponse:
    """Photos for several cards at once (in the order asked for), as GET /place-photo finds them. Cached places
    answer at once; the rest are looked up side by side (Wikimedia Commons is still asked a few at a time).
    With a tripId, what's found (or that nothing was) is stored on the trip's places after the response goes out
    (`_store_trip_photos`), so the trip opens with its photos next time and never looks them up again."""

    async def one(place: PhotoPlace) -> PlacePhotoOut:
        try:
            photo = await finder.find(place.name, LatLng(place.lat, place.lng))
        except Exception:  # one place's lookup failing never fails the others
            return PlacePhotoOut()
        if photo is None:
            return PlacePhotoOut()
        return PlacePhotoOut(image_url=photo.url, source=photo.source, credit=photo.credit,
                             credit_url=photo.credit_url)

    photos = list(await asyncio.gather(*(one(p) for p in payload.places)))
    if payload.trip_id:
        found = {p.place_id: photo for p, photo in zip(payload.places, photos) if p.place_id}
        if found:
            background.add_task(_store_trip_photos, payload.trip_id, found, caller)
    return PlacePhotosResponse(photos=photos)


def _store_trip_photos(trip_id: str, photos: dict[str, PlacePhotoOut], caller: UserOut) -> None:
    """Runs after the response (in a worker thread). Only for a trip the caller can see, as GET /plan allows;
    never fails anything: worst case the photo is looked up again next time."""
    try:
        service.wait_for_pending_save_sync(trip_id)  # a plan still being saved: store onto that one
        db = get_db()
        key = (trip_id, caller.uid)
        if _photo_access.get(key, 0.0) < time.monotonic():
            trip = trips_repo.get_trip(db, trip_id)
            if trip is None:
                return
            try:
                access.check_trip_role(trip, caller, "viewer")
            except DomainError:
                return
            if len(_photo_access) > 10_000:
                _photo_access.clear()
            _photo_access[key] = time.monotonic() + _PHOTO_ACCESS_S
        repo.save_place_photos(db, trip_id, {
            pid: repo.photo_fields(p.image_url, p.credit, p.credit_url) for pid, p in photos.items()})
    except Exception as exc:
        logger.warning("Couldn't store place photos for trip %s: %r", trip_id, exc)


@router.get(
    "/photo",
    response_model=dict[str, Optional[str]],
    responses={503: {"model": ErrorResponse}},
)
async def get_location_photo(
    query: Annotated[str, Query(min_length=1, max_length=200, description="Name of the location, attraction, or city")],
    lat: Annotated[Optional[float], Query(description="Latitude for coordinate-based geosearch")] = None,
    lng: Annotated[Optional[float], Query(description="Longitude for coordinate-based geosearch")] = None,
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> dict[str, Optional[str]]:
    """Look up an open-access Wikipedia photo for a location or attraction."""
    if not getattr(wikipedia_service, "enabled", False):
        return {"imageUrl": None}
    loc = (lat, lng) if lat is not None and lng is not None else None
    url = await wikipedia_service.get_photo_url(query=query, location=loc)
    return {"imageUrl": url}

