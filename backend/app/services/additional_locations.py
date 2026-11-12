"""Adding a suggested city or park (recommendation_system/search/suggested_places.py) to a trip as a stop of its own.

The suggestion comes from the stored destination list, whose ids are Wikidata's, while a trip's stops are places the
location search knows (planning loads each by its id). So the place is looked up by name the way the trip form's
location picker would, and the match is the area within MATCH_KM of the suggestion. A destination trip gets it as
an additional destination; a road trip as a stop along the way, placed where it adds the least driving.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from app.errors import StopsInvalid
from app.schemas.trips import PlaceItem, TripOut
from recommendation_system import geo
from recommendation_system.domain import LatLng
from recommendation_system.places import PlacesClient

MATCH_KM = 40.0  # the location search's place and the suggestion are the same city if this close
CANDIDATES = 4  # location search results checked for a match


async def find_stop(client: PlacesClient, name: str, at: LatLng) -> PlaceItem:
    """The location search's place for the suggestion: an area (a city, region or park) near where it is."""
    options = await client.autocomplete(name)
    for i, option in enumerate(options[:CANDIDATES]):
        resolved = await client.place_area(option.place_id, i, option.name)
        if resolved is None or "area" not in resolved.types:
            continue
        if geo.haversine_km(resolved.location, at) <= MATCH_KM:
            return PlaceItem(place_id=option.place_id, name=option.name, description=option.description,
                             types=list(option.types))
    raise StopsInvalid(f"Couldn't find {name} as a place to add to the trip. Try adding it from the trip's form.")


def cheapest_position(path: Sequence[Optional[LatLng]], new: LatLng) -> int:
    """Where in `path` (the trip's places in driving order) `new` adds the least distance: the index of the place it
    goes before. Places whose location isn't known are kept, and their legs skipped. Never before the start."""
    best, best_extra = len(path), float("inf")
    for i in range(1, len(path)):
        a, b = path[i - 1], path[i]
        if a is None or b is None:
            continue
        extra = geo.haversine_km(a, new) + geo.haversine_km(new, b) - geo.haversine_km(a, b)
        if extra < best_extra:
            best, best_extra = i, extra
    return best


def destination_fields(trip: TripOut, stop: PlaceItem) -> dict[str, Any]:
    """The fields a destination trip saves with the place added as an additional destination."""
    if stop.place_id in trip.additional_stop_place_ids or any(s.place_id == stop.place_id for s in trip.stops):
        raise StopsInvalid(f"{stop.name} is already on this trip.")
    fields: dict[str, Any] = {
        "additionalStops": [*trip.additional_stops, stop.description or stop.name],
        "additionalStopPlaceIds": [*trip.additional_stop_place_ids, stop.place_id],
    }
    if len(trip.stops) > 1:  # stops saved in full (main destination and extras) are what planning reads
        fields["stops"] = [*(s.model_dump(by_alias=True) for s in trip.stops), stop.model_dump(by_alias=True)]
    return fields


def _road_stops(trip: TripOut) -> list[PlaceItem]:
    """The road trip's places in driving order, as planning reads them: `stops` when saved, else the form's fields
    (start, stops along the way, end; a round trip turns at its destination, if it has one, and comes home)."""
    if trip.stops:
        return list(trip.stops)
    if not trip.starting_city or not trip.starting_city_place_id:
        return []
    start = PlaceItem(place_id=trip.starting_city_place_id, name=trip.starting_city.split(",")[0].strip(),
                      description=trip.starting_city)
    middle = [PlaceItem(place_id=pid, name=name.split(",")[0].strip(), description=name)
              for name, pid in zip(trip.stops_along_way, trip.stops_along_way_place_ids)]
    end: list[PlaceItem] = []
    if trip.ending_city and trip.ending_city_place_id and trip.ending_city_place_id != start.place_id:
        end = [PlaceItem(place_id=trip.ending_city_place_id, name=trip.ending_city.split(",")[0].strip(),
                         description=trip.ending_city)]
    round_trip = trip.round_trip is True or trip.is_round_trip is True
    return [start, *middle, *end, *([start] if round_trip else [])]


