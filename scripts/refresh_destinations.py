"""Rebuild the stored list of places worth a trip of their own, worldwide: cities by size, smaller places known for
tourism, national parks, World Heritage Sites and famous attractions, each rated (tier, score, reason, how far it
reaches). Used for suggested places to add, a round trip's way home and the cities a road trip adds on the way.

Scans Wikidata with a few worldwide queries on QLever and reads the English Wikivoyage guides' lengths (free, no keys;
about ten minutes, spaced out as the services ask), then writes the copy kept in the repository, and with --firestore
the documents the API reads (datasets/destinations and its parts: a few writes; the API then reads them about once a
day per process). See places/destination_scan.py and places/destination_rules.py.

    python scripts/refresh_destinations.py                  # scan and write backend/recommendation_system/data/destinations.json.gz
    python scripts/refresh_destinations.py --firestore      # ... and store it in Firestore too
    python scripts/refresh_destinations.py --no-file --firestore

City populations and fame change slowly: running it every month or two is plenty.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import gzip
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from recommendation_system.config import get_recommender_config, get_recommender_settings  # noqa: E402
from recommendation_system.places.destination_scan import (  # noqa: E402
    find_world,
    found_from_json,
    found_to_json,
    rate_found,
)
from recommendation_system.places.destinations import (  # noqa: E402
    BUNDLED,
    COLLECTION,
    DOCUMENT,
    PART_DOCUMENT,
)


async def find(config):
    async with httpx.AsyncClient() as http:
        return await find_world(http, get_recommender_settings().wikimedia_user_agent, config)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--firestore", action="store_true", help=f"also store it in Firestore ({COLLECTION}/{DOCUMENT})")
    parser.add_argument("--no-file", action="store_true", help="don't write the copy in the repository")
    parser.add_argument("--out", type=Path, default=BUNDLED, help="where the repository copy goes")
    parser.add_argument("--found", type=Path,
                        help="keep everything the scan found here (gzipped JSON), before rating; if the file exists, "
                             "rate it again instead of scanning (to tune the rules in config `destinations`)")
    args = parser.parse_args()

    config = get_recommender_config()
    if args.found and args.found.exists():
        print(f"Rating what {args.found} holds again...")
        found = found_from_json(json.loads(gzip.decompress(args.found.read_bytes())))
    else:
        print("Scanning Wikidata and Wikivoyage worldwide...")
        found = asyncio.run(find(config))
        if args.found:
            args.found.write_bytes(gzip.compress(json.dumps(found_to_json(found)).encode("utf-8")))
            print(f"Kept {len(found)} places found in {args.found}")
    dataset = rate_found(found, config)
    tiers = collections.Counter(p.tier for p in dataset.places)
    print(f"{len(dataset.places)} places: " + ", ".join(f"{n} {t}" for t, n in tiers.most_common()))
    for place in dataset.places[:10]:
        print(f"  {place.name} ({place.tier}, score {place.worth_score}, {place.worth_reason})")

    if not args.no_file:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(dataset.to_bytes())
        print(f"Wrote {args.out} ({args.out.stat().st_size / 1024:.0f} KB)")
    if args.firestore:
        from app.firebase import get_db

        index, parts = dataset.to_firestore()
        collection = get_db().collection(COLLECTION)
        for part in parts:  # the parts first, so a reader never finds an index pointing at parts not yet written
            collection.document(PART_DOCUMENT.format(part["index"])).set(part)
        collection.document(DOCUMENT).set(index)
        print(f"Stored {COLLECTION}/{DOCUMENT} in Firestore: {len(parts) + 1} writes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
