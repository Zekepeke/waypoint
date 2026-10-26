"""Domain <-> stored-shape conversion for scored places."""

from __future__ import annotations

from datetime import datetime

from recommendation_system.domain import Candidate, LatLng, Place, ScoredCandidate
from recommendation_system.schemas.common import LatLngOut
from recommendation_system.schemas.recommendation import Recommendation


def to_recommendation(sc: ScoredCandidate, fetched_at: datetime) -> Recommendation:
    c, p = sc.candidate, sc.place
    return Recommendation(
        place_id=p.id, name=p.name, location=LatLngOut(lat=p.location.lat, lng=p.location.lng),
        address=p.address, types=list(p.types), primary_type=p.primary_type, category=c.category,
        rating=p.rating, user_rating_count=p.user_rating_count, price_level=p.price_level, fee=p.fee,
        charge=p.charge, website=p.website,
        phone=p.phone, opening_hours=p.opening_hours, hours_source=p.hours_source, summary=p.summary, business_status=p.business_status, opening_periods=p.opening_periods,
        wikidata=p.wikidata, notability=p.notability, brand=p.brand, country_code=p.country_code, town=p.town,
        includes=list(p.includes), image_url=p.image_url, image_credit=p.image_credit,
        image_credit_url=p.image_credit_url, photo_checked=p.photo_checked, score=sc.score, score_breakdown=sc.breakdown, reasons=sc.reasons, status=sc.status, rank=sc.rank,
        segment=c.segment, stop_index=c.stop_index, leg_index=c.leg_index, along_route_km=c.along_route_km,
        detour_km=c.detour_km, distance_from_center_km=c.distance_from_center_km, area_radius_km=c.area_radius_km,
        bubble_index=c.bubble_index, landmark=c.landmark, local_pick=c.local_pick, must_visit=c.must_visit,
        scheduled_date=sc.scheduled_date, fetched_at=fetched_at,
    )


def candidate_from_recommendation(rec: Recommendation) -> Candidate:
    """Inverse of to_recommendation, for re-planning from a stored pool."""
    place = Place(
        id=rec.place_id, name=rec.name, location=LatLng(rec.location.lat, rec.location.lng),
        types=tuple(rec.types), primary_type=rec.primary_type, rating=rec.rating,
        user_rating_count=rec.user_rating_count, price_level=rec.price_level, fee=rec.fee, charge=rec.charge,
        opening_periods=rec.opening_periods,
        business_status=rec.business_status, website=rec.website, address=rec.address, summary=rec.summary,
        phone=rec.phone, opening_hours=rec.opening_hours, hours_source=rec.hours_source,
        wikidata=rec.wikidata, notability=rec.notability, brand=rec.brand, country_code=rec.country_code,
        town=rec.town, image_url=rec.image_url, includes=tuple(rec.includes), image_credit=rec.image_credit,
        image_credit_url=rec.image_credit_url, photo_checked=rec.photo_checked,
    )
    return Candidate(
        place=place, category=rec.category, segment=rec.segment, stop_index=rec.stop_index, leg_index=rec.leg_index,
        distance_from_center_km=rec.distance_from_center_km, area_radius_km=rec.area_radius_km,
        along_route_km=rec.along_route_km, detour_km=rec.detour_km, bubble_index=rec.bubble_index,
        landmark=rec.landmark, local_pick=rec.local_pick, must_visit=rec.must_visit,
    )
