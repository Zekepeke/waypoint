"""The hotels for every place a trip sleeps (GET /trips/{id}/hotels/stays), found as early as possible.

- Started by generation as soon as a new plan is saved (start_after_generation), so the hotels are usually found, or
  well on the way, by the time the planning page asks; a request that comes meanwhile joins that search rather than
  starting its own.
- A road trip's nights reuse the lodging its generation found along the route (stored with the trip's places):
  a night with enough of it nearby needs no search at all (fallback_provider.remember_lodgings).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories import trips as trips_repo
from app.schemas.hotels import HotelSearchResponse, StayHotels, TripStayHotels
from app.schemas.trips import TripOut
from app.services.rooms import room_guests
from app.schemas.users import UserOut
from app.services import trips as trips_service
from app.services.hotels import drop_excluded_hotels, search_destination_hotels
from app.services.hotels.fallback_provider import offers_excluded_kind, remember_lodgings
from app.services.hotels.stays import Stay, key_of_saved, key_of_stay, stays_from_plan
from app.services.places import PlacesService
from recommendation_system.api import service as recommender_service
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import Recommendation, StopInput, StopOut
from recommendation_system.search import ExcludedArea, resolve_excluded_areas
from recommendation_system.storage import repository as recommender_repo

logger = logging.getLogger(__name__)

# Off in tests: a search started in the background would outlive the test and call the real lodging API.
PREFETCH_AFTER_GENERATION = True

_running: dict[str, "asyncio.Future[TripStayHotels]"] = {}  # by trip id: the search under way, for requests to join


async def excluded_areas(trip: TripOut, client: PlacesClient) -> list[ExcludedArea]:
    """The trip's excluded locations as map areas; none if they can't be located."""
    places = [StopInput(place_id=p.place_id, name=p.name) for p in trip.excluded_locations if p.place_id and p.name]
    if not places:
        return []
    try:
        return await resolve_excluded_areas(places, client, get_recommender_config())
    except Exception as exc:
        logger.warning("Couldn't locate excluded places for trip %s: %r", trip.id, exc)
        return []


async def route_points(db: FirestoreClient, caller: Optional[UserOut], trip: TripOut,
                       places_service: PlacesService) -> list[tuple[float, float]]:
    """The trip's drawn route as (lat, lng) points, for placing nights on the road where the plan knows no town. The
    route is kept with the trip, so this is usually a read; no route is no points, and those nights fall back to
    what the plan knows."""
    try:
        route = await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)  # type: ignore[arg-type]
    except Exception as exc:
        logger.info("No route to place road nights on for trip %s: %r", trip.id, exc)
        return []
    return [(float(p["lat"]), float(p["lng"])) for p in route.points if "lat" in p and "lng" in p]


def _route_lodging(db: FirestoreClient, trip_id: str) -> list[dict[str, object]]:
    """The hotels generation found along the road, in the shape lodging searches return."""
    places: list[Recommendation] = recommender_repo.load_recommendations(db, trip_id)
    return [{"id": r.place_id, "name": r.name, "lat": r.location.lat, "lng": r.location.lng, "address": r.address,
             "types": list(r.types), "primary_type": r.primary_type}
            for r in places if r.category == "lodging" and r.segment == "route"]


def _reuse_route_lodging(stays: list[Stay], found: list[dict[str, object]], trip: TripOut) -> int:
    """Seed each night on the road with the route's hotels near it; how many nights need no search."""
    reused = 0
    for stay in stays:
        if stay.kind == "road" and stay.lat is not None and stay.lng is not None:
            reused += remember_lodgings(
                LatLng(stay.lat, stay.lng), found,  # type: ignore[arg-type]
                trip.preferences.accommodations, getattr(trip.preferences, "excluded_accommodations", None))
    return reused


