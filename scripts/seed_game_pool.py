"""Seed the photo guessing game's place pool (Firestore gamePlaces) with famous places from open data: Wikipedia
landmarks around ~55 cities worldwide that have a Mapillary 360° street view nearby, with free Commons photos and
their credits, and a summary from each article. Needs MAPILLARY_ACCESS_TOKEN. See backend/app/services/game_pool.py for what is kept and why, and
backend/app/services/game_pool_cities.py for the cities.

    python scripts/seed_game_pool.py --dry-run --out pool.json      # build it, write nothing, keep a copy to review
    python scripts/seed_game_pool.py --from pool.json               # write a reviewed copy
    python scripts/seed_game_pool.py                                # build and write in one go
    python scripts/seed_game_pool.py --cities "Kyoto,Lima"          # just these cities (added to the pool)
    python scripts/seed_game_pool.py --from pool.json --prune       # ... and delete pool places not in the file
    python scripts/seed_game_pool.py --refresh-street-views --out removed.json
                                    # look again for the pool's 360° images; delete places that lost theirs

Writes to the Firestore project in .env, or the emulator when FIRESTORE_EMULATOR_HOST is set. Takes a few minutes for
every city (Wikimedia's and Mapillary's servers are asked a couple of requests at a time). Wikipedia, Wikidata and Commons are free;
cities without a place id in the list cost one place lookup each. Rounds draw by country, which in production needs
the (country, rand) index in firestore.indexes.json: `firebase deploy --only firestore:indexes`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from app.services import game_pool  # noqa: E402
from app.services.game_pool_cities import CITIES, PoolCity  # noqa: E402
from recommendation_system.config import get_recommender_config, get_recommender_settings  # noqa: E402
from recommendation_system.places import OpenDataPlacesClient  # noqa: E402


def pick_cities(names: str) -> list[PoolCity]:
    if not names:
        return CITIES
    wanted = {n.strip().lower() for n in names.split(",") if n.strip()}
    chosen = [c for c in CITIES if c.name.lower() in wanted]
    unknown = wanted - {c.name.lower() for c in chosen}
    if unknown:
        raise SystemExit(f"Not in game_pool_cities.CITIES: {', '.join(sorted(unknown))}")
    return chosen


async def build(args: argparse.Namespace) -> tuple[dict, game_pool.SeedReport]:
    config = get_recommender_config()
    settings = get_recommender_settings()
    agent = settings.wikimedia_user_agent
    if not settings.mapillary_access_token:
        raise SystemExit("The pool needs street views: set MAPILLARY_ACCESS_TOKEN in .env")
    async with httpx.AsyncClient(timeout=20.0) as http:
        async with OpenDataPlacesClient(http=http, owns_http=False, config=config) as client:
            street = game_pool.mapillary_panoramas(http, settings.mapillary_access_token, args.street_view_radius)
            return await game_pool.build_pool(
                pick_cities(args.cities), client, config, game_pool.commons_photos(http, agent),
                game_pool.wiki_summaries(http, agent), street, min_notability=args.min_notability,
                per_city=args.per_city, per_category=args.per_category)


def refresh_street_views(args: argparse.Namespace) -> int:
    """Look again for a 360° image for every place in the pool; update it, or delete the place when it has none.
    No place or city lookups."""
    from app.firebase import get_db

    token = get_recommender_settings().mapillary_access_token
    if not token:
        raise SystemExit("--refresh-street-views needs MAPILLARY_ACCESS_TOKEN in .env")
    db = get_db()
    pool = game_pool.read_pool(db)

    async def find() -> tuple[dict, set]:
        async with httpx.AsyncClient(timeout=20.0) as http:
            return await game_pool.find_street_views(
                pool, game_pool.mapillary_panoramas(http, token, args.street_view_radius))

    found, failed = asyncio.run(find())
    if failed:
        print(f"{len(failed)} lookups failed: those places are left as they are (run this again later)")
    lost = {place_id: pool[place_id] for place_id, image_id in found.items() if not image_id}
    print(f"street view within {args.street_view_radius:.0f} m: {len(found) - len(lost)} of {len(found)} places looked up")
    by_city: dict[str, list[int]] = {}
    for place_id, image_id in found.items():
        tally = by_city.setdefault(pool[place_id].get("city", "?"), [0, 0])
        tally[0] += 1 if image_id else 0
        tally[1] += 1
    for city, (n, total) in sorted(by_city.items(), key=lambda kv: kv[1][0] / kv[1][1]):
        print(f"  {city:<16} {n}/{total}")
    if args.out:
        args.out.write_text(json.dumps(lost, ensure_ascii=False, indent=1, default=str))
        print(f"the {len(lost)} places without one saved to {args.out} (write them back with --from)")
    if args.dry_run:
        return 0
    updated, deleted = game_pool.refresh_street_views(db, found)
    print(f"updated {updated} places, deleted {deleted}")
    return 0


def print_report(docs: dict, report: game_pool.SeedReport) -> None:
    print(f"{len(docs)} places from {sum(1 for n in report.places.values() if n)} cities")
    for city, n in report.places.items():
        print(f"  {city:<16} {n}")
    countries = sorted({d["country"] for d in docs.values()})
    kinds: dict[str, int] = {}
    for d in docs.values():
        kinds[d["category"]] = kinds.get(d["category"], 0) + 1
    print(f"{len(countries)} countries; kinds: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])))
    print(f"with street view: {sum(1 for d in docs.values() if d.get('streetViewImageId'))}")
    if report.left_out:
        print("left out: " + ", ".join(f"{why} {n}" for why, n in report.left_out.most_common()))
    if report.failed_cities:
        print(f"landmark search failed (run these again): {', '.join(report.failed_cities)}")
    if report.unresolved_cities:
        print(f"no verified city id (add place_id in game_pool_cities.py): {', '.join(report.unresolved_cities)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="build the pool and report; write nothing to Firestore")
    parser.add_argument("--out", type=Path, help="also save the built pool here (JSON), to review or write later")
    parser.add_argument("--from", dest="from_file", type=Path, help="write this saved pool instead of building one")
    parser.add_argument("--cities", default="", help="comma-separated city names from the list (default: all)")
    parser.add_argument("--refresh-street-views", action="store_true",
                        help="look again for the pool's 360° images (no other lookups); delete places without one")
    parser.add_argument("--street-view-radius", type=float, default=game_pool.STREET_VIEW_RADIUS_M,
                        help="metres from a place a 360° image may be (default %(default)s)")
    parser.add_argument("--min-notability", type=int, default=game_pool.MIN_NOTABILITY,
                        help="Wikipedia editions a place needs (default %(default)s)")
    parser.add_argument("--per-city", type=int, default=game_pool.PER_CITY, help="places per city (default %(default)s)")
    parser.add_argument("--per-category", type=int, default=game_pool.PER_CATEGORY,
                        help="places of one kind per city (default %(default)s)")
    parser.add_argument("--prune", action="store_true",
                        help="delete pool places not in this pool (their open rounds end; they leave suitcases)")
    args = parser.parse_args()
    if args.refresh_street_views:
        return refresh_street_views(args)

    if args.from_file:
        docs = json.loads(args.from_file.read_text())
        print(f"{len(docs)} places read from {args.from_file}")
    else:
        docs, report = asyncio.run(build(args))
        print_report(docs, report)
        if args.out:
            args.out.write_text(json.dumps(docs, ensure_ascii=False, indent=1))
            print(f"saved to {args.out}")
    if args.dry_run:
        return 0
    if not docs:
        print("Nothing to write.")
        return 1
    if args.prune and args.cities:
        raise SystemExit("--prune with --cities would delete every other city's places; prune with the whole pool")

    from app.firebase import get_db

    written, deleted = game_pool.write_pool(get_db(), docs, prune=args.prune)
    print(f"wrote {written} places to gamePlaces" + (f", deleted {deleted}" if args.prune else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
