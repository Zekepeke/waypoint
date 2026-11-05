"""The trip's hotel, as the trip page shows it: the one picked on the page (PUT /trips/{tripId}/hotels/select, stored
in hotelOptions.hotel) or else the suggested one, when the trip shows hotels at all (preferences.suggestHotels). The
page lets a traveler try a different hotel per day, but only the trip's one is saved, so that's the hotel here."""

from __future__ import annotations

from typing import Optional

from app.schemas.hotels import HotelOption
from app.schemas.trips import TripOut
from recommendation_system.domain.place import LatLng
from trip_assistant.context.views import Facts, compact

MAX_OPTIONS = 5


def trip_hotel(trip: TripOut) -> Optional[HotelOption]:
    if trip.preferences.suggest_hotels is False or trip.hotel_options is None:
        return None
    return trip.hotel_options.hotel


def hotel_stay_usd(trip: TripOut) -> float:
    """The trip's hotel for the whole stay, as the trip page's budget tracker adds it to the plan's estimate: only on
    a single-destination trip (a trip that sleeps in several places is priced per stay there, which isn't saved)."""
    hotel = trip_hotel(trip)
    single = trip.trip_type == "destination" and len(trip.stops) <= 1 and not trip.additional_stops
    return float(hotel.total_price_usd) if hotel is not None and single and hotel.total_price_usd > 0 else 0.0


def hotel_point(hotel: HotelOption) -> Optional[LatLng]:
    return LatLng(hotel.location.latitude, hotel.location.longitude) if hotel.location else None


def hotel_line(trip: TripOut) -> Optional[str]:
    """The hotel in a line for the prompt's Trip section, or None when the trip has none saved."""
    hotel = trip_hotel(trip)
    if hotel is None:
        return None
    where = hotel.location.address or hotel.location.city if hotel.location else None
    return f"{hotel.name}" + (f", {where}" if where else "")


def _option(hotel: HotelOption) -> Facts:
    return compact({
        "name": hotel.name,
        "tier": hotel.tier,
        "price_per_night_usd": round(hotel.price_per_night_usd),
        "stars": hotel.star_rating,
        "review_score": hotel.review_score,
    })


def hotel_view(trip: TripOut) -> Facts:
    """The hotel's details and the other options the trip page offers, for get_hotel."""
    hotel = trip_hotel(trip)
    if hotel is None:
        if trip.preferences.suggest_hotels is False:
            return {"found": False, "note": "This trip doesn't show hotels: they're turned off in its settings."}
        return {"found": False, "note": "No hotel is saved on this trip; the trip page suggests and picks one."}
    options = trip.hotel_options
    assert options is not None
    location = hotel.location
    return compact({
        "found": True,
        "name": hotel.name,
        "type": hotel.property_type,
        "address": location.address if location else None,
        "city": location.city if location else None,
        "km_from_center": round(location.distance_to_center_km, 1)
        if location and location.distance_to_center_km is not None else None,
        "stars": hotel.star_rating,
        "review_score_of_10": hotel.review_score,
        "reviews": hotel.review_count,
        "price_per_night_usd": round(hotel.price_per_night_usd),
        "total_usd": round(hotel.total_price_usd),
        "price_is_estimate": hotel.is_benchmark_price or None,
        "nights": options.nights,
        "check_in": options.check_in_date,
        "check_out": options.check_out_date,
        "amenities": hotel.amenities[:8] or None,
        "booking_url": hotel.booking_url,
        "source": hotel.provider,
        "other_options": [_option(o) for o in options.options if o.id != hotel.id][:MAX_OPTIONS] or None,
        "note": "Hotel prices are for the stay, not counted in the trip's budget figures.",
    })
