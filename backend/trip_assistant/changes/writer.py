"""Writing a settings change the way the trip page does: each setting through the route that already changes it
(PUT /stops, /dates, /budget, /preferences, /excluded-locations, /must-visit, so their checks and side effects apply; a
destination trip's destinations as POST /additional-locations saves them), then generating the
trip again from the stored trip, as the page does after each of those. The route functions are called directly,
as the service functions behind them (the caller's edit rights were already checked)."""

from __future__ import annotations

from typing import Any

from fastapi import Response
from fastapi.concurrency import run_in_threadpool
from google.cloud.firestore import Client as FirestoreClient

from app.errors import StopsInvalid, TripNotFound
from app.repositories import trips as trips_repo
from app.schemas.trips import (
    BudgetUpdate,
    DatesUpdate,
    ExcludedLocationsUpdate,
    MustVisitPlace,
    MustVisitUpdate,
    PlaceItem,
    PreferencesUpdate,
    StopsUpdate,
    TripOut,
)
from app.schemas.users import UserOut
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import router as plan_routes
from recommendation_system.api import service as plan_service
from recommendation_system.config import RecommenderConfig
from recommendation_system.places import PlacesClient
from recommendation_system.places.photos import PlacePhotoFinder
from trip_assistant.changes.models import PlaceRef, TripFieldChanges


def destination_fields(trip: TripOut, destinations: list[PlaceRef]) -> dict[str, Any]:
    """The fields a destination trip saves its destinations in (main one first), as POST /additional-locations
    writes them: the full stops list, which planning reads, and the form's additional-destination fields. A stop
    the trip already has keeps what was stored with it (its description and types)."""
    stored = {s.place_id: s for s in trip.stops}
    stops = [stored.get(d.place_id) or PlaceItem(place_id=d.place_id, name=d.name) for d in destinations]
    extras = stops[1:]
    return {
        "stops": [s.model_dump(by_alias=True) for s in stops],
        "additionalStops": [s.description or s.name for s in extras],
        "additionalStopPlaceIds": [s.place_id for s in extras],
    }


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
    # Each route is called as the trip page would call it: with the trip as it is now and its current version, so
    # the edit goes through mutate_trip (version bump, live/state). Reloaded before each, since the one before it
    # bumped the version. Stops first (must-visits are checked against them), dates before the budget (its floor is
    # per day).
    async def current() -> tuple[TripOut, int]:
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
        if trip is None:
            raise TripNotFound()
        return trip, trip.version

    if changes.stops is not None:
        trip, version = await current()
        if trip.trip_type == "destination":
            limit = config.limits.max_stops
            if len(changes.stops) > limit:
                raise StopsInvalid(f"A trip can have at most {limit} destinations.")
            updated = await run_in_threadpool(trips_repo.set_fields, db, trip_id,
                                              destination_fields(trip, changes.stops), version, caller.uid)
            if updated is None:
                raise TripNotFound()
        else:
            await plan_routes.set_stops(
                StopsUpdate(stops=[PlaceItem(place_id=s.place_id, name=s.name) for s in changes.stops]),
                trip, version, caller, db, config)
    if changes.start_date is not None and changes.end_date is not None:
        trip, version = await current()
        await plan_routes.set_dates(
            DatesUpdate(start_date=changes.start_date, end_date=changes.end_date), trip, version, caller, db)
    if changes.budget is not None:
        trip, version = await current()
        await plan_routes.set_budget(BudgetUpdate(budget=changes.budget), trip, version, caller, db)
    if changes.pace is not None or changes.styles is not None:
        prefs = PreferencesUpdate.model_validate(
            {k: v for k, v in (("pace", changes.pace), ("styles", changes.styles)) if v is not None})
        trip, version = await current()
        await plan_routes.set_preferences(prefs, trip, version, caller, db, config)
    if changes.excluded is not None:  # before must-visits: a place taken off the list can then be one
        trip, version = await current()
        await plan_routes.set_excluded_locations(
            ExcludedLocationsUpdate(excluded_locations=[PlaceItem(place_id=p.place_id, name=p.name)
                                                        for p in changes.excluded]),
            trip, version, caller, db)
    if changes.must_visit is not None:
        wanted = MustVisitUpdate(must_visit=[MustVisitPlace(place_id=m.place_id, name=m.name)
                                             for m in changes.must_visit])
        trip, version = await current()
        await plan_routes.set_must_visit(wanted, trip, version, caller, db, client, config)
    trip, version = await current()
    await plan_routes.generate(
        Response(), payload=None, include_plan=False, trip=trip, expected_version=version, caller=caller, db=db,
        client=client, config=config, weather_service=weather, wikipedia_service=wikipedia, photo_finder=photo_finder)
    await plan_service.wait_for_pending_save(trip_id)  # Apply records the plan as saved, for Undo's check
