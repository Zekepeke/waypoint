from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import RouteNotComputable, RouteNotDrivable, TripAccessDenied, TripNotFound
from app.repositories import trips as trips_repo
from app.schemas.places import TripRouteResult, TripRouteStop
from app.schemas.trips import TripCreate, TripOut
from app.schemas.users import UserOut

if TYPE_CHECKING:
    from app.services.places import PlacesService



def create_trip(
    db: FirestoreClient,
    caller: UserOut,
    payload: TripCreate,
) -> TripOut:
    """Create a new trip owned by the authenticated user."""
    return trips_repo.create_trip(db, caller=caller, payload=payload)


def get_trip(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
) -> TripOut:
    """Fetch trip by ID. Fails with 404 if not found, or 403 if user lacks access."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()

    # Access is allowed if the user is a member, in shared_user_ids, or if the trip is public
    if not trip.is_public and trip.visibility == "private" and caller.uid not in trip.trip_members and caller.uid not in trip.shared_user_ids:
        raise TripAccessDenied()

    return trip


def list_user_trips(
    db: FirestoreClient,
    caller: UserOut,
) -> list[TripOut]:
    """List all trips that the caller owns or is a member of."""
    if not caller.uid or caller.uid == "guest":
        return []
    return trips_repo.list_user_trips(db, caller.uid)


def delete_trip(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
) -> None:
    """Delete a trip. Fails with 404 if not found, or 403 if user lacks access."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()

    if caller.uid not in trip.trip_members:
        raise TripAccessDenied()

    member = trip.trip_members[caller.uid]
    if member.role != "owner" and len(trip.trip_members) > 1:
        raise TripAccessDenied()

    trips_repo.delete_trip(db, trip_id)


async def get_trip_route(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
    places_service: PlacesService,
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback)."""
    trip = get_trip(db, caller, trip_id)

    # 1. Attempt to gather stops and coordinates from the latest generated itinerary
    stop_coords: list[tuple[float, float]] = []
    stop_items: list[TripRouteStop] = []

    from recommendation_system.storage import repository as recommender_repo

    latest = recommender_repo.load_latest(db, trip_id)
    if latest and latest.get("stops"):
        for s in latest.get("stops", []):
            loc = s.get("location") or {}
            lat = loc.get("lat")
            lng = loc.get("lng")
            if lat is not None and lng is not None:
                stop_coords.append((float(lat), float(lng)))
                stop_items.append(
                    TripRouteStop(
                        name=s.get("name") or s.get("query") or "Stop",
                        place_id=s.get("placeId"),
                        latitude=float(lat),
                        longitude=float(lng),
                    )
                )

    # 2. If latest generation has < 2 stops, resolve from trip.stops or city fields
    if len(stop_coords) < 2 and trip.stops:
        for s in trip.stops:
            lat: Optional[float] = None
            lng: Optional[float] = None
            # Attempt to resolve location by place_id if present and not a placeholder
            if (
                s.place_id
                and not s.place_id.startswith("waypoint_")
                and s.place_id not in ("start_city_id", "end_city_id", "dest_place_id")
            ):
                coord = await places_service.get_place_location(s.place_id)
                if coord:
                    lat, lng = coord
            # Fallback to search by name
            if lat is None and s.name:
                found = await places_service.search_places(s.name)
                if found and found[0].latitude is not None and found[0].longitude is not None:
                    lat, lng = found[0].latitude, found[0].longitude

            if lat is not None and lng is not None:
                stop_coords.append((lat, lng))
                stop_items.append(
                    TripRouteStop(
                        name=s.name,
                        place_id=s.place_id,
                        latitude=lat,
                        longitude=lng,
                    )
                )

    if len(stop_coords) < 2:
        raise RouteNotComputable()

    # Check if stops cross oceans without drivable bridges (e.g. USA to England)
    for i in range(len(stop_coords) - 1):
        c1, c2 = stop_coords[i], stop_coords[i + 1]
        if (c1[1] < -50 and c2[1] > -20) or (c2[1] < -50 and c1[1] > -20):
            raise RouteNotDrivable()

    # 3. Compute the route via PlacesService
    route_result = await places_service.calculate_multi_stop_route(stop_coords)
    if route_result is not None:
        return TripRouteResult(
            trip_id=trip_id,
            stops=stop_items,
            distance_meters=route_result.distance_meters,
            duration_seconds=route_result.duration_seconds,
            distance_text=route_result.distance_text,
            duration_text=route_result.duration_text,
            overview_polyline=route_result.overview_polyline,
            points=route_result.points,
        )

    if places_service.is_configured():
        raise RouteNotDrivable()

    # 4. Fallback calculation if routing is offline/unconfigured (e.g. test environment)
    from recommendation_system.domain import LatLng
    from recommendation_system.geo.distance import haversine_km

    total_km = sum(
        haversine_km(
            LatLng(stop_coords[i][0], stop_coords[i][1]),
            LatLng(stop_coords[i + 1][0], stop_coords[i + 1][1]),
        )
        for i in range(len(stop_coords) - 1)
    )
    total_meters = int(total_km * 1000)
    duration_sec = int((total_km / 80.0) * 3600)  # assume 80 km/h average drive speed
    hours = duration_sec // 3600
    minutes = (duration_sec % 3600) // 60
    duration_text = f"{hours}h {minutes}m" if hours > 0 else f"{max(1, minutes)}m"
    miles = total_meters * 0.000621371
    distance_text = f"{miles:.1f} mi"

    # Encode polyline
    def _encode_val(val: int) -> str:
        val = ~(val << 1) if val < 0 else (val << 1)
        chunks = []
        while val >= 0x20:
            chunks.append(chr((0x20 | (val & 0x1F)) + 63))
            val >>= 5
        chunks.append(chr(val + 63))
        return "".join(chunks)

    poly_parts = []
    plat = plng = 0
    for lat, lng in stop_coords:
        lati = round(lat * 1e5)
        lngi = round(lng * 1e5)
        poly_parts.append(_encode_val(lati - plat))
        poly_parts.append(_encode_val(lngi - plng))
        plat, plng = lati, lngi
    encoded_polyline = "".join(poly_parts)

    return TripRouteResult(
        trip_id=trip_id,
        stops=stop_items,
        distance_meters=total_meters,
        duration_seconds=duration_sec,
        distance_text=distance_text,
        duration_text=duration_text,
        overview_polyline=encoded_polyline,
        points=[{"lat": lat, "lng": lng} for (lat, lng) in stop_coords],
    )


