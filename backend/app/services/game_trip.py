"""A trip built from the guessing game's suitcase, then planned by the normal trip generator.

- Destination: the city the player kept the most places in (on a tie, the one they kept a place in most recently).
  Its stop is the city's verified area id from the pool (cityPlaceId), else the autocomplete option with the city's
  name in its country, so the stop is as verified as one picked on the trip form.
- Must-visits: the kept places in that city first, then the player's other kept places in the same country, up to the
  trip's must-visit limit. Pool places are known by their Wikidata item, which the place lookup can't load, so each is
  found again by name near where it is (as group picks are) and kept only if it's on the trip, which leaves out a
  kept place across the country but takes one just outside the city. Any that don't make it are listed as skipped.
- Styles: the kinds of places the player keeps more than tosses, each counted toward its style the way a plan's
  visits are (config inferred_styles), at most MAX_STYLES, the strongest first. None leaves the usual defaults.

The trip is created as the trip form creates one (app/services/trips.create_trip), with the most recent kept photo
in that city as its cover. Planning it is the client's next call, POST /trips/{id}/generate, as after the form.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Optional

from fastapi.exceptions import RequestValidationError
from google.cloud.firestore import Client as FirestoreClient
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.errors import GameDestinationNotFound, GameSuitcaseEmpty, PlacesUnavailable
from app.repositories import game as repo
from app.repositories.game import GamePlace, Taste
from app.schemas.game import GameTripIn, GameTripOut, GameTripSkip
from app.schemas.trips import LatLngIn, MustVisitPlace, PlaceItem, TripCreate
from app.schemas.users import UserOut
from app.services import trips as trips_service
from app.services.game import normalize_city
from app.services.places import PlacesService
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import MustVisitInput, StopInput
from recommendation_system.search.must_visit import build_trip_area, load_must_visits_leniently, split_on_trip

MAX_STYLES = 3
# How far the map's place may be from the pool's point and still be taken as the same one. Wider than a group pick's
# 0.5 km: the pool's point is Wikidata's, which for a big park or old town can sit a little off OSM's.
SAME_PLACE_KM = 1.5


def _city_key(place: GamePlace) -> tuple[str, str]:
    return normalize_city(place.city), normalize_city(place.country)


def destination_places(kept: list[GamePlace]) -> list[GamePlace]:
    """The kept places in the destination city, newest first. `kept` is oldest first."""
    counts = Counter(_city_key(p) for p in kept)
    latest = {_city_key(p): i for i, p in enumerate(kept)}
    best = max(counts, key=lambda k: (counts[k], latest[k]))
    return [p for p in reversed(kept) if _city_key(p) == best]


def must_visit_candidates(kept: list[GamePlace], in_city: list[GamePlace], limit: int) -> list[GamePlace]:
    """The city's kept places, then the rest of the country's, newest first, at most `limit`."""
    country = _city_key(in_city[0])[1]
    rest = [p for p in reversed(kept) if p not in in_city and _city_key(p)[1] == country]
    return (in_city + rest)[:limit]


def favored_styles(taste: Taste, config: RecommenderConfig) -> list[str]:
    """Trip styles from the kinds of places kept more than tossed, strongest first."""
    scores: Counter[str] = Counter()
    for category, counts in (taste.get("category") or {}).items():
        style = config.inferred_styles.get(category)
        if style in config.styles:
            scores[style] += int(counts.get("keep") or 0) - int(counts.get("toss") or 0)
    ranked = sorted(((n, s) for s, n in scores.items() if n > 0), key=lambda ns: (-ns[0], ns[1]))
    return [s for _, s in ranked[:MAX_STYLES]]


async def resolve_destination(in_city: list[GamePlace], client: PlacesClient) -> PlaceItem:
    """The destination city as a verified stop."""
    first = in_city[0]
    label = f"{first.city}, {first.country}"
    known = next((p.city_place_id for p in in_city if p.city_place_id), None)
    if known:
        return PlaceItem(place_id=known, name=first.city, description=label)
    names = {normalize_city(n) for n in (first.city, *first.city_aliases)}
    try:
        options = await client.autocomplete(first.city)
    except PlacesUnavailable:
        options = []
    country = normalize_city(first.country)
    for option in options:
        if normalize_city(option.name) in names and country in normalize_city(option.description):
            return PlaceItem(place_id=option.place_id, name=option.name, description=option.description)
    raise GameDestinationNotFound(f"We couldn't find {label} on the map to plan a trip there.")


def _same_place(found: Place, place: GamePlace) -> bool:
    a, b = normalize_city(found.name), normalize_city(place.name)
    return bool(a and b) and (a in b or b in a) and not found.area and \
        geo.haversine_km(found.location, LatLng(place.lat, place.lng)) <= SAME_PLACE_KM


async def resolve_must_visits(
    stop: PlaceItem, candidates: list[GamePlace], client: PlacesClient, config: RecommenderConfig,
) -> tuple[list[MustVisitPlace], list[GameTripSkip]]:
    """The candidates found on the map and on the trip, as must-visits, and why each other one isn't."""
    area = await build_trip_area("destination", [StopInput(place_id=stop.place_id, name=stop.name)], False, None,
                                 client, config)
    bounds = area.search_bounds()

    async def find(place: GamePlace) -> Optional[str]:
        point = LatLng(place.lat, place.lng)
        found = [f for f in await client.search_places(place.name, bounds, near=point) if _same_place(f, place)]
        found.sort(key=lambda f: geo.haversine_km(f.location, point))
        return found[0].id if found else None

    ids = await asyncio.gather(*(find(p) for p in candidates))
    skipped = [GameTripSkip(place_id=p.id, name=p.name, reason=f"We couldn't find {p.name} on the map.")
               for p, found_id in zip(candidates, ids) if found_id is None]
    wanted = [(p, MustVisitInput(place_id=i, name=p.name)) for p, i in zip(candidates, ids) if i is not None]
    by_input_id = {m.place_id: p for p, m in wanted}
    loaded, unusable = await load_must_visits_leniently([m for _, m in wanted], client, config, [])
    on_trip, outside = split_on_trip(loaded, area, config)
    for skip in unusable + outside:
        p = by_input_id[skip.place_id]
        skipped.append(GameTripSkip(place_id=p.id, name=p.name, reason=skip.message))
    must = [
        MustVisitPlace(place_id=m.place_id, name=found.name, address=found.address,
                       location=LatLngIn(lat=found.location.lat, lng=found.location.lng), types=list(found.types),
                       primary_type=found.primary_type)
        for m, found in on_trip
    ]
    return must, skipped


