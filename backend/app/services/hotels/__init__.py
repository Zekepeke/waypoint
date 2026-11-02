from __future__ import annotations

from typing import Optional

from app.schemas.hotels import HotelOption, HotelSearchResponse
from app.services.hotels.service import HotelService
from recommendation_system.domain import LatLng
from recommendation_system.search import ExcludedArea, in_excluded_area

_hotel_service: Optional[HotelService] = None


def get_hotel_service() -> HotelService:
    global _hotel_service
    if _hotel_service is None:
        _hotel_service = HotelService()
    return _hotel_service


async def search_destination_hotels(
    destination: str,
    check_in_date: Optional[str] = None,
    check_out_date: Optional[str] = None,
    adults: int = 1,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    accommodations: Optional[list[str]] = None,
    excluded_accommodations: Optional[list[str]] = None,
) -> HotelSearchResponse:
    service = get_hotel_service()
    return await service.search_hotels(
        destination=destination,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        adults=adults,
        lat=lat,
        lng=lng,
        accommodations=accommodations,
        excluded_accommodations=excluded_accommodations,
    )


def drop_excluded_hotels(resp: HotelSearchResponse, areas: list[ExcludedArea]) -> HotelSearchResponse:
    """The response without hotels inside an excluded area (a copy; the stored and cached ones stay whole).
    A hotel with no known location can't be placed, so it stays."""
    if not areas or not resp.has_hotels:
        return resp

    def allowed(option: HotelOption) -> bool:
        loc = option.location
        return loc is None or not in_excluded_area(LatLng(loc.latitude, loc.longitude), areas)

    options = [o for o in resp.options if allowed(o)]
    tiers = {t: [o for o in getattr(resp, t) if allowed(o)] for t in ("budget_options", "recommended_options", "luxury_options")}
    chosen = resp.hotel if resp.hotel is not None and allowed(resp.hotel) else None
    primary = chosen or (tiers["recommended_options"] or options or [None])[0]
    return resp.model_copy(update={"options": options, "hotel": primary, "has_hotels": bool(options), **tiers})


__all__ = ["HotelService", "drop_excluded_hotels", "get_hotel_service", "search_destination_hotels"]

