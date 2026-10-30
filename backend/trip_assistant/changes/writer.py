"""Writing a settings change the way the trip page does: each setting through the route that already changes it
(PUT /stops, /dates, /budget, /preferences, /must-visit, so their checks and side effects apply), then generating the
trip again from the stored trip, as the page does after each of those. The route functions are called directly,
as the service functions behind them (the caller's edit rights were already checked)."""

from __future__ import annotations

from fastapi import Response
from google.cloud.firestore import Client as FirestoreClient

from app.schemas.trips import (
    BudgetUpdate,
    DatesUpdate,
    MustVisitPlace,
    MustVisitUpdate,
    PlaceItem,
    PreferencesUpdate,
    StopsUpdate,
)
from app.schemas.users import UserOut
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import router as plan_routes
from recommendation_system.api import service as plan_service
from recommendation_system.config import RecommenderConfig
from recommendation_system.places import PlacesClient
from recommendation_system.places.photos import PlacePhotoFinder
from trip_assistant.changes.models import TripFieldChanges


async def write_trip_changes(
    trip_id: str,
    changes: TripFieldChanges,
    *,
    caller: UserOut,
    db: FirestoreClient,
    client: PlacesClient,
    config: RecommenderConfig,
    weather: WeatherService,
    wikipedia: WikipediaService,
    photo_finder: PlacePhotoFinder,
) -> None:
    # Stops first (must-visits are checked against them), dates before the budget (its floor is per day).
    if changes.stops is not None:
        await plan_routes.set_stops(trip_id, StopsUpdate(stops=[PlaceItem(place_id=s.place_id, name=s.name)
                                                                for s in changes.stops]), caller, db, config)
    if changes.start_date is not None and changes.end_date is not None:
        await plan_routes.set_dates(trip_id, DatesUpdate(start_date=changes.start_date, end_date=changes.end_date),
                                    caller, db)
    if changes.budget is not None:
        await plan_routes.set_budget(trip_id, BudgetUpdate(budget=changes.budget), caller, db)
    if changes.pace is not None or changes.styles is not None:
        prefs = PreferencesUpdate.model_validate(
            {k: v for k, v in (("pace", changes.pace), ("styles", changes.styles)) if v is not None})
        await plan_routes.set_preferences(trip_id, prefs, caller, db, config)
    if changes.must_visit is not None:
        wanted = MustVisitUpdate(must_visit=[MustVisitPlace(place_id=m.place_id, name=m.name)
                                             for m in changes.must_visit])
        await plan_routes.set_must_visit(trip_id, wanted, caller, db, client, config)
    await plan_routes.generate(
        trip_id, Response(), payload=None, include_plan=False, caller=caller, db=db, client=client, config=config,
        weather_service=weather, wikipedia_service=wikipedia, photo_finder=photo_finder)
    await plan_service.wait_for_pending_save(trip_id)  # Apply records the plan as saved, for Undo's check
