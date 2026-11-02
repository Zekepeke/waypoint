"""Rebuild the stored list of places worth a trip of their own (cities, national parks, World Heritage Sites, famous
attractions), used to pick where a round trip comes home through.

Scans Wikidata for the United States with a few country-wide queries (3, politely spaced, a few minutes in all), then
writes the answer to the copy kept in the repository, and with --firestore to the one Firestore document the API
reads (datasets/destinations_us: one write; the API then reads it about once a day per process).

    python scripts/refresh_destinations.py                  # scan and write backend/recommendation_system/data/destinations_us.json
    python scripts/refresh_destinations.py --firestore      # ... and store it in Firestore too
    python scripts/refresh_destinations.py --no-file --firestore

City populations and fame change slowly: running it every month or two is plenty. See places/destinations.py.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from recommendation_system.config import get_recommender_config, get_recommender_settings  # noqa: E402
from recommendation_system.places.destinations import (  # noqa: E402
    BUNDLED,
    COLLECTION,
    DOCUMENT,
    scan_united_states,
)

import json  # noqa: E402


async def scan(config):
    async with httpx.AsyncClient() as http:
        return await scan_united_states(http, get_recommender_settings().wikimedia_user_agent, config)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--firestore", action="store_true", help=f"also store it in Firestore ({COLLECTION}/{DOCUMENT})")
    parser.add_argument("--no-file", action="store_true", help="don't write the copy in the repository")
    parser.add_argument("--out", type=Path, default=BUNDLED, help="where the repository copy goes")
    args = parser.parse_args()

    config = get_recommender_config()
    print("Scanning Wikidata for the United States...")
    dataset = asyncio.run(scan(config))
    kinds = collections.Counter(p.primary_type for p in dataset.places)
    print(f"{len(dataset.places)} places: " + ", ".join(f"{n} {k}" for k, n in kinds.most_common()))
    for place in dataset.places[:10]:
        print(f"  {place.name} ({place.primary_type}, {place.notability} editions)")

    if not args.no_file:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(dataset.to_dict(), separators=(",", ":"), ensure_ascii=False) + "\n",
                            encoding="utf-8")
        print(f"Wrote {args.out} ({args.out.stat().st_size / 1024:.0f} KB)")
    if args.firestore:
        from app.firebase import get_db

        document = dataset.to_firestore()
        get_db().collection(COLLECTION).document(DOCUMENT).set(document)
        print(f"Stored {COLLECTION}/{DOCUMENT} in Firestore: 1 write, {len(document['payload']) / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
