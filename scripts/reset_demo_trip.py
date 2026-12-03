#!/usr/bin/env python3
"""Put the Sprint 3 demo trip back to how it was before a demo or rehearsal: its original name, no pinned items, and
its days and places' statuses exactly as saved (docs/sprint3-demo-script.md).

    cd backend && .venv/bin/python ../scripts/reset_demo_trip.py TRIP_ID --save      # once, right after setting it up
    cd backend && .venv/bin/python ../scripts/reset_demo_trip.py TRIP_ID             # before the demo, after each rehearsal
    cd backend && .venv/bin/python ../scripts/reset_demo_trip.py TRIP_ID --clear-chat   # also delete its conversations

--save keeps the trip as it is now in scripts/.demo-trip-baseline-TRIP_ID.json (git ignores it). A reset is one edit
like any other (one transaction, the trip's version bumped), so a trip page left open picks it up. --clear-chat also
deletes the trip's assistant conversations and proposals, so the chat starts empty. Nothing else is touched: members,
dates, settings, the hotel and the flight stay as they are.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)  # settings and the recommender's config are found from here

from app.firebase import get_db  # noqa: E402
from app.repositories import trip_versions as versions  # noqa: E402
from app.repositories.trips import TRIPS  # noqa: E402
from recommendation_system.schemas import Day  # noqa: E402
from recommendation_system.storage import repository as plan_repo  # noqa: E402

HERE = Path(__file__).resolve().parent


def baseline_path(trip_id: str) -> Path:
    return HERE / f".demo-trip-baseline-{trip_id}.json"


def save(trip_id: str) -> None:
    db = get_db()
    trip = db.collection(TRIPS).document(trip_id).get().to_dict()
    if not trip:
        sys.exit(f"No trip {trip_id} in project {db.project}.")
    days = [d.model_dump(by_alias=True, mode="json") for d in plan_repo.load_days(db, trip_id)]
    statuses = {r.place_id: [r.status, r.scheduled_date.isoformat() if r.scheduled_date else None]
                for r in plan_repo.load_recommendations(db, trip_id)}
    if trip.get("pinnedItems"):
        print(f"Note: the trip has {len(trip['pinnedItems'])} pinned item(s) now; a reset removes them anyway.")
    baseline_path(trip_id).write_text(json.dumps({"name": trip.get("name"), "days": days, "statuses": statuses}))
    print(f"Saved '{trip.get('name')}': {len(days)} days, {len(statuses)} places -> {baseline_path(trip_id).name}")


def _clear_chat(db: Any, trip_id: str) -> int:
    trip_ref = db.collection(TRIPS).document(trip_id)
    deleted = 0
    for name in ("conversations", "assistantChanges"):
        for doc in trip_ref.collection(name).stream():
            db.recursive_delete(doc.reference)
            deleted += 1
    return deleted


def reset(trip_id: str, clear_chat: bool) -> None:
    path = baseline_path(trip_id)
    if not path.exists():
        sys.exit(f"No saved baseline for {trip_id}: run with --save first, while the trip is as it should be.")
    baseline = json.loads(path.read_text())
    db = get_db()
    trip_ref = db.collection(TRIPS).document(trip_id)
    data = trip_ref.get().to_dict()
    if not data:
        sys.exit(f"No trip {trip_id} in project {db.project}.")
    saved_days = [Day.model_validate(d) for d in baseline["days"]]
    saved_dates = {d.date for d in saved_days}
    statuses: dict[str, list[Any]] = baseline["statuses"]
    report: dict[str, int] = {}

    def apply(transaction: Any, ref: Any, current: dict[str, Any]) -> dict[str, Any]:
        # Every read before any write: the days there are now, then the places whose status differs.
        now_days = plan_repo.load_days(db, trip_id, transaction)
        recs = plan_repo.load_recommendations_by_id(db, trip_id, statuses.keys(), transaction)
        moved = [r.model_copy(update={"status": statuses[r.place_id][0],
                                      "scheduled_date": date.fromisoformat(statuses[r.place_id][1])
                                      if statuses[r.place_id][1] else None})
                 for r in recs if [r.status, r.scheduled_date.isoformat() if r.scheduled_date else None]
                 != statuses[r.place_id]]
        days_ref = ref.collection(plan_repo.DAYS)
        for day in saved_days:
            transaction.set(days_ref.document(day.date.isoformat()), day.model_dump(by_alias=True, mode="json"))
        for day in now_days:
            if day.date not in saved_dates:
                transaction.delete(days_ref.document(day.date.isoformat()))
        plan_repo.queue_recommendations(db, transaction, trip_id, moved)
        report.update(days=len(saved_days), statuses=len(moved), pins=len(current.get("pinnedItems") or []))
        return {"name": baseline["name"], "pinnedItems": []}

    owner = next((uid for uid, m in (data.get("tripMembers") or {}).items() if m.get("role") == "owner"), None)
    version = versions.mutate_trip(db, trip_id, None, owner, apply, label="Reset for the demo")
    print(f"Reset '{baseline['name']}' (project {db.project}) to version {version}: {report['days']} days written, "
          f"{report['statuses']} place statuses put back, {report['pins']} pinned item(s) removed.")
    if clear_chat:
        print(f"Deleted {_clear_chat(db, trip_id)} conversations and proposals.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trip_id")
    parser.add_argument("--save", action="store_true", help="keep the trip as it is now as the state to reset to")
    parser.add_argument("--clear-chat", action="store_true", help="also delete the trip's assistant conversations")
    args = parser.parse_args()
    if args.save:
        save(args.trip_id)
    else:
        reset(args.trip_id, args.clear_chat)


if __name__ == "__main__":
    main()
