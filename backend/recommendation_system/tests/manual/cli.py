"""Interactive terminal runner for the recommender. Run from backend/:

    python -m recommendation_system.tests.manual.cli            # real open-data APIs (GEOAPIF_API_KEY, MAPBOX_API_KEY from .env)
    python -m recommendation_system.tests.manual.cli --barcelona    # ready-made Barcelona trip, no prompts
    python -m recommendation_system.tests.manual.cli --destination "Kyoto" --days 3 --styles museums,food
    python -m recommendation_system.tests.manual.cli --road-trip "Denver" "Moab" "Salt Lake City" --days 5
    python -m recommendation_system.tests.manual.cli --spec trip.json --json out.json
    python -m recommendation_system.tests.manual.cli --save my-test-trip   # also write to Firestore

This is the ONLY path that calls the real APIs; pytest never does. Stops are picked the way
the app will pick them: type part of a name, choose from verified cities/regions/parks.
Every prompt has a default in [brackets], so you can hit Enter through it. Add `--save-spec trip.json` to keep
your answers and replay them later with `--spec trip.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from app.errors import DomainError
from recommendation_system import engine
from recommendation_system.config import RecommenderConfig, load_config
from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.schemas import GenerateRequest

ClientFactory = Callable[[], Any]  # returns an `async with`-able PlacesClient

# The --barcelona and --dallas-durango trips. Stops are names, not place IDs: they're run through the
# same verified location search as typed input, taking the top match, so this tests the picker too.
# Dates are relative so they never go stale.
PRESETS: dict[str, dict[str, Any]] = {
    "barcelona": {
        "tripType": "destination",
        "stops": ["Barcelona"],
        "startInDays": 30,
        "days": 4,
        "preferences": {"styles": ["sightseeing", "landmarks", "museums", "art", "history", "food"],
                        "pace": "moderate"},
    },
    "dallas-durango": {
        "tripType": "road_trip",
        "stops": ["Dallas, TX", "Durango, CO"],
        "startInDays": 30,
        "days": 3,
        "preferences": {"styles": ["nature", "sightseeing", "food"], "stopFrequency": "some"},
    },
}


def ask(prompt: str, default: str = "") -> str:
    shown = f" [{default}]" if default else ""
    answer = input(f"{prompt}{shown}: ").strip()
    return answer or default


def ask_date(prompt: str, default: date, earliest: Optional[date] = None) -> date:
    while True:
        raw = ask(f"{prompt} (YYYY-MM-DD)", default.isoformat())
        try:
            value = date.fromisoformat(raw)
        except ValueError:
            print("  Use the format YYYY-MM-DD, e.g. 2026-11-02.")
            continue
        if earliest and value < earliest:
            print(f"  Must be on or after {earliest.isoformat()}.")
            continue
        return value


def ask_list(prompt: str, default: str = "") -> list[str]:
    raw = ask(prompt + " (comma-separated)", default)
    return [x.strip() for x in raw.split(",") if x.strip()]


async def _autocomplete(make_client: ClientFactory, text: str) -> list[Any]:
    async with make_client() as client:
        return await client.autocomplete(text)


def pick_location(label: str, default: str, make_client: ClientFactory) -> Optional[dict[str, str]]:
    """Search as the app will: type a name, pick one of the verified cities/regions/parks.
    Returns the stop as the API takes it ({placeId, name}), or None if left blank with no default."""
    while True:
        text = ask(f"{label} (type to search)", default)
        if not text:
            return None
        if len(text) < 2:
            print("  Type at least 2 characters.")
            continue
        try:
            options = asyncio.run(_autocomplete(make_client, text))
        except DomainError as exc:
            raise SystemExit(f"Location search failed: {type(exc).__name__} (see logs above)") from exc
        if not options:
            print("  No cities, regions or parks match that. Try another spelling.")
            continue
        for i, option in enumerate(options, start=1):
            print(f"    {i}) {option.description}")
        choice = ask("  Pick one (0 = search again)", "1")
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            option = options[int(choice) - 1]
            return {"placeId": option.place_id, "name": option.name}


def prompt_stops(trip_type: str, make_client: ClientFactory) -> list[dict[str, str]]:
    if trip_type == "destination":
        while True:
            picked = pick_location("Destination", "Barcelona", make_client)
            if picked:
                return [picked]
    defaults = ["Dallas", "Grand Canyon", "Yosemite"]
    stops: list[dict[str, str]] = []
    while True:
        n = len(stops) + 1
        label = "Start" if n == 1 else f"Stop {n}" + (" (blank = done)" if n > 2 else "")
        picked = pick_location(label, defaults[n - 1] if n <= len(defaults) else "", make_client)
        if picked:
            stops.append(picked)
        elif n > 2:
            return stops


def flag_preset(args: argparse.Namespace) -> Optional[dict[str, Any]]:
    """A one-off trip from --destination / --road-trip and the options next to them, shaped like PRESETS."""
    if not args.destination and not args.road_trip:
        return None
    preferences: dict[str, Any] = {"pace": args.pace, "stopFrequency": args.stop_frequency}
    if args.styles:
        preferences["styles"] = [s.strip() for s in args.styles.split(",") if s.strip()]
    if args.scenic:
        preferences["routeStyle"] = "scenic"
    if args.off_path is not None:
        preferences["detourKm"] = args.off_path
    return {
        "tripType": "road_trip" if args.road_trip else "destination",
        "stops": args.road_trip or [args.destination],
        "startInDays": args.start_in_days,
        "days": args.days,
        "roundTrip": args.round_trip,
        "preferences": preferences,
    }


def preset_spec(name: str, make_client: ClientFactory, preset: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    preset = preset or PRESETS[name]
    stops = []
    for query in preset["stops"]:
        try:
            options = asyncio.run(_autocomplete(make_client, query))
        except DomainError as exc:
            raise SystemExit(f"Location search failed: {type(exc).__name__} (see logs above)") from exc
        if not options:
            raise SystemExit(f"Preset {name!r}: no verified place matches {query!r}.")
        print(f"  {query!r} -> {options[0].description}")
        stops.append({"placeId": options[0].place_id, "name": options[0].name})
    start = date.today() + timedelta(days=preset["startInDays"])
    return {
        "tripType": preset["tripType"],
        "startDate": start.isoformat(),
        "endDate": (start + timedelta(days=preset["days"] - 1)).isoformat(),
        "stops": stops,
        "roundTrip": preset.get("roundTrip", False),
        "preferences": preset["preferences"],
    }


def prompt_spec(config: RecommenderConfig, make_client: ClientFactory) -> dict[str, Any]:
    print("\n=== Waypoint recommender ===")
    trip_type = "road_trip" if ask("Trip type: 1) destination  2) road trip", "1") == "2" else "destination"
    stops = prompt_stops(trip_type, make_client)
    round_trip = trip_type == "road_trip" and ask("Round trip back to the start? y/n", "n").lower().startswith("y")

    start = ask_date("Start date", date.today() + timedelta(days=30))
    default_days = 4 if trip_type == "destination" else 8
    end = ask_date("End date", start + timedelta(days=default_days - 1), earliest=start)

    style_names = list(config.styles)
    print("Styles: " + "  ".join(f"{i + 1}) {name}" for i, name in enumerate(style_names)))
    default_picks = ",".join(str(style_names.index(s) + 1) for s in config.default_styles)
    picks = ask_list("Pick style numbers", default_picks)
    styles = [style_names[int(p) - 1] for p in picks if p.isdigit() and 0 < int(p) <= len(style_names)]

    paces = {str(i + 1): name for i, name in enumerate(config.pace)}
    pace_menu = "  ".join(f"{k}) {v} ({config.pace[v].activities_per_day}/day)" for k, v in paces.items())
    pace = paces.get(ask(f"Pace: {pace_menu}", "2"), "moderate")
    prefs: dict[str, Any] = {"styles": styles, "pace": pace}
    if trip_type == "road_trip":
        drive = ask("Max driving hours per day (blank = default)", "")
        prefs["maxDriveHoursPerDay"] = float(drive) if drive else None
        every = config.road_trip.stop_every_min
        menu = "  ".join(f"{i + 1}) {name} (every ~{every[name] / 60:g}h)" for i, name in enumerate(every))
        choice = ask(f"How often to stop on the road: {menu}", "2")
        prefs["stopFrequency"] = list(every)[int(choice) - 1] if choice.isdigit() and 0 < int(choice) <= len(every) else "some"
        detour = ask(f"How far off the route a stop may be, km (blank = {config.off_path.road_trip.default_km:g})", "")
        prefs["detourKm"] = float(detour) if detour else None
        scenic = ask("Route: 1) fastest  2) scenic (up to ~30% longer, more to see)", "1")
        prefs["routeStyle"] = "scenic" if scenic == "2" else "fastest"
    else:
        around = config.off_path.destination
        reach = ask(f"How far outside the destination to go, km ({around.min_km:g}-{around.max_km:g}, "
                    f"blank = {around.default_km:g})", "")
        prefs["detourKm"] = float(reach) if reach else None
    return {
        "tripType": trip_type,
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "stops": stops,
        "roundTrip": round_trip,
        "preferences": {k: v for k, v in prefs.items() if v is not None},
    }


def print_result(result: engine.GenerationResult, elapsed: float, top: int) -> None:
    print(f"\n--- {result.places_requests} API requests, {elapsed:.2f}s ---")
    for warning in result.warnings:
        print(f"! {warning}")

    print("\nStops:")
    for s in result.stops:
        print(f"  {s.index}. {s.name:<28} {s.days} day(s)  {s.bubbles} bubbles over {s.radius_km} km  "
              f"pull {s.attractiveness}")
    for leg in result.legs:
        print(f"  leg {leg.index}: {leg.from_stop} -> {leg.to_stop}  {leg.distance_km} km  "
              f"{leg.duration_min / 60:.1f} h drive  {leg.transit_days} transit day(s)")

    c = result.counts
    print(f"\nCandidates: {c.total} total | {c.scheduled} scheduled | {c.suggested} suggested | "
          f"{c.below_threshold} below threshold")
    print(f"\nTop {top} by score:")
    print(f"  {'#':>3} {'score':>5}  {'status':<15} {'category':<14} {'segment':<7} name")
    for r in result.recommendations[:top]:
        b = r.score_breakdown
        print(f"  {r.rank:>3} {r.score:>5.2f}  {r.status:<15} {r.category:<14} {r.segment:<7} {r.name}")
        parts = " ".join(f"{k} {v:.2f}" for k, v in b.items())  # meal spots have their own components
        print(f"        {parts} | {'; '.join(r.reasons)}")

    print("\nItinerary:")
    by_id = {r.place_id: r for r in result.recommendations}
    for d in result.days:
        drive = f"  ({d.drive_minutes // 60}h{d.drive_minutes % 60:02d} driving)" if d.drive_minutes else ""
        print(f"\n  {d.date:%a %b %d}  [{d.kind}] {d.stop_name}{drive}")
        if d.route_from_km is not None and d.route_to_km is not None:
            night = f", overnight in {d.overnight}" if d.overnight else ""
            print(f"    road: km {d.route_from_km:.0f} -> {d.route_to_km:.0f}{night}")
        if d.pillar_name and d.section:
            scheduled = any(a.place_id == d.pillar_place_id for a in d.activities)
            bubbles = ", ".join(map(str, d.section.bubbles)) or "-"
            print(f"    pillar: {d.pillar_name}{'' if scheduled else '  (did not fit the day)'}")
            print(f"    section: {d.section.places} places, bubbles [{bubbles}], reach {d.section.reach_km} km")
        for a in d.activities:
            travel = f"  +{a.travel_minutes_from_previous}m travel" if a.travel_minutes_from_previous else ""
            score = f"  {a.score:.2f}" if a.score is not None else ""
            mark = ("📌 PINNED " if a.source == "pinned" else "★ " if a.place_id and a.place_id == d.pillar_place_id
                    else ("🍽 " if a.is_meal else ""))
            rec = by_id.get(a.place_id) if a.place_id else None
            where = ""
            if rec is not None and rec.segment == "route":
                where = f"  [km {rec.along_route_km:.0f}, {rec.detour_km:.0f} km off the road]"
            elif rec is not None and (rec.segment in ("start", "end")
                                      or (rec.segment.startswith("stop:") and d.kind == "transit")):
                where = f"  [in {rec.segment}]"
            print(f"    {a.start_time}-{a.end_time}  {mark}{a.name} ({a.category}){score}{travel}{where}")


def parse_pins(pins: list[str], spec: dict[str, Any]) -> list[Any]:
    """--pin "DAY|HH:MM-HH:MM|Title|Venue|lat,lng" (DAY counts from 1) as the planner's fixed blocks."""
    from datetime import date, timedelta

    from recommendation_system.domain import LatLng
    from recommendation_system.scheduling.pinned import FixedBlock, minutes

    start = date.fromisoformat(spec["startDate"])
    blocks = []
    for i, pin in enumerate(pins):
        day, times, title, venue, where = (part.strip() for part in pin.split("|"))
        begin, end = times.split("-")
        lat, lng = (float(x) for x in where.split(","))
        blocks.append(FixedBlock(pinned_id=f"pin{i + 1}", title=title, day=start + timedelta(days=int(day) - 1),
                                 start=minutes(begin), end=minutes(end), location=LatLng(lat, lng), venue_name=venue))
    return blocks


