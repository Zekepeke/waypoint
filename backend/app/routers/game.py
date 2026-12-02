"""The photo guessing game: start a round, see its photo, guess where it is, keep or toss the place, and turn the
suitcase into a trip. Signed-in players only, each round private to its player. See services/game.py for picking,
scoring and learning, and services/game_trip.py for the trip."""

from __future__ import annotations

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.errors import ErrorResponse
from app.dependencies import get_places_service
from app.firebase import get_db
from app.rate_limit import limit_game, limit_places
from app.schemas.game import GameRoundOut, GameTripIn, GameTripOut, GuessIn, GuessResult, SuitcaseOut, VerdictIn, VerdictOut
from app.schemas.users import UserOut
from app.services import game as service
from app.services import game_trip
from app.services.places import PlacesService
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient

router = APIRouter(prefix="/game", tags=["game"])

RoundId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
PlaceId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_:.-]{1,200}$")]

_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    429: {"model": ErrorResponse},
}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "GAME_ROUND_NOT_FOUND: no such round for this player."}}


@router.post(
    "/rounds",
    response_model=GameRoundOut,
    status_code=201,
    responses={**_ERRORS, 503: {"model": ErrorResponse, "description": "GAME_POOL_EMPTY: the pool has no places."}},
)
async def start_round(
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> GameRoundOut:
    """Start a round on a random place the player hasn't seen recently. The response doesn't say which place."""
    return await run_in_threadpool(partial(service.start_round, db, caller.uid))


@router.get(
    "/rounds/{round_id}/photo",
    response_class=Response,
    responses={**_ERRORS, **_NOT_FOUND, 200: {"content": {"image/*": {}}},
               502: {"model": ErrorResponse, "description": "GAME_PHOTO_UNAVAILABLE"}},
)
async def round_photo(
    round_id: RoundId,
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """The round's photo, passed through so its own address (which names the file) never reaches the browser."""
    url = await run_in_threadpool(partial(service.round_photo_url, db, caller.uid, round_id))
    content, content_type = await service.fetch_photo(url)
    return Response(content=content, media_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


@router.post(
    "/rounds/{round_id}/guess",
    response_model=GuessResult,
    responses={**_ERRORS, **_NOT_FOUND,
               409: {"model": ErrorResponse, "description": "GAME_ROUND_ALREADY_GUESSED"}},
)
async def guess(
    round_id: RoundId,
    body: GuessIn,
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> GuessResult:
    """Score the guess by distance, plus a bonus when `city` names the place's city, and reveal the place.
    One guess per round."""
    return await run_in_threadpool(partial(service.make_guess, db, caller.uid, round_id, body))


@router.put(
    "/rounds/{round_id}/verdict",
    response_model=VerdictOut,
    responses={**_ERRORS, **_NOT_FOUND,
               409: {"model": ErrorResponse, "description": "GAME_ROUND_NOT_GUESSED: guess the round first."}},
)
async def verdict(
    round_id: RoundId,
    body: VerdictIn,
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> VerdictOut:
    """Keep the revealed place (into the suitcase) or toss it. Later rounds lean toward the countries and kinds of
    places the player keeps. Can be changed: the last verdict counts."""
    return await run_in_threadpool(partial(service.set_verdict, db, caller.uid, round_id, body.keep))


@router.get("/suitcase", response_model=SuitcaseOut, responses=_ERRORS)
async def suitcase(
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> SuitcaseOut:
    """The places the player kept, newest first."""
    return await run_in_threadpool(partial(service.suitcase, db, caller.uid))


@router.delete("/suitcase", status_code=204, response_class=Response, responses=_ERRORS)
async def empty_suitcase(
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Take every place out of the suitcase."""
    await run_in_threadpool(partial(service.empty_suitcase, db, caller.uid))
    return Response(status_code=204)


@router.delete("/suitcase/{place_id}", status_code=204, response_class=Response, responses=_ERRORS)
async def remove_from_suitcase(
    place_id: PlaceId,
    caller: UserOut = Depends(limit_game),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Take a kept place out of the suitcase. Removing one that isn't there is not an error."""
    await run_in_threadpool(partial(service.remove_from_suitcase, db, caller.uid, place_id))
    return Response(status_code=204)


@router.post(
    "/trip",
    response_model=GameTripOut,
    status_code=201,
    responses={**_ERRORS,
               422: {"model": ErrorResponse, "description": "GAME_SUITCASE_EMPTY, GAME_DESTINATION_NOT_FOUND, or "
                                                            "dates and budget the trip form would refuse"},
               503: {"model": ErrorResponse}},
)
async def build_trip(
    body: GameTripIn,
    caller: UserOut = Depends(limit_places),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
    places_service: PlacesService = Depends(get_places_service),
) -> GameTripOut:
    """Make a trip from the suitcase: the city with the most kept places is the destination, kept places on the
    trip are its must-visits, and the kinds of places kept are its styles. Plan it next with
    POST /trips/{id}/generate, as a trip made on the form."""
    return await game_trip.build_trip(db, caller, body, client, config, places_service)
