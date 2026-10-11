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

# Offered when autocomplete is unavailable or finds nothing. Geoapify place ids (OpenStreetMap relations).
FALLBACK_VERIFIED_PLACES: list[LocationOption] = [
    LocationOption(place_id="5194a2957b81c9024059ece5d2533f6d4840f00101f9016517010000000000c002089203055061726973", name="Paris", description="Paris, France", types=["city", "area"]),
    LocationOption(place_id="517009c03fa56a0140596f8c5363f8b04440f00101f9012e4f050000000000c0020892030942617263656c6f6e61", name="Barcelona", description="Barcelona, Spain", types=["city", "area"]),
    LocationOption(place_id="512088e244aae662405903907f0b57ef40c0f00101f901f5bc570000000000c002089203065379646e6579", name="Sydney", description="Sydney NSW, Australia", types=["city", "area"]),
    LocationOption(place_id="51cf424cd37178614059d0bb0c5aa3d64140f00101f901d58b170000000000c00208920305546f6b796f", name="Tokyo", description="Tokyo, Japan", types=["city", "area"]),
    LocationOption(place_id="51d9d1938d628052c0595938a4ac3a5b4440f00101f90121af020000000000c002089203084e657720596f726b", name="New York", description="New York, NY, USA", types=["city", "area"]),
    LocationOption(place_id="51763b5684f6e755c05914d10a6712f04440f00101f901ecde010000000000c002089203074368696361676f", name="Chicago", description="Chicago, IL, USA", types=["city", "area"]),
    LocationOption(place_id="511756e01a8eb155c0598fb39f7bc5144240f00101f9016003030000000000c002089203094e61736876696c6c65", name="Nashville", description="Nashville, TN, USA", types=["city", "area"]),
    LocationOption(place_id="51812f3b7ab28456c059535337bcc5f43d40f00101f9012d03020000000000c0020892030b4e6577204f726c65616e73", name="New Orleans", description="New Orleans, LA, USA", types=["city", "area"]),
    LocationOption(place_id="51fa87e3afff3258c059e2a6abe05c634040f00101f9016d46640000000000c0020892030644616c6c6173", name="Dallas", description="Dallas, TX, USA", types=["city", "area"]),
    LocationOption(place_id="510f48c2be1dba55c05958b2bedc82364440f00101f901f2f2010000000000c0020892030e57657374204c6166617965747465", name="West Lafayette", description="West Lafayette, IN, USA", types=["city", "area"]),
    LocationOption(place_id="512ba5677a898f5dc059e1cbe957df064140f00101f901ff29030000000000c0020892030b4c6f7320416e67656c6573", name="Los Angeles", description="Los Angeles, CA, USA", types=["city", "area"]),
    LocationOption(place_id="519c7d2fcf149a5ec05966eabf18dbe44240f00101f90160b5010000000000c0020892030d53616e204672616e636973636f", name="San Francisco", description="San Francisco, CA, USA", types=["city", "area"]),
    LocationOption(place_id="51c0e95dbc1f955ec05933e3c85e4acd4740f00101f901499f030000000000c0020892030753656174746c65", name="Seattle", description="Seattle, WA, USA", types=["city", "area"]),
    LocationOption(place_id="510206eee5630c54c05989fb7e202fc63940f00101f9010191120000000000c002089203054d69616d69", name="Miami", description="Miami, FL, USA", types=["city", "area"]),
    LocationOption(place_id="51fd2488049d5ac0bf59e23f38faf3c04940f00101f901eeac020000000000c0020892030e47726561746572204c6f6e646f6e", name="London", description="London, UK", types=["city", "area"]),
    LocationOption(place_id="5190604fe042f72840592cadd05158f24440f00101f9010da2000000000000c00208920304526f6d65", name="Rome", description="Rome, Italy", types=["city", "area"]),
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

