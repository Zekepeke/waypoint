"""A trip's version history (restore an earlier version): every edit keeps the trip as it was before it.

Each edit to the trip or its plan bumps the trip's version (trip_versions.py). The edit also records itself on the
trip doc as `lastEdit` (the version it made, who made it, when, and for some a label like "Planned the itinerary"),
and before it changes anything it saves the trip as the previous edit left it into trips/{tripId}/history/{version}:
the itinerary's days and the trip fields an edit can change, zlib-compressed JSON in one bytes field like the
plan's pool. So the history holds every version but the newest, and the newest is the trip itself.

Saving happens in the edit's own transaction, its reads before the edit's (`read`), its writes after (`queue`), so
a version is never saved with another edit's changes in it. An edit that changes nothing a version holds (someone
joining the trip, a background weather fill) saves nothing: the next real edit saves the version once.

Plans made by the planner are written outside a transaction (repository.save_generation), so the planner saves the
version it replaces first (`save_current`), and its version bump then finds it saved.

Restoring a version (`queue_restore`) is an edit too: it saves the version it replaces like any other, so a restore
is itself undone by restoring the version before it. What a version doesn't hold stays as it is: members, invites,
votes, chat, the place pool (a version's days carry everything their cards and map show), and the stored route
(routed again for the restored stops when they differ).
"""

from __future__ import annotations

import json
import logging
import zlib
from collections.abc import Sequence
from datetime import date, datetime, timezone
from typing import Any, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from recommendation_system.schemas import Activity, Day
from trip_assistant.changes.models import DayDiff, FieldDiff, VisitChange, visit_key, visit_view

logger = logging.getLogger(__name__)

TRIPS = "trips"
HISTORY = "history"
DAYS = "days"
LAST_EDIT = "lastEdit"

# The trip doc's fields a version holds: what the trip form, the planner's settings and the edit routes change.
TRIP_FIELDS = (
    "name", "startDate", "endDate", "isRoundTrip", "roundTrip", "preferences", "destinationSummary", "stops",
    "primaryDestination", "primaryDestinationPlaceId", "additionalStops", "additionalStopPlaceIds",
    "startingCity", "startingCityPlaceId", "endingCity", "endingCityPlaceId", "stopsAlongWay",
    "stopsAlongWayPlaceIds", "verifiedStops", "mustVisit", "excludedLocations", "excludedStyles",
    "excludedAccommodations", "derivedStyles", "mapPoints",
    "flightRoute", "suggestedFlightRoute", "hotelOptions", "stayHotels", "sideTripFlights",
)
# Flight and hotel searches can be hundreds of KB. A version too big for a document keeps the rest without them
# (`partial`), and restoring it leaves the trip's own flights and hotels as they are.
HEAVY_FIELDS = ("flightRoute", "suggestedFlightRoute", "hotelOptions", "stayHotels", "sideTripFlights")
MAX_VERSION_BYTES = 900_000  # Firestore caps a document at 1 MiB

_MAX_SUMMARY_LINES = 4


# --- encoding -----------------------------------------------------------------------------------------------------

def _encode(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"$time": value.isoformat()}
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _decode(obj: dict[str, Any]) -> Any:
    if len(obj) == 1 and "$time" in obj:
        return datetime.fromisoformat(obj["$time"])
    return obj


def pack(content: dict[str, Any]) -> bytes:
    return zlib.compress(json.dumps(content, default=_encode, separators=(",", ":")).encode())


def unpack(blob: Optional[bytes]) -> dict[str, Any]:
    if not blob:
        return {"trip": {}, "days": []}
    return json.loads(zlib.decompress(blob), object_hook=_decode)


