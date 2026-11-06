"""Who owns which must-visit place, and the rules for adding and removing them (Story 13).

A trip's must-visit list (trips/{id}.mustVisit) is shared: any member adds to it, and an entry is removed only by
the member who added it or by the trip's owner (can_remove). A place the group voted onto the list (addedByVote,
Story 41) belongs to the group: only the owner removes it by hand (a veto), it stays when the member whose vote
decided it leaves, and it comes off by itself when its votes drop below a majority. These functions work on the stored dicts, so they run inside
the transaction that writes the list (on fresh data) and on a loaded TripOut alike. No I/O.

Entries stored before this story have no `addedBy` (or `id`): they count as added by the trip's owner and are
identified by their place id, worked out whenever they are read, so no backfill is needed.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from app.errors import MustVisitExists, MustVisitTooMany, NotYourMustVisit


def members_map(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The trip's tripMembers as {uid: record}; old trips stored a list of records."""
    members = data.get("tripMembers") or data.get("trip_members") or {}
    if isinstance(members, list):
        return {
            str(m.get("userId") or m.get("uid")): dict(m) for m in members if isinstance(m, dict) and (m.get("userId") or m.get("uid"))
        }
    return {uid: dict(m) for uid, m in members.items() if isinstance(m, dict)}


def owner_uid(members: Mapping[str, Mapping[str, Any]]) -> Optional[str]:
    """The trip's owner (the first, by uid, if a trip somehow has several)."""
    return next(iter(sorted(uid for uid, m in members.items() if m.get("role") == "owner")), None)


def entry_id(entry: Mapping[str, Any]) -> str:
    """The entry's stable id; an entry stored before ids existed is identified by its place id."""
    return str(entry.get("id") or entry.get("placeId") or entry.get("place_id") or "")


def entry_place_id(entry: Mapping[str, Any]) -> str:
    return str(entry.get("placeId") or entry.get("place_id") or "")


def entry_added_by(entry: Mapping[str, Any], members: Mapping[str, Mapping[str, Any]]) -> Optional[str]:
    """Who added the entry: its addedBy, or the owner for an entry stored without one."""
    return entry.get("addedBy") or entry.get("added_by") or owner_uid(members)


def entry_username(entry: Mapping[str, Any], members: Mapping[str, Mapping[str, Any]]) -> Optional[str]:
    """The adder's username: the one on their member record while they are on the trip, else the one stored with the
    entry (it stays if they have since left, or the record has none)."""
    adder = entry_added_by(entry, members)
    live = (members.get(adder) or {}).get("username") if adder else None
    return live or entry.get("addedByUsername") or entry.get("added_by_username")


def find_entry(entries: list[dict[str, Any]], ref: str) -> Optional[dict[str, Any]]:
    """The entry whose id (or, for an old entry, place id) is `ref`."""
    return next((e for e in entries if entry_id(e) == ref), None)


def add_entry(
    entries: list[dict[str, Any]], doc: dict[str, Any], members: Mapping[str, Mapping[str, Any]], max_places: int
) -> list[dict[str, Any]]:
    """The list with `doc` appended. MustVisitExists ("Already added by ...") if its place is on the list already,
    MustVisitTooMany if the list is full."""
    for existing in entries:
        if entry_place_id(existing) == entry_place_id(doc):
            who = entry_username(existing, members)
            raise MustVisitExists(f"Already added by {who}." if who else "Already added.")
    if len(entries) >= max_places:
        raise MustVisitTooMany(f"A trip can have at most {max_places} must-visit places.")
    return [*entries, doc]


def is_group_pick(entry: Mapping[str, Any]) -> bool:
    """Whether the group voted the place onto the list (Story 41)."""
    return bool(entry.get("addedByVote") or entry.get("added_by_vote"))


def can_remove(entry: Mapping[str, Any], members: Mapping[str, Mapping[str, Any]], caller_uid: str) -> bool:
    """Whether `caller_uid` may take the entry off the list: the trip's owner always; the member who added it,
    unless the group voted it on (then only the owner can veto it)."""
    if caller_uid == owner_uid(members):
        return True
    return not is_group_pick(entry) and caller_uid == entry_added_by(entry, members)


def _not_yours(entry: Mapping[str, Any]) -> NotYourMustVisit:
    name = entry.get("name", "That place")
    if is_group_pick(entry):
        return NotYourMustVisit(f"{name} was picked by group vote, so only the trip's owner can remove it.")
    return NotYourMustVisit(f"{name} was added by someone else, so only they or the trip's owner can remove it.")


def remove_entry(
    entries: list[dict[str, Any]], ref: str, members: Mapping[str, Mapping[str, Any]], caller_uid: str
) -> list[dict[str, Any]]:
    """The list without the entry `ref`, if `caller_uid` added it or owns the trip. Returns the list unchanged if
    there is no such entry (it is already gone); NotYourMustVisit if someone else added it."""
    found = find_entry(entries, ref)
    if found is None:
        return entries
    if not can_remove(found, members, caller_uid):
        raise _not_yours(found)
    return [e for e in entries if e is not found]


def replace_list(
    current: list[dict[str, Any]],
    wanted_place_ids: list[str],
    new_docs: Mapping[str, dict[str, Any]],
    members: Mapping[str, Mapping[str, Any]],
    caller_uid: str,
    max_places: int,
) -> list[dict[str, Any]]:
    """The whole-list edit (PUT /must-visit) under the same rules: entries on the list already are kept as stored,
    places new to it come from `new_docs` (stamped with the caller), and dropping an entry someone else added is
    NotYourMustVisit unless the caller owns the trip. `wanted_place_ids` sets the order and must hold no duplicates."""
    by_place = {entry_place_id(e): e for e in current}
    wanted = set(wanted_place_ids)
    dropped = [e for place_id, e in by_place.items() if place_id not in wanted]
    for entry in dropped:
        if not can_remove(entry, members, caller_uid):
            raise _not_yours(entry)
    if len(wanted_place_ids) > max_places:
        raise MustVisitTooMany(f"A trip can have at most {max_places} must-visit places.")
    return [by_place.get(place_id) or new_docs[place_id] for place_id in wanted_place_ids]


def without_member(
    entries: list[dict[str, Any]], members: Mapping[str, Mapping[str, Any]], uid: str
) -> Optional[list[dict[str, Any]]]:
    """The list without the entries `uid` added, or None if they added none. Call it with the members as they were
    before `uid` is removed, so an old entry (no addedBy) goes with the owner if the owner is the one leaving. Places
    the group voted on stay: they're the group's, not the member's whose vote decided them."""
    kept = [e for e in entries if is_group_pick(e) or entry_added_by(e, members) != uid]
    return kept if len(kept) != len(entries) else None
