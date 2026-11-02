"""The trip's hotel: the one the trip page shows (picked there, or suggested), with its price and the other options
the page offers. What's near it is places_near with near_hotel."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel

from trip_assistant.context.hotel import hotel_view
from trip_assistant.tools.read.itinerary import _snapshot
from trip_assistant.tools.registry import Tool, ToolContext


class NoArgs(BaseModel):
    pass


class GetHotel(Tool[NoArgs]):
    name = "get_hotel"
    description = ("The trip's hotel as the trip page shows it: name, address, rating, price per night and for the "
                   "stay, check-in and check-out, amenities, and the other options offered.")
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your hotel"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        return hotel_view(_snapshot(ctx).trip)