def content_of(trip_data: dict[str, Any], day_docs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What a version holds: the trip fields above and the days, in date order."""
    trip = {key: trip_data[key] for key in TRIP_FIELDS if key in trip_data}
    days = sorted(day_docs, key=lambda d: str(d.get("date", "")))
    return {"trip": trip, "days": days}


def _fitted(content: dict[str, Any]) -> tuple[bytes, bool]:
    """The packed content, and whether its flights and hotels had to be left out to fit."""
    blob = pack(content)
    if len(blob) <= MAX_VERSION_BYTES:
        return blob, False
    trip = {k: v for k, v in content["trip"].items() if k not in HEAVY_FIELDS}
    return pack({**content, "trip": trip}), True


def settings_of(content: dict[str, Any]) -> dict[str, Any]:
    """A version's trip settings for showing it: every field a version holds (None where it had none, as a restore
    would delete it), without the flight and hotel searches."""
    trip = content.get("trip") or {}
    return {key: trip.get(key) for key in TRIP_FIELDS if key not in HEAVY_FIELDS}


def parse_days(content: dict[str, Any]) -> list[Day]:
    days: list[Day] = []
    for raw in content.get("days") or []:
        try:
            days.append(Day.model_validate(raw))
        except Exception as exc:  # one malformed day must not hide the version
            logger.warning("Skipped a day in a stored version: %r", exc)
    return sorted(days, key=lambda d: d.day_index)


# --- what changed -------------------------------------------------------------------------------------------------

def compare_days(current: Sequence[Day], other: Sequence[Day]) -> list[DayDiff]:
    """Each day that differs between the trip as it is (`current`) and another version (`other`), matched by day
    number, not date (a version from before the dates moved still lines up). `after` is the other version's day,
    each visit marked by how it differs from the trip now; `before` holds the trip's visits that aren't on it."""
    current_by_index = {d.day_index: d for d in current}
    other_by_index = {d.day_index: d for d in other}
    day_now = {visit_key(a): d.day_index for d in current for a in d.activities}
    in_other = {visit_key(a) for d in other for a in d.activities}
    diffs: list[DayDiff] = []
    for index in sorted(set(current_by_index) | set(other_by_index)):
        now, then = current_by_index.get(index), other_by_index.get(index)
        now_acts = now.activities if now else []
        then_acts = then.activities if then else []
        now_slots = {visit_key(a): (a.start_time, a.end_time) for a in now_acts}
        if [(visit_key(a), a.start_time, a.end_time) for a in now_acts] == \
                [(visit_key(a), a.start_time, a.end_time) for a in then_acts]:
            continue
        then_keys = {visit_key(a) for a in then_acts}

        def change_of(activity: Activity) -> Optional[VisitChange]:
            key = visit_key(activity)
            if key in now_slots:
                return "retimed" if now_slots[key] != (activity.start_time, activity.end_time) else None
            return "moved" if key in day_now else "added"

        shown = then or now
        assert shown is not None
        diffs.append(DayDiff(
            date=shown.date, day_number=index + 1, stop_name=shown.stop_name,
            before=[visit_view(a, None if visit_key(a) in then_keys else
                               "moved" if visit_key(a) in in_other else "removed") for a in now_acts],
            after=[visit_view(a, change_of(a)) for a in then_acts],
        ))
    return diffs


def _names(entries: Any) -> list[str]:
    return [str(e.get("name")) for e in entries or [] if isinstance(e, dict) and e.get("name")]


def _dates_label(trip: dict[str, Any]) -> str:
    start, end = trip.get("startDate"), trip.get("endDate")
    if not start:
        return "no dates"
    return f"{start} to {end}" if end and end != start else str(start)


def field_diffs(before: dict[str, Any], after: dict[str, Any]) -> list[FieldDiff]:
    """The trip settings that differ between two versions' trip fields, in words."""
    diffs: list[FieldDiff] = []
    if before.get("name") != after.get("name"):
        diffs.append(FieldDiff(field="name", label="Name", before=str(before.get("name") or ""),
                               after=str(after.get("name") or "")))
    if (before.get("startDate"), before.get("endDate")) != (after.get("startDate"), after.get("endDate")):
        diffs.append(FieldDiff(field="dates", label="Dates", before=_dates_label(before), after=_dates_label(after)))
    prefs_before, prefs_after = before.get("preferences") or {}, after.get("preferences") or {}
    for key, label in (("budget", "Budget"), ("pace", "Pace")):
        if prefs_before.get(key) != prefs_after.get(key):
            diffs.append(FieldDiff(field=key, label=label, before=str(prefs_before.get(key) or "none"),
                                   after=str(prefs_after.get(key) or "none")))
    for key, label in (("stops", "Stops"), ("mustVisit", "Must-visits"), ("excludedLocations", "Excluded places")):
        if _names(before.get(key)) != _names(after.get(key)):
            diffs.append(FieldDiff(field=key, label=label, before=", ".join(_names(before.get(key))) or "none",
                                   after=", ".join(_names(after.get(key))) or "none"))
    return diffs