async def build_trip(
    db: FirestoreClient, caller: UserOut, body: GameTripIn, client: PlacesClient, config: RecommenderConfig,
    places_service: Optional[PlacesService],
) -> GameTripOut:
    progress = await run_in_threadpool(repo.load_progress, db, caller.uid)
    kept = await run_in_threadpool(repo.get_places, db, progress.kept)
    if not kept:
        raise GameSuitcaseEmpty()
    in_city = destination_places(kept)
    stop = await resolve_destination(in_city, client)
    styles = favored_styles(progress.taste, config)
    must, skipped = await resolve_must_visits(
        stop, must_visit_candidates(kept, in_city, config.must_visit.max_places), client, config)
    cover = in_city[0]
    try:
        payload = TripCreate(
            name=body.name or f"Trip to {stop.name}",
            trip_type="destination",
            start_date=body.start_date,
            end_date=body.end_date,
            primary_destination=stop.name,
            primary_destination_place_id=stop.place_id,
            starting_city=body.starting_city,
            starting_city_place_id=body.starting_city_place_id,
            stops=[stop],
            must_visit=must,
            image_url=cover.photo_url,
            image_credit=cover.photo_credit,
            image_credit_url=cover.photo_credit_url,
            preferences={"budget": body.budget, "pace": body.pace, "tripStyles": styles},
        )
    except ValidationError as exc:  # dates or budget the trip form would refuse: the same 422
        raise RequestValidationError(exc.errors()) from exc
    trip = await trips_service.create_trip(db, caller, payload, places_service)
    return GameTripOut(trip=trip, destination=stop.description or stop.name, must_visit=[m.name for m in must],
                       styles=styles, skipped=skipped)
