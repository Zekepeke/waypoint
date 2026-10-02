"""Location picker: the only way a stop gets into a trip is by picking one of these."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.dependencies import require_profile
from app.errors import ErrorResponse
from app.schemas.users import UserOut
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import LocationOptionOut, LocationOptions

router = APIRouter(prefix="/locations", tags=["recommendations"])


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
    options = await client.autocomplete(q)
    return LocationOptions(items=[
        LocationOptionOut(place_id=o.place_id, name=o.name, description=o.description, types=o.types)
        for o in options
    ])
