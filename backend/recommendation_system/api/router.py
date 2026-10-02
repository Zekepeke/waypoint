from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_profile
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.users import UserOut
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import (
    GenerateRequest,
    GenerateResponse,
    RecommendationList,
    RecommendationStatus,
    TripId,
)

router = APIRouter(prefix="/trips", tags=["recommendations"])


@router.post(
    "/{trip_id}/generate",
    response_model=GenerateResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def generate(
    trip_id: Annotated[TripId, Path()],
    payload: GenerateRequest,
    _: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> GenerateResponse:
    """Search, score and schedule the trip, replacing any earlier generation for it.

    With refreshSearch false (the default), a stored search for the same stops/styles is
    reused and only scoring + scheduling re-run (e.g. after the dates change).
    """
    # TODO: once trips are stored, check the caller is a member of trip_id (403 otherwise).
    return await service.generate_for_trip(db, trip_id, payload, client, config)


@router.get(
    "/{trip_id}/recommendations",
    response_model=RecommendationList,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_recommendations(
    trip_id: Annotated[TripId, Path()],
    status: Optional[RecommendationStatus] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    _: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> RecommendationList:
    """Every scored place for the trip in rank order; filter by status (e.g. "suggested" for the panel)."""
    # TODO: trip membership check, as above.
    return service.list_recommendations(db, trip_id, status, limit)
