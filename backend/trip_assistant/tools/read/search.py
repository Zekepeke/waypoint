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
from trip_assistant.context.views import scheduled_at
from trip_assistant.tools.read.itinerary import _plain, _snapshot
from trip_assistant.tools.registry import Tool, ToolContext

MAX_FOUND = 6
MAX_OWN = 3  # the trip's own places listed first
# A trip place whose whole name is in the query ("Forum Building" in "Forum Building Barcelona") is listed too, if its
# name is at least this long: shorter ones ("Bar", "Nuba") are too likely to be part of something else's name.
MIN_NAME_IN_QUERY = 6

NEXT = ("A place marked in_trip_data is already one of the trip's places: use it with the edit tools directly (one "
        "with on_itinerary is already planned then: to change when it is, move or retime it, never add another). A "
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

        def rank(name: str) -> Optional[int]:
            """0: the name asked for; 1: named in the query (the model often adds the city: "Forum Building
            Barcelona"); 2: the query is part of its name; None: not a match."""
            plain = _plain(name)
            if not wanted or not plain:
                return None
            if plain == wanted:
                return 0
            if len(plain) >= MIN_NAME_IN_QUERY and f" {plain} " in f" {wanted} ":
                return 1
            return 2 if wanted in plain else None

        own: dict[str, tuple[int, float, str, Optional[str]]] = {}  # id: (rank, -score, name, address)
        for r in stored:
            if r.category != "lodging" and (k := rank(r.name)) is not None:
                own[r.place_id] = (k, -r.score, r.name, r.address)
        for day in snapshot.days:  # stops on the itinerary, which the stored places may not hold
            for a in day.activities:
                if a.place_id and a.place_id not in own and (k := rank(a.name)) is not None:
                    own[a.place_id] = (k, -(a.score or 0.0), a.name, None)
        own_found = [{"place_id": pid, "name": name, "address": address, "where": "One of the trip's places",
                      "in_trip_data": True, **({"on_itinerary": at} if (at := scheduled_at(snapshot, pid)) else {})}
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
