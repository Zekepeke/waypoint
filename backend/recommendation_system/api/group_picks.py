"""Must-visit places: loading new ones, and the ones the group picks by vote (Story 41).

A suggested activity that more than half of the trip's members vote for goes on the trip's must-visit list, as if the
member whose vote decided it had added it, so the next plan fits it in. It's checked like any must-visit picked by
hand: loaded, and refused if it isn't on the trip.

It counts as picked only while that must-visit is on the list. It comes off by itself when its votes drop below a
majority (the next majority adds it again, as if the member casting that vote had added it). Only the trip's owner
can remove it by hand, and that is a veto: votes don't add it again until someone adds the place by hand.

A suggestion is identified by its Wikidata item when it has one ("wd_Q48435"), which the place lookup can't load, so
such a place is found again by name near where the suggestion is, and stored under the OpenStreetMap id that finds it.
"""

from __future__ import annotations

import asyncio
import logging
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.errors import (
    DomainError,
    MustVisitExists,
    MustVisitIsArea,
    MustVisitNotFound,
    MustVisitOutsideTrip,
    MustVisitTooMany,
    RateLimited,
)
from app.rate_limit import places_window
from app.repositories import suggestion_votes as votes_repo
from app.repositories import trips as trips_repo
from app.schemas.trips import LatLngIn, MustVisitPlace, TripOut
from app.schemas.users import UserOut
from recommendation_system import geo
from recommendation_system.api import service
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import MustVisitInput
from recommendation_system.search.must_visit import TripArea, build_trip_area, check_on_trip, load_must_visits
from scheduling.trip_input_adapter import trip_json_to_generate_request

logger = logging.getLogger(__name__)

# How far from the suggestion a place found again by name may be, and still be taken as the same place.
SAME_PLACE_KM = 0.5


async def load_new_must_visits(
    trip: TripOut, places: list[MustVisitPlace], client: PlacesClient, config: RecommenderConfig
) -> dict[str, MustVisitPlace]:
    """Places new to the list, loaded and checked against the trip's stops (422 naming the one that isn't on it), as
    {picked id: place as OpenStreetMap has it}. One place lookup each (cached for a day)."""
    if not places:
        return {}
    request = trip_json_to_generate_request({**trip.model_dump(by_alias=True), "mustVisit": []})
    # The trip's area and the places don't depend on each other: looked up side by side. A failure is raised as it
    # was when they ran one after the other (the area's first).
    area, loaded = await asyncio.gather(
        build_trip_area(request.trip_type, request.stops, request.round_trip, request.preferences.detour_km,
                        client, config),
        load_must_visits([MustVisitInput(place_id=m.place_id, name=m.name) for m in places], client, config, []),
        return_exceptions=True,
    )
    for result in (area, loaded):
        if isinstance(result, BaseException):
            raise result
    assert isinstance(area, TripArea) and isinstance(loaded, list)
    check_on_trip(loaded, area, config)
    # Stored under the id it was picked by (its OSM element), which place lookups resolve again.
    return {
        m.place_id: MustVisitPlace(
            place_id=m.place_id, name=p.name, address=p.address,
            location=LatLngIn(lat=p.location.lat, lng=p.location.lng), types=list(p.types), primary_type=p.primary_type)
        for m, p in zip(places, loaded)
    }


def still_picked(trip: TripOut, picked_as: Optional[str]) -> bool:
    """Whether the must-visit a suggestion became is still on the trip's list (removed, it can be picked again)."""
    return picked_as is not None and any(m.place_id == picked_as for m in trip.must_visit)


def group_pick_entry(trip: TripOut, place_id: str) -> Optional[MustVisitPlace]:
    """The must-visit entry the group voted on for this place, if it's on the list."""
    return next((m for m in trip.must_visit if m.place_id == place_id and m.added_by_vote), None)


@dataclass
class GroupPick:
    """What came of a suggestion reaching a majority: the must-visit place it became, or why it couldn't."""

    added: Optional[MustVisitPlace] = None
    error: Optional[str] = None


