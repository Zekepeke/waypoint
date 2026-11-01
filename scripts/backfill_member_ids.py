"""Give every existing trip a memberIds list, and make sure everyone in it is in tripMembers (Stories 11 and 12).

memberIds is every member's uid, owner included, taken from tripMembers, sharedUserIds and the legacy memberUids.
Viewers are no longer a role: their tripMembers entry and members/{uid} doc become "editor".
Anyone named in sharedUserIds or memberUids but missing from tripMembers (trips shared with named people before
invites existed) is added to tripMembers and members/{uid} as an editor, joined at the trip's createdAt, so
memberIds and tripMembers agree. A trip with no owner at all gets its first memberUids entry as owner instead.

Safe to run again: a trip that already has the right memberIds and no viewers is left alone and reported as ok.
Uses the Firebase credentials in the repo's .env, so this talks to the project that file points at.

    cd backend && .venv/bin/python ../scripts/backfill_member_ids.py --dry-run   # print what would change
    cd backend && .venv/bin/python ../scripts/backfill_member_ids.py             # write it
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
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


def _joined_at(data: dict[str, Any]) -> Any:
    created = data.get("createdAt")
    return created if created is not None else datetime.now(timezone.utc)


def plan_changes(data: dict[str, Any]) -> dict[str, Any]:
    """What one trip needs: {"memberIds": [...] or None, "viewers": [uid], "added": {uid: member}, "tripMembers":
    map or None}.

    memberIds is None when the stored list is already right. `added` is everyone in memberIds but not in
    tripMembers, as the tripMembers entry to write. tripMembers is only set when the trip stores it in the old
    list form and has to be rewritten as a map to change a role or add someone."""
    members = _members_map(data)
    wanted = sorted(
        {uid for uid in members if uid}
        | {uid for uid in data.get("sharedUserIds") or [] if uid}
        | {uid for uid in data.get("memberUids") or [] if uid}
    )
    stored = data.get("memberIds")
    viewers = sorted(uid for uid, m in members.items() if uid and m.get("role") == "viewer")
    missing = [uid for uid in wanted if uid not in members]
    has_owner = any(m.get("role") == "owner" for m in members.values())
    legacy_owners = [uid for uid in data.get("memberUids") or [] if uid in missing]
    joined = _joined_at(data)
    added: dict[str, dict[str, Any]] = {}
    for uid in missing:
        role = "owner" if not has_owner and legacy_owners and uid == legacy_owners[0] else "editor"
        has_owner = has_owner or role == "owner"
        added[uid] = {"userId": uid, "role": role, "joinedAt": joined, "sharingLocation": False,
                      "lastLatitude": None, "lastLongitude": None}
    rewritten = None
    if (viewers or added) and isinstance(data.get("tripMembers"), list):
        rewritten = {uid: ({**m, "role": "editor"} if m.get("role") == "viewer" else m) for uid, m in members.items()}
        rewritten.update(added)
    return {
        "memberIds": wanted if set(stored or []) != set(wanted) or stored is None else None,
        "viewers": viewers,
        "added": added,
        "tripMembers": rewritten,
    }


def _describe(trip_id: str, change: dict[str, Any]) -> str:
    parts = []
    if change["memberIds"] is not None:
        parts.append(f"memberIds set to {change['memberIds']}")
    if change["viewers"]:
        parts.append(f"viewers converted to editor: {change['viewers']}")
    if change["added"]:
        parts.append("added to tripMembers: " + ", ".join(f"{u} ({m['role']})" for u, m in change["added"].items()))
    return f"{trip_id}: " + "; ".join(parts)


def run(db: FirestoreClient, *, dry_run: bool) -> dict[str, int]:
    counts = {"trips": 0, "changed": 0, "unchanged": 0, "memberIds_set": 0, "viewers_converted": 0, "members_added": 0,
              "no_members": 0}
    for snap in db.collection(TRIPS).stream():
        counts["trips"] += 1
        data = snap.to_dict() or {}
        change = plan_changes(data)

        if change["memberIds"] == []:
            counts["no_members"] += 1
            print(f"{snap.id}: WARNING no members found in any field; left as is")

        if not any(m["role"] == "owner" for m in [*_members_map(data).values(), *change["added"].values()]):
            print(f"{snap.id}: WARNING no owner in tripMembers or memberUids; left without one")

        if change["memberIds"] is None and not change["viewers"] and not change["added"]:
            counts["unchanged"] += 1
            continue

        counts["changed"] += 1
        print(("[dry run] " if dry_run else "") + _describe(snap.id, change))
        if change["memberIds"] is not None:
            counts["memberIds_set"] += 1
        counts["viewers_converted"] += len(change["viewers"])
        counts["members_added"] += len(change["added"])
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
            for uid, member in change["added"].items():
                updates[FieldPath("tripMembers", uid).to_api_repr()] = member
        batch = db.batch()
        if updates:
            batch.update(snap.reference, updates)
        for uid in change["viewers"]:
            batch.set(snap.reference.collection(MEMBERS).document(uid), {"role": "editor"}, merge=True)
        for uid, member in change["added"].items():
            batch.set(snap.reference.collection(MEMBERS).document(uid), member)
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
