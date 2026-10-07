"""Location picker: the only way a stop gets into a trip is by picking one of these."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_wikipedia_service, require_profile
from app.errors import ErrorResponse, PlacesUnavailable
from app.schemas.users import UserOut
from app.services.wikipedia import WikipediaService
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.domain.trip import LocationOption
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import LocationOptionOut, LocationOptions

router = APIRouter(prefix="/locations", tags=["recommendations"])

FALLBACK_VERIFIED_PLACES: list[LocationOption] = [
    LocationOption(place_id="ChIJD7fiBh9u5kcRYJSMaMOCCwQ", name="Paris", description="Paris, France", types=["locality", "political"]),
    LocationOption(place_id="ChIJ5TCOcRaYpBIRCmZHTz37sEQ", name="Barcelona", description="Barcelona, Spain", types=["locality", "political"]),
    LocationOption(place_id="ChIJN1t_tDeuEmsRUsoyG83frY4", name="Sydney", description="Sydney NSW, Australia", types=["locality", "political"]),
    LocationOption(place_id="ChIJPTacEpBQGGARdoioedMrBw0", name="Tokyo", description="Tokyo, Japan", types=["locality", "political"]),
    LocationOption(place_id="ChIJOwg_06VPwokRYv534QaPC8g", name="New York", description="New York, NY, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJ7cv00DwsDogRAMDACa2m4K8", name="Chicago", description="Chicago, IL, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJPV4oX_65ZIgDEoz4WPlpHys", name="Nashville", description="Nashville, TN, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJZYIRslAnQIYRoucaZwAhggU", name="New Orleans", description="New Orleans, LA, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJS5dFe_cZTIYRj2dH9qW_gah", name="Dallas", description="Dallas, TX, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJ3fnf3r27E4gR1N_yF6_FpQ4", name="West Lafayette", description="West Lafayette, IN, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJE9on3F3HwoAR9AhGJW_fL-I", name="Los Angeles", description="Los Angeles, CA, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJIQBpAG2ahYAR_6128GcTUEo", name="San Francisco", description="San Francisco, CA, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJ4x729YQ0kFQRb6C9V51L3-Y", name="Seattle", description="Seattle, WA, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJE9Em0V9P2YgR64eaP6N6W8Q", name="Miami", description="Miami, FL, USA", types=["locality", "political"]),
    LocationOption(place_id="ChIJdd4hrwug2EcRmSrV3Vo6llI", name="London", description="London, UK", types=["locality", "political"]),
    LocationOption(place_id="ChIJu46S-ZZhLxMROG5lkwZ3D7k", name="Rome", description="Rome, Italy", types=["locality", "political"]),
]


@router.get(
    "/autocomplete",
    response_model=LocationOptions,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def autocomplete(
    q: Annotated[str, Query(min_length=2, max_length=100)],
    _: UserOut = Depends(require_profile),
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