def _plain(text: str) -> str:
    """Lowercase without accents: "Sagrada Família" and "Sagrada Familia" are the same name."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)).strip()


def same_place(found: Place, name: str, near: LatLng) -> bool:
    """Whether a search result is the suggestion: named like it (one name holds the other), and close to it."""
    a, b = _plain(found.name), _plain(name)
    return bool(a and b) and (a in b or b in a) and geo.haversine_km(found.location, near) <= SAME_PLACE_KM


async def _find_again(trip: TripOut, name: str, near: LatLng, client: PlacesClient, config: RecommenderConfig) -> Optional[str]:
    """The id the place lookup knows a suggestion by: the nearest search result for its name that is the same place."""
    request = trip_json_to_generate_request({**trip.model_dump(by_alias=True), "mustVisit": []})
    area = await build_trip_area(request.trip_type, request.stops, request.round_trip,
                                 request.preferences.detour_km, client, config)
    found = [p for p in await client.search_places(name, area.search_bounds()) if same_place(p, name, near)]
    found.sort(key=lambda p: geo.haversine_km(p.location, near))
    return found[0].id if found else None


async def _load(trip: TripOut, place_id: str, name: str, near: Optional[LatLng], client: PlacesClient,
                config: RecommenderConfig) -> MustVisitPlace:
    """The suggestion as a must-visit place: by its own id, else (a Wikidata id, or one the lookup doesn't find) by
    name near where it is. MustVisitNotFound if neither finds it; MustVisitOutsideTrip / MustVisitIsArea as usual."""
    if not place_id.startswith("wd_"):
        try:
            return (await load_new_must_visits(trip, [MustVisitPlace(place_id=place_id, name=name)], client, config))[place_id]
        except MustVisitNotFound:
            pass
    found_id = await _find_again(trip, name, near, client, config) if near is not None else None
    if found_id is None:
        raise MustVisitNotFound(f"We couldn't find {name} to add it to your must-visit places.")
    return (await load_new_must_visits(trip, [MustVisitPlace(place_id=found_id, name=name)], client, config))[found_id]


async def add_if_majority(
    db: FirestoreClient,
    trip: TripOut,
    caller: UserOut,
    result: votes_repo.VoteResult,
    place_id: str,
    name: Optional[str],
    near: Optional[LatLng],
    client: PlacesClient,
    config: RecommenderConfig,
) -> Optional[GroupPick]:
    """Add the suggestion to the must-visit list if it has a majority after this vote and isn't on the list (never
    added, or removed since). None if nothing was to be done; else the place added, or why it wasn't (the vote itself
    is saved either way)."""
    if not result.has_majority or result.vetoed or still_picked(trip, result.picked_as):
        return None
    label = name or "That place"
    if not name:
        return GroupPick(error=f"{label} has a majority, but couldn't be added to the must-visit places.")
    try:
        places_window.hit(f"user:{caller.uid}", get_settings().places_requests_per_minute)  # it spends place lookups
        # A generation still saving bumps the version first: waited for while the place is looked up (neither needs
        # the other), and before anything is written.
        saved, loaded = await asyncio.gather(service.wait_for_pending_save(trip.id),
                                             _load(trip, place_id, name, near, client, config),
                                             return_exceptions=True)
        if isinstance(loaded, BaseException):
            raise loaded
        if isinstance(saved, BaseException):  # never raises, but a gather result is typed as if it could
            raise saved
        place = loaded
        doc = {**trips_repo.must_visit_doc(place, caller, datetime.now(timezone.utc)), "addedByVote": True}
        # The place onto the list and the vote marked as having put it there, side by side (separate documents).
        added_to, marked = await asyncio.gather(
            run_in_threadpool(trips_repo.add_must_visit, db, trip.id, doc, caller.uid, config.must_visit.max_places),
            run_in_threadpool(votes_repo.mark_picked, db, trip.id, place_id, place.place_id),
            return_exceptions=True,
        )
        if isinstance(marked, BaseException):
            raise marked
        if isinstance(added_to, MustVisitExists):
            updated = None  # someone added it already (by hand, or a vote cast at the same moment)
        elif isinstance(added_to, BaseException):
            raise added_to
        else:
            updated = added_to
        added = next((m for m in updated.must_visit if m.id == doc["id"]), None) if updated else None
        return GroupPick(added=added)
    except (MustVisitNotFound, MustVisitOutsideTrip, MustVisitIsArea, MustVisitTooMany) as err:
        return GroupPick(error=f"{label} has a majority, but couldn't be added to the must-visit places: {err.message}"
                         if err.message else f"{label} has a majority, but couldn't be added to the must-visit places.")
    except (RateLimited, DomainError, Exception) as err:  # the vote is saved; the next vote for it tries again
        if not isinstance(err, RateLimited):
            logger.exception("Couldn't add a group pick to trip %s", trip.id)
        return GroupPick(error=f"{label} has a majority, but we couldn't add it to the must-visit places right now. "
                               "It's tried again on the next vote for it.")