def road_trip_fields(trip: TripOut, stop: PlaceItem, at: LatLng, located: dict[str, LatLng],
                     max_stops: int) -> dict[str, Any]:
    """The fields a road trip saves with the place added as a stop along the way, where it adds the least driving.
    `located`: where the trip's places are, by place id (from its plan)."""
    stops = _road_stops(trip)
    if len(stops) < 2:
        raise StopsInvalid("Add a start and an end to this road trip before adding stops along the way.")
    if any(s.place_id == stop.place_id for s in stops):
        raise StopsInvalid(f"{stop.name} is already on this trip.")
    if len(stops) + 1 > max_stops:
        raise StopsInvalid(f"A trip can have at most {max_stops} stops.")
    # Between two of the trip's places: never before the start or after the end (a round trip's end is home).
    position = min(max(cheapest_position([located.get(s.place_id) for s in stops], at), 1), len(stops) - 1)
    stops.insert(position, stop)
    # The form's "stops along the way" are everything between the start and the end, less a round trip's
    # destination (its own field) and its way home to the start.
    start_id = stops[0].place_id
    middle = [s for s in stops[1:-1] if s.place_id not in (start_id, trip.ending_city_place_id)]
    return {
        "stops": [s.model_dump(by_alias=True) for s in stops],
        "stopsAlongWay": [s.description or s.name for s in middle],
        "stopsAlongWayPlaceIds": [s.place_id for s in middle],
    }


def _main_destination(trip: TripOut) -> Optional[PlaceItem]:
    """A destination trip's main destination: its first saved stop, else the form's primary destination."""
    if trip.stops:
        return trip.stops[0]
    if trip.primary_destination and trip.primary_destination_place_id:
        return PlaceItem(place_id=trip.primary_destination_place_id,
                         name=trip.primary_destination.split(",")[0].strip(), description=trip.primary_destination)
    return None


def _no_repeats(places: Sequence[PlaceItem], taken: set[str]) -> None:
    seen = set(taken)
    for place in places:
        if place.place_id in seen:
            raise StopsInvalid(f"{place.name} is on this trip more than once.")
        seen.add(place.place_id)


def destination_places_fields(trip: TripOut, places: Sequence[PlaceItem], max_stops: int) -> dict[str, Any]:
    """The fields a destination trip saves with `places` as its additional destinations (in place of the ones it
    has): the form's lists, and its stops (main destination first) when it keeps them in full."""
    main = _main_destination(trip)
    if main is None:
        raise StopsInvalid("Choose this trip's destination before adding more destinations.")
    _no_repeats(places, {main.place_id})
    if len(places) + 1 > max_stops:
        raise StopsInvalid(f"A trip can have at most {max_stops} stops.")
    fields: dict[str, Any] = {
        "additionalStops": [p.description or p.name for p in places],
        "additionalStopPlaceIds": [p.place_id for p in places],
    }
    if trip.stops:  # stops saved in full (main destination and extras) are what planning reads
        fields["stops"] = [main.model_dump(by_alias=True), *(p.model_dump(by_alias=True) for p in places)]
    return fields


def road_trip_places_fields(trip: TripOut, places: Sequence[PlaceItem], max_stops: int) -> dict[str, Any]:
    """The fields a road trip saves with `places` as its stops along the way, in the order given (in place of the
    ones it has): its start, then them, then its end (a round trip's destination, then home), as planning reads."""
    stops = _road_stops(trip)
    if len(stops) < 2:
        raise StopsInvalid("Add a start and an end to this road trip before adding stops along the way.")
    start = stops[0]
    round_trip = trip.round_trip is True or trip.is_round_trip is True
    # What stays: the start, and the end (a round trip's destination, if it has one, and the way home).
    end = [s for s in stops[1:] if s.place_id == trip.ending_city_place_id and s.place_id != start.place_id][:1]
    home = [start] if round_trip else ([] if end else [stops[-1]])
    tail = [*end, *home]
    _no_repeats(places, {start.place_id, *(s.place_id for s in tail)})
    path = [start, *places, *tail]
    if len(path) > max_stops:
        raise StopsInvalid(f"A trip can have at most {max_stops} stops.")
    return {
        "stops": [s.model_dump(by_alias=True) for s in path],
        "stopsAlongWay": [p.description or p.name for p in places],
        "stopsAlongWayPlaceIds": [p.place_id for p in places],
    }