async def run(spec: dict[str, Any], client: PlacesClient, config: RecommenderConfig,
              pinned: Optional[list[Any]] = None) -> tuple[engine.GenerationResult, float]:
    """Plan as the app does: stay days plan around pinned items, travel days get theirs put in after (service)."""
    from recommendation_system.api.service import _with_pinned

    request = GenerateRequest.model_validate(spec)
    started = time.perf_counter()
    result = await engine.generate(request, client, config, pinned=pinned or ())
    _with_pinned(result, pinned or [], config)
    return result, time.perf_counter() - started


def save(trip_id: str, spec: dict[str, Any], config: RecommenderConfig) -> None:
    """Runs the real service path (search reuse + Firestore writes) under trips/{trip_id}."""
    from app.firebase import get_db
    from recommendation_system.api import service

    async def go() -> None:
        client: PlacesClient
        async with OpenDataPlacesClient(config=config) as client:
            response = await service.generate_for_trip(get_db(), trip_id, GenerateRequest.model_validate(spec), client, config)
        print(f"\nSaved to trips/{trip_id} (reused search pool: {response.reused_search_pool}, "
              f"{response.places_requests} API requests).")

    asyncio.run(go())


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Waypoint recommender from the terminal.")
    parser.add_argument("--spec", type=Path, help="JSON request body to run instead of prompting")
    parser.add_argument("--barcelona", action="store_const", const="barcelona", dest="preset",
                        help="run a ready-made Barcelona trip (4 days, sightseeing/culture/food, moderate) "
                             "instead of prompting")
    parser.add_argument("--dallas-durango", action="store_const", const="dallas-durango", dest="preset",
                        help="run a ready-made 3-day road trip from Dallas to Durango (nature/sightseeing/food, "
                             "a stop every ~2h) instead of prompting")
    trip = parser.add_argument_group("one-off trip (instead of a preset or the prompts)")
    trip.add_argument("--destination", help="a destination trip to this place (top verified match)")
    trip.add_argument("--road-trip", nargs="+", metavar="STOP", help="a road trip through these places, in order")
    trip.add_argument("--days", type=int, default=3)
    trip.add_argument("--styles", help="comma-separated styles from defaults.yaml (default: the config's defaults)")
    trip.add_argument("--pace", choices=["relaxed", "moderate", "packed"], default="moderate")
    trip.add_argument("--stop-frequency", choices=["few", "some", "many"], default="some")
    trip.add_argument("--round-trip", action="store_true")
    trip.add_argument("--scenic", action="store_true", help="road trip: prefer the route with the most to see")
    trip.add_argument("--off-path", type=float, metavar="KM",
                      help="preferences.detourKm: km off a road trip's route, or outside a destination")
    trip.add_argument("--start-in-days", type=int, default=30)
    parser.add_argument("--config", type=Path, help="alternate tunables YAML (default: defaults.yaml)")
    parser.add_argument("--save-spec", type=Path, help="write the prompted answers to this JSON file for --spec")
    parser.add_argument("--json", type=Path, help="write the full result to this file")
    parser.add_argument("--save", metavar="TRIP_ID", help="also store the result in Firestore under trips/TRIP_ID")
    parser.add_argument("--top", type=int, default=15, help="how many scored candidates to list")
    parser.add_argument("--pin", action="append", default=[], metavar='"DAY|HH:MM-HH:MM|TITLE|VENUE|LAT,LNG"',
                        help="a pinned item (an event at a fixed time) on trip day DAY (1 = the first); repeatable")
    args = parser.parse_args(argv)

    config = load_config(args.config) if args.config else load_config()

    def make_client() -> Any:
        return OpenDataPlacesClient(config=config)

    one_off = flag_preset(args)
    if args.spec:
        spec = json.loads(args.spec.read_text())
    elif one_off is not None:
        print(f"\n=== Waypoint recommender: {' -> '.join(one_off['stops'])} ({one_off['days']} days) ===")
        spec = preset_spec("one-off", make_client, one_off)
    elif args.preset:
        print(f"\n=== Waypoint recommender: {args.preset} preset ===")
        spec = preset_spec(args.preset, make_client)
    else:
        spec = prompt_spec(config, make_client)
    if args.save_spec:
        args.save_spec.write_text(json.dumps(spec, indent=2))

    print("\nCalling the real APIs (Geoapify/OpenStreetMap, Wikipedia/Wikidata, Mapbox)...")

    pinned = parse_pins(args.pin, spec)

    async def go() -> tuple[engine.GenerationResult, float]:
        async with make_client() as client:
            return await run(spec, client, config, pinned)

    try:
        result, elapsed = asyncio.run(go())
    except DomainError as exc:
        print(f"\nFailed: {type(exc).__name__} (see logs above for the upstream response)", file=sys.stderr)
        return 1

    print_result(result, elapsed, args.top)
    if args.json:
        args.json.write_text(json.dumps({
            "request": spec,
            "elapsedS": round(elapsed, 2),
            "stops": [s.model_dump(by_alias=True, mode="json") for s in result.stops],
            "legs": [l.model_dump(by_alias=True, mode="json") for l in result.legs],
            "days": [d.model_dump(by_alias=True, mode="json") for d in result.days],
            "counts": result.counts.model_dump(by_alias=True),
            "recommendations": [r.model_dump(by_alias=True, mode="json") for r in result.recommendations],
            "warnings": result.warnings,
            "pinned": [{"day": b.day.isoformat(), "start": b.start, "end": b.end, "title": b.title,
                        "venue": b.venue_name} for b in pinned],
        }, indent=2))
        print(f"\nWrote {args.json}")
    if args.save:
        save(args.save, spec, config)
    return 0


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())
