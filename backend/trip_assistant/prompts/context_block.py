"""The "Trip" section of the prompt. Wave 1 states only the trip's own fields; Wave 2/3 replace this with the
itinerary overview rendered from the trip's stored plan."""

from __future__ import annotations

from app.schemas.trips import TripOut


def _destinations(trip: TripOut) -> str:
    if trip.trip_type == "road_trip":
        parts = [trip.starting_city, *trip.stops_along_way, trip.ending_city]
        names = [part for part in parts if part]
        return " -> ".join(names) if names else trip.destination_summary
    names = [name for name in [trip.primary_destination, *trip.additional_stops] if name]
    return ", ".join(names) if names else trip.destination_summary


def render_trip_basics(trip: TripOut) -> str:
    days = (trip.end_date - trip.start_date).days + 1
    kind = "Road trip" if trip.trip_type == "road_trip" else "Destination trip"
    lines = [
        f"Name: {trip.name}",
        f"{kind}: {_destinations(trip)}",
        f"Dates: {trip.start_date.isoformat()} to {trip.end_date.isoformat()} ({days} days)",
    ]
    return "\n".join(lines)