def _settings_lines(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for diff in field_diffs(before, after):
        if diff.field in ("mustVisit", "excludedLocations", "stops"):
            old, new = _names(before.get(diff.field)), _names(after.get(diff.field))
            added = [n for n in new if n not in old]
            removed = [n for n in old if n not in new]
            what = diff.label.lower()
            lines += [f"Added {n} to {what}" for n in added] + [f"Removed {n} from {what}" for n in removed]
            if not added and not removed:
                lines.append(f"Reordered the {what}")
        elif diff.field == "name":
            lines.append(f"Renamed the trip to {diff.after}")
        else:
            lines.append(f"Changed the {diff.label.lower()} to {diff.after}")
    return lines


def _plan_lines(before: Sequence[Day], after: Sequence[Day]) -> list[str]:
    lines: list[str] = []
    for day in compare_days(before, after):
        added = [v.name for v in day.after if v.change == "added"]
        removed = [v.name for v in day.before if v.change == "removed"]
        moved_in = [v.name for v in day.after if v.change == "moved"]
        retimed = [v.name for v in day.after if v.change == "retimed"]
        label = f"Day {day.day_number}"
        lines += [f"Added {n} to {label}" for n in added]
        lines += [f"Removed {n} from {label}" for n in removed]
        lines += [f"Moved {n} to {label}" for n in moved_in]
        if retimed:
            lines.append(f"Changed times on {label}")
    return lines


def summarize(previous: Optional[dict[str, Any]], content: dict[str, Any]) -> list[str]:
    """What an edit changed, in a few lines: from the version before it (`previous`) to the one it made."""
    days = parse_days(content)
    if previous is None:
        return ["Planned the trip" if days else "Created the trip"]
    lines = _settings_lines(previous.get("trip") or {}, content.get("trip") or {})
    lines += _plan_lines(parse_days(previous), days)
    if len(lines) > _MAX_SUMMARY_LINES:
        rest = len(lines) - (_MAX_SUMMARY_LINES - 1)
        lines = lines[: _MAX_SUMMARY_LINES - 1] + [f"…and {rest} more changes"]
    return lines


def _visits(content: dict[str, Any]) -> list[tuple[int, list[tuple[str, str, str]]]]:
    return [(d.day_index, [(visit_key(a), a.start_time, a.end_time) for a in d.activities])
            for d in parse_days(content)]


def same_content(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two versions hold the same trip: their settings and every visit (not weather or photos, which the
    background fills change without anyone editing)."""
    return pack({"trip": a.get("trip")}) == pack({"trip": b.get("trip")}) and _visits(a) == _visits(b)


# --- saving a version, in an edit's transaction --------------------------------------------------------------------

def history_ref(trip_ref: firestore.DocumentReference) -> firestore.CollectionReference:
    return trip_ref.collection(HISTORY)


def last_edit(data: dict[str, Any]) -> dict[str, Any]:
    """The edit that made the trip as it is now. Trips from before the history only have updatedBy/updatedAt."""
    edit = data.get(LAST_EDIT)
    if isinstance(edit, dict) and edit.get("version") is not None:
        return edit
    return {"version": int(data.get("version") or 0), "by": data.get("updatedBy"),
            "at": data.get("updatedAt") or data.get("createdAt"), "label": None}


def member_name(data: dict[str, Any], uid: Optional[str]) -> Optional[str]:
    members = data.get("tripMembers") or {}
    member = members.get(uid) if isinstance(members, dict) and uid else None
    return member.get("username") if isinstance(member, dict) else None


class Pending:
    """A version read in an edit's transaction, to save once the edit's own reads are done (`queue`)."""

    def __init__(self, ref: Optional[firestore.DocumentReference], doc: Optional[dict[str, Any]]) -> None:
        self.ref = ref
        self.doc = doc

    def queue(self, transaction: firestore.Transaction) -> None:
        if self.ref is not None and self.doc is not None:
            transaction.set(self.ref, self.doc)


def read(
    transaction: firestore.Transaction, trip_ref: firestore.DocumentReference, data: dict[str, Any],
) -> Pending:
    """In an edit's transaction, before its own reads and writes: read the trip as the last edit left it, and the
    version saved before that, to save it as a version unless it's saved already or nothing changed."""
    edit = last_edit(data)
    ref = history_ref(trip_ref).document(str(edit["version"]))
    if ref.get(transaction=transaction).exists:
        return Pending(None, None)
    day_docs = [snap.to_dict() or {} for snap in trip_ref.collection(DAYS).stream(transaction=transaction)]
    content = content_of(data, day_docs)
    newest = list(history_ref(trip_ref).order_by("version", direction=firestore.Query.DESCENDING).limit(1)
                  .stream(transaction=transaction))
    previous = unpack(newest[0].get("data")) if newest else None
    if previous is not None and not edit.get("label") and same_content(previous, content):
        return Pending(None, None)
    blob, partial = _fitted(content)
    by = edit.get("by")
    return Pending(ref, {
        "version": int(edit["version"]),
        "by": by,
        "byName": member_name(data, by),
        "at": edit.get("at") or datetime.now(timezone.utc),
        "summary": [edit["label"]] if edit.get("label") else summarize(previous, content),
        "restoredFrom": edit.get("restoredFrom"),
        "partial": partial,
        "data": blob,
    })


def edit_fields(version: int, by: Optional[str], now: datetime, label: Optional[str] = None,
                restored_from: Optional[int] = None) -> dict[str, Any]:
    """The trip doc's record of the edit being made, for the version it will be saved as."""
    return {LAST_EDIT: {"version": version, "by": by, "at": now, "label": label, "restoredFrom": restored_from}}


@firestore.transactional
def _save_current(transaction: firestore.Transaction, trip_ref: firestore.DocumentReference) -> None:
    snap = trip_ref.get(transaction=transaction)
    if snap.exists:
        read(transaction, trip_ref, snap.to_dict() or {}).queue(transaction)


def save_current(db: FirestoreClient, trip_id: str) -> None:
    """Save the trip as it is now as a version, before something outside a transaction (the planner's save)
    replaces its plan."""
    _save_current(db.transaction(), db.collection(TRIPS).document(trip_id))


# --- reading and restoring ----------------------------------------------------------------------------------------

# A saved version's record without its content (`data`, the whole trip): what the version list shows.
RECORD_FIELDS = ["version", "by", "byName", "at", "summary", "restoredFrom", "partial"]


def list_versions(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    """The saved versions, newest first, without their content: only the record's fields are read (each version's
    content is a whole copy of the trip, which the list doesn't need)."""
    query = (history_ref(db.collection(TRIPS).document(trip_id))
             .order_by("version", direction=firestore.Query.DESCENDING).select(RECORD_FIELDS))
    return [{k: v for k, v in (snap.to_dict() or {}).items() if k != "data"} for snap in query.stream()]


def load_version(db: FirestoreClient, trip_id: str, version: int) -> Optional[tuple[dict[str, Any], dict[str, Any]]]:
    """A saved version: its record (who, when, summary) and its content. None if there's no such version."""
    snap = history_ref(db.collection(TRIPS).document(trip_id)).document(str(version)).get()
    if not snap.exists:
        return None
    record = snap.to_dict() or {}
    return {k: v for k, v in record.items() if k != "data"}, unpack(record.get("data"))


def current_content(db: FirestoreClient, trip_id: str) -> Optional[tuple[dict[str, Any], dict[str, Any]]]:
    """The trip as it is now: its doc and its content as a version would hold it."""
    trip_ref = db.collection(TRIPS).document(trip_id)
    snap = trip_ref.get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return data, content_of(data, [d.to_dict() or {} for d in trip_ref.collection(DAYS).stream()])


def newest_saved(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    """The content of the newest saved version (what the trip's latest edit changed it from)."""
    query = (history_ref(db.collection(TRIPS).document(trip_id))
             .order_by("version", direction=firestore.Query.DESCENDING).limit(1))
    snaps = list(query.stream())
    return unpack(snaps[0].get("data")) if snaps else None


def queue_restore(
    transaction: firestore.Transaction, trip_ref: firestore.DocumentReference, version: int,
) -> dict[str, Any]:
    """In mutate_trip's apply: put the trip's days back as `version` had them, and return its trip fields to set
    (fields the version didn't have are deleted). VersionNotFound if there's no such version."""
    from app.errors import VersionNotFound

    snap = history_ref(trip_ref).document(str(version)).get(transaction=transaction)
    if not snap.exists:
        raise VersionNotFound()
    record = snap.to_dict() or {}
    content = unpack(record.get("data"))
    current_days = list(trip_ref.collection(DAYS).stream(transaction=transaction))
    restored = {str(d.get("date")): d for d in content.get("days") or [] if d.get("date")}
    for day in current_days:
        if day.id not in restored:
            transaction.delete(day.reference)
    for day_id, doc in restored.items():
        transaction.set(trip_ref.collection(DAYS).document(day_id), doc)
    trip = content.get("trip") or {}
    kept = HEAVY_FIELDS if record.get("partial") else ()
    return {key: trip[key] if key in trip else firestore.DELETE_FIELD for key in TRIP_FIELDS if key not in kept}
