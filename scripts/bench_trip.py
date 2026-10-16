"""Time trip creation and trip opening end to end through the API, against the real place APIs and Firestore.

Calls the FastAPI app in process (no server; sign-in is replaced by a stand-in profile, so each request skips
the one users/{uid} read a real token costs) in the order the frontend does:

  create        POST /trips (stops checked and resolved, trip saved)
  generate      POST /trips/{id}/generate?includePlan=true (search, plan, weather/photos/details); the planner
                opens with this answer
  refresh       GET /trips/{id}/workspace right after: the planner's background refresh, which waits for the
                plan's save
  reopen        GET /trips/{id}/workspace later: switching back into the trip with nothing cached

Each run creates its trip as a stand-in user and deletes it afterwards. It spends real Geoapify quota (3,000
credits/day shared by the team, roughly 60-100 per city trip): keep runs small.

    cd backend && .venv/bin/python ../scripts/bench_trip.py            # all sample trips
    cd backend && .venv/bin/python ../scripts/bench_trip.py barcelona  # one
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from app import dependencies  # noqa: E402
from app.firebase import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories import trips as trips_repo  # noqa: E402
from app.schemas.users import UserOut  # noqa: E402
from recommendation_system.api import service  # noqa: E402
from recommendation_system.places import OpenDataPlacesClient  # noqa: E402
from recommendation_system.places.http import close_shared_http, shared_http  # noqa: E402

# name -> (trip type, stop names, days, styles)
TRIPS: dict[str, tuple[str, list[str], int, list[str]]] = {
    "barcelona": ("destination", ["Barcelona"], 4, ["museums", "food", "sightseeing"]),
    "chicago": ("destination", ["Chicago"], 3, ["food", "nightlife", "sightseeing"]),
    "roadtrip": ("road_trip", ["Chicago", "Nashville"], 4, ["nature", "food", "sightseeing"]),
}

BENCH_USER = UserOut(uid="bench-user", username="bench", email="bench@waypoint.local", auth_provider="password",
                     photo_url=None, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


async def pick_stop(client: OpenDataPlacesClient, name: str) -> dict[str, str]:
    """The stop as the create form sends it: the first autocomplete option."""
    options = await client.autocomplete(name)
    if not options:
        raise SystemExit(f"No autocomplete option for {name!r}")
    return {"placeId": options[0].place_id, "name": options[0].name, "description": options[0].description}


def trip_payload(name: str, stops: list[dict[str, str]]) -> dict[str, Any]:
    trip_type, _, days, styles = TRIPS[name]
    # A week out: inside the 14-day forecast window, so real forecasts are fetched as for most trips.
    start = date.today() + timedelta(days=7)
    body: dict[str, Any] = {
        "name": f"bench {name}", "tripType": trip_type, "startDate": start.isoformat(),
        "endDate": (start + timedelta(days=days - 1)).isoformat(), "stops": stops,
        "preferences": {"budget": 400 * days, "pace": "moderate", "styles": styles},
    }
    if trip_type == "destination":
        body.update(primaryDestination=stops[0]["name"], primaryDestinationPlaceId=stops[0]["placeId"])
    else:
        body.update(startingCity=stops[0]["description"], startingCityPlaceId=stops[0]["placeId"],
                    endingCity=stops[-1]["description"], endingCityPlaceId=stops[-1]["placeId"])
    return body


async def run_trip(api: httpx.AsyncClient, name: str) -> dict[str, float]:
    async with OpenDataPlacesClient(http=shared_http(), owns_http=False) as client:
        stops = [await pick_stop(client, s) for s in TRIPS[name][1]]  # untimed: the form did this already
    times: dict[str, float] = {}

    async def timed(label: str, method: str, url: str, **kwargs: Any) -> httpx.Response:
        start = time.perf_counter()
        res = await api.request(method, url, **kwargs)
        times[label] = time.perf_counter() - start
        if res.status_code >= 400:
            raise SystemExit(f"{method} {url} -> {res.status_code}: {res.text[:300]}")
        return res

    created = await timed("create", "POST", "/trips", json=trip_payload(name, stops))
    trip_id = created.json()["id"]
    try:
        generated = await timed("generate", "POST", f"/trips/{trip_id}/generate?includePlan=true")
        times["create + generate"] = times["create"] + times["generate"]
        for part in generated.headers.get("server-timing", "").split(","):
            if ";dur=" in part:
                phase, ms = part.strip().split(";dur=")
                times[f"  generate/{phase}"] = float(ms) / 1000
        plan = generated.json()["plan"]
        print(f"  plan: {len(plan['days'])} days, {sum(len(d['activities']) for d in plan['days'])} visits, "
              f"{len(plan['suggestions'])} suggestions, status {plan['status']}")
        await timed("refresh (waits for save)", "GET", f"/trips/{trip_id}/workspace")
        await timed("reopen", "GET", f"/trips/{trip_id}/workspace")
    finally:
        await service.wait_for_pending_save(trip_id)
        await asyncio.to_thread(trips_repo.delete_trip, get_db(), trip_id)
    return times


async def main(names: list[str]) -> None:
    app.dependency_overrides[dependencies.require_profile] = lambda: BENCH_USER
    app.dependency_overrides[dependencies.optional_profile] = lambda: BENCH_USER
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://bench", timeout=120) as api:
            for name in names:
                print(f"\n{name}")
                for label, seconds in (await run_trip(api, name)).items():
                    print(f"  {label:<28} {seconds:6.2f} s")
    finally:
        await service.flush_pending_saves()
        await close_shared_http()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="  [%(name)s] %(message)s")
    logging.getLogger("recommendation_system.api.service").setLevel(logging.INFO)
    asyncio.run(main(sys.argv[1:] or list(TRIPS)))
