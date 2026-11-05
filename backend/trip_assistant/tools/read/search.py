"""Any place by name in the trip's area, not only the ones the planner found: the trip page's must-visit search
(POST /locations/must-visit/search), so the assistant can find what a traveler would search for themselves. A place
it finds on the trip can then be proposed as a must-visit, which plans the itinerary again with it in, as adding a
must-visit on the trip page does."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Optional

from pydantic import BaseModel, Field

from app.errors import PlacesUnavailable
from trip_assistant.changes.models import PlaceRef
from trip_assistant.tools.read.itinerary import _plain, _snapshot
from trip_assistant.tools.registry import Tool, ToolContext

MAX_FOUND = 6
MAX_OWN = 3  # the trip's own places listed first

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
        stored = await ctx.stored_places()
        known = {r.place_id for r in stored}
        # The trip's own places of that name come first: the map search may not know them by the trip's id (a
        # Wikidata sight) or may find something else of that name first (an opera house's dance school, 2026-11-04).
        wanted = _plain(args.query)
        own: dict[str, tuple[bool, float, str, Optional[str]]] = {}  # id: (not exact, -score, name, address)
        for r in stored:
            if r.category != "lodging" and wanted and wanted in _plain(r.name):
                own[r.place_id] = (_plain(r.name) != wanted, -r.score, r.name, r.address)
        for day in snapshot.days:  # stops on the itinerary, which the stored places may not hold
            for a in day.activities:
                if a.place_id and a.place_id not in own and wanted and wanted in _plain(a.name):
                    own[a.place_id] = (_plain(a.name) != wanted, -(a.score or 0.0), a.name, None)
        own_found = [{"place_id": pid, "name": name, "address": address, "where": "One of the trip's places",
                      "in_trip_data": True}
                     for pid, (_, _, name, address) in sorted(own.items(), key=lambda kv: kv[1][:2])[:MAX_OWN]]
        on_trip, off_trip = [], []
        if ctx.search_places is not None:
            try:
                on_trip, off_trip = await ctx.search_places(snapshot.trip, args.query)
            except PlacesUnavailable:
                if not own_found:
                    return {"found": False, "note": "Place search isn't available right now; try again in a moment."}
        elif not own_found:
            return {"found": False, "note": "Place search isn't available right now."}
        for place in on_trip:
            ctx.searched[place.place_id] = PlaceRef(place_id=place.place_id, name=place.name)
        if not on_trip and not off_trip and not own_found:
            return {"found": False, "note": f"Nothing called '{args.query}' turned up."}
        listed = {p["place_id"] for p in own_found}
        return {
            "found": bool(on_trip or own_found),
            "on_trip": [*own_found, *({"place_id": p.place_id, "name": p.name, "address": p.address, "where": p.where,
                                       **({"in_trip_data": True} if p.place_id in known else {})}
                                      for p in on_trip if p.place_id not in listed)][:MAX_FOUND],
            "off_trip": [{"name": p.name, "address": p.address, "why": p.reason} for p in off_trip[:3]],
            "next": NEXT,
        }
