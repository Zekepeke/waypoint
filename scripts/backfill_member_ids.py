"""Give every existing trip a memberIds list and turn its viewers into editors (Story 11).

memberIds is every member's uid, owner included, taken from tripMembers, sharedUserIds and the legacy memberUids.
Viewers are no longer a role: their tripMembers entry and members/{uid} doc become "editor".

Safe to run again: a trip that already has the right memberIds and no viewers is left alone and reported as ok.
Uses the Firebase credentials in the repo's .env, so this talks to the project that file points at.

    cd backend && .venv/bin/python ../scripts/backfill_member_ids.py --dry-run   # print what would change
    cd backend && .venv/bin/python ../scripts/backfill_member_ids.py             # write it
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from google.cloud.firestore import Client as FirestoreClient  # noqa: E402
from google.cloud.firestore_v1.field_path import FieldPath  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.firebase import get_db  # noqa: E402
from app.repositories.member_records import MEMBERS  # noqa: E402
from app.repositories.trip_membership import _members_map  # noqa: E402
from app.repositories.trips import TRIPS  # noqa: E402


def plan_changes(data: dict[str, Any]) -> dict[str, Any]:
    """What one trip needs: {"memberIds": [...] or None, "viewers": [uid], "tripMembers": map or None}.

    memberIds is None when the stored list is already right. tripMembers is only set when the trip stores it in
    the old list form and has to be rewritten as a map to change a role."""
    members = _members_map(data)
    wanted = sorted(
        {uid for uid in members if uid}
        | {uid for uid in data.get("sharedUserIds") or [] if uid}
        | {uid for uid in data.get("memberUids") or [] if uid}
    )
    stored = data.get("memberIds")
    viewers = sorted(uid for uid, m in members.items() if uid and m.get("role") == "viewer")
    rewritten = None
    if viewers and isinstance(data.get("tripMembers"), list):
        rewritten = {uid: ({**m, "role": "editor"} if m.get("role") == "viewer" else m) for uid, m in members.items()}
    return {
        "memberIds": wanted if set(stored or []) != set(wanted) or stored is None else None,
        "viewers": viewers,
        "tripMembers": rewritten,
    }


def _describe(trip_id: str, change: dict[str, Any]) -> str:
    parts = []
    if change["memberIds"] is not None:
        parts.append(f"memberIds set to {change['memberIds']}")
    if change["viewers"]:
        parts.append(f"viewers converted to editor: {change['viewers']}")
    return f"{trip_id}: " + "; ".join(parts)


def run(db: FirestoreClient, *, dry_run: bool) -> dict[str, int]:
    counts = {"trips": 0, "changed": 0, "unchanged": 0, "memberIds_set": 0, "viewers_converted": 0, "no_members": 0}
    for snap in db.collection(TRIPS).stream():
        counts["trips"] += 1
        data = snap.to_dict() or {}
        change = plan_changes(data)

        if change["memberIds"] == []:
            counts["no_members"] += 1
            print(f"{snap.id}: WARNING no members found in any field; left as is")

        if change["memberIds"] is None and not change["viewers"]:
            counts["unchanged"] += 1
            continue

        counts["changed"] += 1
        print(("[dry run] " if dry_run else "") + _describe(snap.id, change))
        if change["memberIds"] is not None:
            counts["memberIds_set"] += 1
        counts["viewers_converted"] += len(change["viewers"])
        if dry_run:
            continue

        updates: dict[str, Any] = {}
        if change["memberIds"] is not None:
            updates["memberIds"] = change["memberIds"]
        if change["tripMembers"] is not None:
            updates["tripMembers"] = change["tripMembers"]
        else:
            for uid in change["viewers"]:
                updates[FieldPath("tripMembers", uid, "role").to_api_repr()] = "editor"
        batch = db.batch()
        batch.update(snap.reference, updates)
        for uid in change["viewers"]:
            batch.set(snap.reference.collection(MEMBERS).document(uid), {"role": "editor"}, merge=True)
        batch.commit()
    return counts


def project_id() -> str:
    """FIREBASE_PROJECT_ID, or the project_id inside the credentials file when that variable is empty."""
    settings = get_settings()
    if settings.firebase_project_id:
        return settings.firebase_project_id
    return json.loads(settings.credentials_path.read_text()).get("project_id") or "(unknown)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the changes without writing them")
    args = parser.parse_args()

    print(f"Project: {project_id()}" + ("  (dry run)" if args.dry_run else ""))
    counts = run(get_db(), dry_run=args.dry_run)
    print(", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
