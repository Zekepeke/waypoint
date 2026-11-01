from __future__ import annotations

from typing import Optional

from app.schemas.hotels import HotelOption, HotelSearchResponse
from app.services.hotels.service import HotelService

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


__all__ = ["HotelService", "get_hotel_service", "search_destination_hotels"]

