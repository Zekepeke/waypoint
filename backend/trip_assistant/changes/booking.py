"""A place the traveler booked that the trip's data doesn't have (a restaurant from a shared reservation, say), made
into a scored place the plan can hold, so it can go on the itinerary at its booked time without planning the trip
again (which a must-visit would).

It joins the trip's places only when the change that books it is applied, as "scheduled" like any visit; until then
it's carried on the change set. Its status before is "below_threshold" (a place the planner found but doesn't offer),
so undoing the booking takes it off the itinerary without making it a suggestion.
"""

from __future__ import annotations

from datetime import datetime, timezone

from recommendation_system.budget.pricing import place_cost
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Place
from recommendation_system.schemas import Recommendation
from recommendation_system.schemas.common import LatLngOut

BOOKED_REASON = "Booked by the traveler"
BOOKED_RANK = 100_000  # after every place the planner ranked


def booked_recommendation(place: Place, config: RecommenderConfig) -> Recommendation:
    category = config.category_of(place.primary_type, place.types)
    cost = place_cost(place, category, config)
    return Recommendation(
        place_id=place.id, name=place.name, location=LatLngOut(lat=place.location.lat, lng=place.location.lng),
        address=place.address, types=list(place.types), primary_type=place.primary_type, category=category,
        fee=place.fee, charge=place.charge, estimated_cost_usd=cost.usd, cost_note=cost.note, website=place.website,
        phone=place.phone, opening_hours=place.opening_hours, hours_source=place.hours_source, summary=place.summary,
        business_status=place.business_status, opening_periods=place.opening_periods, wikidata=place.wikidata,
        notability=place.notability, brand=place.brand, country_code=place.country_code, town=place.town,
        image_url=place.image_url, image_credit=place.image_credit, image_credit_url=place.image_credit_url,
        photo_checked=place.photo_checked, score=0.0, score_breakdown={}, reasons=[BOOKED_REASON],
        status="below_threshold", rank=BOOKED_RANK, segment="stop:0", stop_index=0,
        fetched_at=datetime.now(timezone.utc),
    )
