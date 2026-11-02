"""Any place by name in the trip's area, not only the ones the planner found: the trip page's must-visit search
(POST /locations/must-visit/search), so the assistant can find what a traveler would search for themselves. A place
it finds on the trip can then be proposed as a must-visit, which plans the itinerary again with it in, as adding a
must-visit on the trip page does."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, Field

from app.errors import PlacesUnavailable
from trip_assistant.changes.models import PlaceRef
from trip_assistant.tools.read.itinerary import _snapshot
from trip_assistant.tools.registry import Tool, ToolContext

MAX_FOUND = 6

NEXT = ("A place marked in_trip_data is already one of the trip's places: use it with the edit tools directly. A "
        "booking (a reservation or ticket at a set time) goes in with propose_plan_change op book and the place_id. "
        "To put any other one on the trip, propose it as a must-visit: propose_trip_change with add_must_visit and "
        "its place_id (applying plans the itinerary again with it in). Places under off_trip are outside this trip "
        "and can't be added; say why.")


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=100, description="A place's name or kind, e.g. 'Musée Picasso'.")


class SearchPlaces(Tool[SearchArgs]):
    name = "search_places"
    description = ("Search for any place by name in the trip's area, including ones the trip's data doesn't have yet "
                   "(the trip page's must-visit search). Use when a place the traveler names isn't one of the trip's.")
    args_model = SearchArgs

    def label(self, args: SearchArgs) -> str:
        return f"Searching for {args.query}"

    async def run(self, args: SearchArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if ctx.search_places is None:
            return {"found": False, "note": "Place search isn't available right now."}
        try:
            on_trip, off_trip = await ctx.search_places(snapshot.trip, args.query)
        except PlacesUnavailable:
            return {"found": False, "note": "Place search isn't available right now; try again in a moment."}
        for place in on_trip:
            ctx.searched[place.place_id] = PlaceRef(place_id=place.place_id, name=place.name)
        known = {r.place_id for r in await ctx.stored_places()}
        if not on_trip and not off_trip:
            return {"found": False, "note": f"Nothing called '{args.query}' turned up."}
        return {
            "found": bool(on_trip),
            "on_trip": [{"place_id": p.place_id, "name": p.name, "address": p.address, "where": p.where,
                         **({"in_trip_data": True} if p.place_id in known else {})}
                        for p in on_trip[:MAX_FOUND]],
            "off_trip": [{"name": p.name, "address": p.address, "why": p.reason} for p in off_trip[:3]],
            "next": NEXT,
        }
