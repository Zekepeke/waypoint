"""Build Browse Trips' index and the trip previews from the trips there are now (backend/app/services/browse_index.py).

From then on they're kept up to date as trips change; this fills them the first time (and can be run again any
time, e.g. after the card or preview format changes). Every public trip gets a preview; every listed one (public and
shared on the homepage) a card in the index. Trips that aren't public are left out.

Costs one read per public trip plus its plan (its days and places) for the preview, and one write per card and
preview. Uses the Firebase credentials in the repo's .env, so this talks to the project that file points at.

    cd backend && .venv/bin/python ../scripts/build_browse_index.py --dry-run    # print what it would write
    cd backend && .venv/bin/python ../scripts/build_browse_index.py              # write it
    cd backend && .venv/bin/python ../scripts/build_browse_index.py --index-only # just the cards (no previews)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from google.cloud.firestore import Client as FirestoreClient  # noqa: E402
from google.cloud.firestore_v1.base_query import FieldFilter  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.firebase import get_db  # noqa: E402
from app.repositories.trips import TRIPS  # noqa: E402
from app.schemas.trips import TripOut  # noqa: E402
from app.services import browse_index  # noqa: E402


def run(db: FirestoreClient, *, dry_run: bool, previews: bool) -> dict[str, int]:
    counts = {"cards": 0, "previews": 0, "failed": 0}
    for snap in db.collection(TRIPS).where(filter=FieldFilter("isPublic", "==", True)).stream():
        try:
            trip = TripOut.model_validate({**(snap.to_dict() or {}), "id": snap.id})
        except Exception as exc:  # one trip that can't be read doesn't stop the rest
            print(f"{snap.id}: FAILED reading it: {exc!r}")
            counts["failed"] += 1
            continue
        listed = browse_index.is_listed(trip)
        print(("[dry run] " if dry_run else "") + f"{trip.id} {trip.name!r}: "
              + ("card + preview" if listed and previews else "card" if listed else "preview" if previews else "-"))
        if dry_run:
            counts["cards"] += int(listed)
            counts["previews"] += int(previews)
            continue
        try:
            cost = None
            if previews:  # first: its plan's costs give the card its price
                preview = browse_index.store_preview(db, trip)
                cost = browse_index.trip_cost(((preview.get("workspace") or {}).get("plan") or {}).get("budget"))
                counts["previews"] += 1
            if listed:
                if cost is None:  # --index-only, or a plan without costs: keep the price the card has
                    cost = (browse_index.read_entry(db, trip.id) or {}).get("costUsd")
                browse_index.put_entry(db, trip, cost)
                counts["cards"] += 1
        except Exception as exc:
            print(f"{trip.id}: FAILED: {exc!r}")
            counts["failed"] += 1
    return counts


def project_id() -> str:
    """FIREBASE_PROJECT_ID, or the project_id inside the credentials file when that variable is empty."""
    settings = get_settings()
    if settings.firebase_project_id:
        return settings.firebase_project_id
    return json.loads(settings.credentials_path.read_text()).get("project_id") or "(unknown)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be written without writing it")
    parser.add_argument("--index-only", action="store_true", help="only the Browse Trips cards, no previews")
    args = parser.parse_args()

    print(f"Project: {project_id()}" + ("  (dry run)" if args.dry_run else ""))
    counts = run(get_db(), dry_run=args.dry_run, previews=not args.index_only)
    print(", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