async def find_stay_hotels(db: FirestoreClient, trip: TripOut, caller: Optional[UserOut], places_client: PlacesClient,
                           places_service: PlacesService, refresh: bool = False) -> TripStayHotels:
    """Hotel options for every place the plan sleeps, saved on the trip with the traveler's picks: a stay the plan
    still has (same place and nights) is read back, and only new ones are searched. Needs a generated plan."""
    latest = await asyncio.to_thread(recommender_repo.load_latest, db, trip.id)
    if latest is None:
        return TripStayHotels()
    days = await asyncio.to_thread(recommender_repo.load_days, db, trip.id)
    stops = [StopOut.model_validate(s) for s in latest.get("stops", [])]
    areas = await excluded_areas(trip, places_client)
    # A saved stay with a kind of place the traveler has since chosen to avoid is searched again, without it.
    avoided = getattr(trip.preferences, "excluded_accommodations", None)
    saved = {} if refresh else {key_of_saved(h): h for h in trip.stay_hotels
                                if not offers_excluded_kind(h.hotels, avoided)}
    road_trip = trip.trip_type == "road_trip"
    points = await route_points(db, caller, trip, places_service) if road_trip else []
    stays = stays_from_plan(days, stops, points, trip.trip_type)
    to_search = [s for s in stays if key_of_stay(s) not in saved]
    if road_trip and any(s.kind == "road" for s in to_search):
        try:
            reused = _reuse_route_lodging(to_search, await asyncio.to_thread(_route_lodging, db, trip.id), trip)
            logger.info("Trip %s: %d nights on the road use the hotels its plan found", trip.id, reused)
        except Exception as exc:  # they are searched instead
            logger.warning("Couldn't read trip %s's route hotels: %r", trip.id, exc)

    async def hotels_for(stay: Stay) -> Optional[StayHotels]:
        kept = saved.get(key_of_stay(stay))
        if kept is not None:
            return kept
        try:
            resp = await search_destination_hotels(
                destination=stay.name, check_in_date=stay.check_in.isoformat(), check_out_date=stay.check_out.isoformat(),
                adults=room_guests(trip), lat=stay.lat, lng=stay.lng,  # one room, for those sharing it
                accommodations=trip.preferences.accommodations,
                excluded_accommodations=getattr(trip.preferences, "excluded_accommodations", None),
            )
        except Exception as exc:  # one place without hotels doesn't hide the others
            logger.warning("Hotel lookup for %s on trip %s failed: %r", stay.name, trip.id, exc)
            resp = HotelSearchResponse(has_hotels=False, destination=stay.name, fallback_reason=str(exc))
        lat, lng = stay.lat, stay.lng
        if lat is None or lng is None:  # found by name: the map pin goes where its hotels are
            where = next((o.location for o in resp.options if o.location is not None), None)
            if where is None:
                return None
            lat, lng = where.latitude, where.longitude
        return StayHotels(kind=stay.kind, stop_index=stay.stop_index, place_id=stay.place_id, name=stay.name,
                          latitude=lat, longitude=lng, check_in_date=stay.check_in.isoformat(),
                          check_out_date=stay.check_out.isoformat(), nights=stay.nights,
                          dates=[d.isoformat() for d in stay.dates], hotels=resp)

    found = [h for h in await asyncio.gather(*(hotels_for(s) for s in stays)) if h is not None]
    # Saved as found (a failed search is not saved, so the next read tries it again); excluded places are left out
    # of the response only, so changing them needs no new search.
    to_save = [h for h in found if h.hotels.has_hotels]
    if sorted(map(key_of_saved, to_save)) != sorted(map(key_of_saved, trip.stay_hotels)):
        try:
            payload = [h.model_dump(by_alias=True, mode="json") for h in to_save]
            await asyncio.to_thread(
                lambda: db.collection("trips").document(trip.id).set({"stayHotels": payload}, merge=True))
            logger.info("Saved %d stay hotel sets for trip %s", len(payload), trip.id)
        except Exception as store_err:
            logger.warning("Could not save stayHotels for trip %s: %r", trip.id, store_err)
    return TripStayHotels(stays=[
        h.model_copy(update={"hotels": drop_excluded_hotels(h.hotels, areas)}) for h in found])


def _track(trip_id: str, task: "asyncio.Future[TripStayHotels]") -> None:
    earlier = _running.get(trip_id)
    if earlier is not None and earlier is not task:
        earlier.cancel()  # for a plan that has since been replaced
    _running[trip_id] = task

    def finished(_: "asyncio.Future[TripStayHotels]") -> None:
        if _running.get(trip_id) is task:
            del _running[trip_id]

    task.add_done_callback(finished)


async def stay_hotels(db: FirestoreClient, trip: TripOut, caller: Optional[UserOut], places_client: PlacesClient,
                      places_service: PlacesService, refresh: bool = False) -> TripStayHotels:
    """find_stay_hotels, joining the trip's search already under way (one generation started, or another request's)
    instead of starting a second. A refresh always searches anew. A plan still being saved is waited for first, and
    the trip read again with it."""
    running = _running.get(trip.id)
    if not refresh and running is not None and running.get_loop() is asyncio.get_running_loop():
        try:
            return await asyncio.shield(running)
        except asyncio.CancelledError:
            if not running.cancelled():
                raise  # this request was cancelled, not the search
        except Exception as exc:  # searched again below
            logger.warning("Trip %s's hotel search failed: %r", trip.id, exc)
    if await recommender_service.wait_for_pending_save(trip.id):
        trip = await asyncio.to_thread(trips_repo.get_trip, db, trip.id) or trip
    task = asyncio.ensure_future(find_stay_hotels(db, trip, caller, places_client, places_service, refresh))
    if not refresh:
        _track(trip.id, task)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        newer = _running.get(trip.id)
        if not task.cancelled() or newer is None:
            raise
        return await asyncio.shield(newer)  # replaced by a newer plan's search (it was regenerated meanwhile)


def start_after_generation(db: FirestoreClient, trip: TripOut, caller: Optional[UserOut], places_client: PlacesClient,
                           places_service: PlacesService) -> None:
    """Find the new plan's hotels once it is saved, in the background, so the planning page finds them ready."""
    if not PREFETCH_AFTER_GENERATION or not getattr(trip.preferences, "suggest_hotels", True):
        return
    if trip.trip_type != "road_trip" and not (trip.stops and len(trip.stops) > 1) and not trip.additional_stops:
        return  # a single destination's hotels are asked for another way (GET /trips/{id}/hotels)

    async def run() -> TripStayHotels:
        await recommender_service.wait_for_pending_save(trip.id)
        try:
            saved = await asyncio.to_thread(trips_repo.get_trip, db, trip.id)
            if saved is None:
                return TripStayHotels()
            found = await find_stay_hotels(db, saved, caller, places_client, places_service)
        except Exception:  # the page's own request searches again
            logger.exception("Finding the hotels for trip %s after generating it failed", trip.id)
            raise
        logger.info("Found the hotels for trip %s's %d stays after generating it", trip.id, len(found.stays))
        return found

    task = asyncio.ensure_future(run())
    task.add_done_callback(lambda t: t.cancelled() or t.exception())  # retrieved, so an unjoined failure isn't reported twice
    _track(trip.id, task)

