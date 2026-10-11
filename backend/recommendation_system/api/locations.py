"""Location picker: the only way a stop gets into a trip is by picking one of these."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_wikipedia_service
from app.errors import ErrorResponse, PlacesUnavailable
from app.rate_limit import limit_places
from app.schemas.users import UserOut
from app.services.wikipedia import WikipediaService
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.domain.trip import LocationOption
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import LocationOptionOut, LocationOptions

router = APIRouter(prefix="/locations", tags=["recommendations"])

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
    _: UserOut = Depends(limit_places),
    client: PlacesClient = Depends(get_places_client),
) -> LocationOptions:
    """Verified cities, regions and parks matching what the user has typed so far.

    Businesses that share a name ("FC Barcelona", "Barcelona airport") are filtered out.
    Send the picked option's placeId and name as a stop to POST /trips/{tripId}/generate.
    """
    try:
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
    ])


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

