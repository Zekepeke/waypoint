"""Delete the per-place recommendation documents of trips whose places are now in the pool.

Trips planned before the pool (recommendation_system/storage/repository.py) kept one document per place at
trips/{tripId}/recommendations/{placeId}. The first full read of such a trip copies its places into
trips/{tripId}/pool/{0..7}, after which the old documents are never read again; they only take up storage. This
removes them, only for trips whose pool exists.

    python scripts/drop_legacy_recommendations.py            # list what would be deleted (reads only)
    python scripts/drop_legacy_recommendations.py --apply    # delete it

Each deleted document counts against Firestore's daily deletes (20,000 on the free tier), ~1,000 per trip: --limit
caps how many trips one run cleans.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.firebase import get_db  # noqa: E402
from recommendation_system.storage.repository import POOL, RECOMMENDATIONS, TRIPS  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="delete (otherwise only list)")
    parser.add_argument("--limit", type=int, default=10, help="at most this many trips per run")
    args = parser.parse_args()

    db = get_db()
    cleaned = 0
    for trip in db.collection(TRIPS).list_documents():
        if cleaned >= args.limit:
            break
        old = trip.collection(RECOMMENDATIONS)
        if not next(iter(old.limit(1).stream()), None):
            continue
        if not next(iter(trip.collection(POOL).limit(1).stream()), None):
            print(f"{trip.id}: not copied into the pool yet (open it once), skipped")
            continue
        if args.apply:
            deleted = db.recursive_delete(old)
            print(f"{trip.id}: deleted {deleted} per-place documents")
        else:
            print(f"{trip.id}: has per-place documents to delete")
        cleaned += 1
    if not args.apply and cleaned:
        print("Run again with --apply to delete them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
