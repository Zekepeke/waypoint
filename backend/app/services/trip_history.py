"""The trip's version history for the trip planner: listing versions, previewing one, restoring one.
Storage and the saving of versions are in repositories/trip_history.py."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import TripNotFound, VersionIsCurrent, VersionNotFound
from app.repositories import trip_history as history
from app.repositories import trip_versions as versions
from app.schemas.trip_history import TripVersionOut, TripVersionPreviewOut, TripVersionsOut


def _current(data: dict[str, Any], content: dict[str, Any], newest_saved: dict[str, Any] | None) -> TripVersionOut:
    edit = history.last_edit(data)
    by = edit.get("by")
    return TripVersionOut(
        version=int(edit["version"]), by=by, by_name=history.member_name(data, by), at=edit.get("at"),
        summary=[edit["label"]] if edit.get("label") else history.summarize(newest_saved, content),
        restored_from=edit.get("restoredFrom"), is_current=True,
    )


def list_versions(db: FirestoreClient, trip_id: str) -> TripVersionsOut:
    """Every version, newest first: the trip as it is now, then the saved ones."""
    # Three independent reads (the trip now, the newest version's content, every version's record), side by side.
    with ThreadPoolExecutor(max_workers=3) as pool:
        now_read = pool.submit(history.current_content, db, trip_id)
        newest_read = pool.submit(history.newest_saved, db, trip_id)
        records_read = pool.submit(history.list_versions, db, trip_id)
        now = now_read.result()
        if now is None:
            raise TripNotFound()
        newest = newest_read.result()
        records = records_read.result()
    data, content = now
    current = _current(data, content, newest)
    saved = [TripVersionOut.model_validate(record) for record in records]
    # A plan being saved has its replaced version kept a moment before its own edit is recorded: it's the trip now.
    saved = [v for v in saved if v.version < current.version]
    if saved and newest is not None and not history.last_edit(data).get("label") and history.same_content(newest, content):
        # The last edit changed nothing a version holds (someone left the trip): the newest saved one is the trip now.
        return TripVersionsOut(versions=[saved[0].model_copy(update={"is_current": True}), *saved[1:]])
    return TripVersionsOut(versions=[current, *saved])


def preview_version(db: FirestoreClient, trip_id: str, version: int) -> TripVersionPreviewOut:
    """An earlier version as it differs from the trip now. Reads only; the trip doesn't change."""
    # The trip now and the version asked for, read side by side.
    with ThreadPoolExecutor(max_workers=2) as pool:
        now_read = pool.submit(history.current_content, db, trip_id)
        version_read = pool.submit(history.load_version, db, trip_id, version)
        now = now_read.result()
        if now is None:
            raise TripNotFound()
        data, content = now
        if version >= int(history.last_edit(data)["version"]):
            raise VersionIsCurrent()
        found = version_read.result()
    if found is None:
        raise VersionNotFound()
    record, then = found
    return TripVersionPreviewOut(
        version=TripVersionOut.model_validate(record),
        days=history.compare_days(history.parse_days(content), history.parse_days(then)),
        fields=history.field_diffs(content.get("trip") or {}, then.get("trip") or {}),
        trip=history.settings_of(then),
    )


def restore_version(db: FirestoreClient, trip_id: str, version: int, expected_version: int, caller_uid: str) -> int:
    """Put the trip back as `version` had it, as a new version (so it can be undone the same way), and return the
    trip's version after it. TripConflict if the trip moved on from expected_version."""

    def apply(transaction: firestore.Transaction, trip_ref: firestore.DocumentReference,
              data: dict[str, Any]) -> dict[str, Any]:
        if version >= int(history.last_edit(data)["version"]):
            raise VersionIsCurrent()
        return history.queue_restore(transaction, trip_ref, version)

    return versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply,
                                label="Restored an earlier version", restored_from=version)
