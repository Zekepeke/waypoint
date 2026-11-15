"""The trip's group packing list (Sprint 3, Story 4), in one doc: trips/{id}/live/packing.

  items: {itemId: {name, category, quantity, source ("suggested" | "custom"), ruleKey, reason, sort,
                   assignee ("everyone" | uid | None), packedBy {uid: time}, touched, createdBy, createdAt, updatedAt}}
  sections: {sectionId: {name, sort, createdBy, createdAt}}   members' own sections ("Camera gear"), next to Everyone,
                   each member and Not assigned; an item is in one when its assignee is the section's id ("g_...")
  dismissed: {ruleKey: true}   suggestions a member removed: regenerating doesn't add them back
  generatedAt, generatedForVersion, updatedAt, updatedBy

Like live/votes it sits under live/, so the trip's members can listen to it straight from Firestore (firestore.rules)
and see each other's changes as they happen. Only the backend writes it. A packing change isn't an itinerary edit:
it doesn't bump the trip's version, so it never makes someone's plan edit a stale one.

Every change is one transaction (`mutate`) that re-reads the trip, checks the caller is still on it, reads the list,
applies the change and writes the whole list back. The list is small (services/packing.py caps it), so writing it
whole keeps each change atomic and simple. Assignments and check-offs of people who have left stay in the doc;
services/packing.py ignores them on the way out.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional, TypeVar

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import NotAMember, TripNotFound
from app.repositories.trip_versions import LIVE, TRIPS

PACKING = "packing"
_TRANSACTION_ATTEMPTS = 20

Source = Literal["suggested", "custom"]
T = TypeVar("T")


@dataclass
class PackingItem:
    id: str
    name: str
    category: str
    quantity: int
    source: Source
    created_at: datetime
    updated_at: datetime
    rule_key: Optional[str] = None
    reason: Optional[str] = None
    sort: int = 0  # suggested: the rule's place in the rule table; custom: after every suggestion
    assignee: Optional[str] = None
    packed_by: dict[str, datetime] = field(default_factory=dict)
    # A member edited, assigned or checked it off: regenerating never changes or drops it.
    touched: bool = False
    created_by: Optional[str] = None


@dataclass
class PackingSection:
    """A section a member made for things that go together ("Camera gear", "Car stuff")."""

    id: str
    name: str
    created_at: datetime
    sort: int = 0  # the order they were made in
    created_by: Optional[str] = None


@dataclass
class PackingDoc:
    items: dict[str, PackingItem] = field(default_factory=dict)
    sections: dict[str, PackingSection] = field(default_factory=dict)
    dismissed: set[str] = field(default_factory=set)
    generated_at: Optional[datetime] = None
    generated_for_version: Optional[int] = None
    updated_at: Optional[datetime] = None  # the last change: lets a page tell a stale snapshot from a newer list


@dataclass
class TripState:
    """What `mutate` read of the trip, in the same transaction as the list."""

    member_ids: set[str]
    version: int


Change = Callable[[PackingDoc, "TripState", datetime], None]  # a change that returns nothing but the list


def packing_ref(trip_ref: firestore.DocumentReference) -> firestore.DocumentReference:
    return trip_ref.collection(LIVE).document(PACKING)


def _str(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _time(value: Any, default: datetime) -> datetime:
    return value if isinstance(value, datetime) else default


def _parse_item(item_id: str, raw: Any) -> Optional[PackingItem]:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        return None
    now = datetime.now(timezone.utc)
    packed = raw.get("packedBy")
    quantity = raw.get("quantity")
    sort = raw.get("sort")
    return PackingItem(
        id=item_id,
        name=raw["name"],
        category=_str(raw.get("category")) or "Misc",
        quantity=quantity if isinstance(quantity, int) and quantity > 0 else 1,
        source="suggested" if raw.get("source") == "suggested" else "custom",
        created_at=_time(raw.get("createdAt"), now),
        updated_at=_time(raw.get("updatedAt"), now),
        rule_key=_str(raw.get("ruleKey")),
        reason=_str(raw.get("reason")),
        sort=sort if isinstance(sort, int) else 0,
        assignee=_str(raw.get("assignee")),
        packed_by={uid: at for uid, at in packed.items() if isinstance(at, datetime)} if isinstance(packed, dict) else {},
        touched=raw.get("touched") is True,
        created_by=_str(raw.get("createdBy")),
    )


def _parse_section(section_id: str, raw: Any) -> Optional[PackingSection]:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        return None
    sort = raw.get("sort")
    return PackingSection(
        id=section_id,
        name=raw["name"],
        created_at=_time(raw.get("createdAt"), datetime.now(timezone.utc)),
        sort=sort if isinstance(sort, int) else 0,
        created_by=_str(raw.get("createdBy")),
    )


def parse(data: Optional[dict[str, Any]]) -> PackingDoc:
    data = data or {}
    items = data.get("items")
    sections = data.get("sections")
    dismissed = data.get("dismissed")
    version = data.get("generatedForVersion")
    parsed = {item_id: _parse_item(item_id, raw) for item_id, raw in items.items()} if isinstance(items, dict) else {}
    parsed_sections = (
        {section_id: _parse_section(section_id, raw) for section_id, raw in sections.items()}
        if isinstance(sections, dict) else {}
    )
    return PackingDoc(
        items={item_id: item for item_id, item in parsed.items() if item is not None},
        sections={section_id: section for section_id, section in parsed_sections.items() if section is not None},
        dismissed={k for k, v in dismissed.items() if v is True} if isinstance(dismissed, dict) else set(),
        generated_at=data.get("generatedAt") if isinstance(data.get("generatedAt"), datetime) else None,
        generated_for_version=version if isinstance(version, int) else None,
        updated_at=data.get("updatedAt") if isinstance(data.get("updatedAt"), datetime) else None,
    )


def _serialize_item(item: PackingItem) -> dict[str, Any]:
    return {
        "name": item.name,
        "category": item.category,
        "quantity": item.quantity,
        "source": item.source,
        "ruleKey": item.rule_key,
        "reason": item.reason,
        "sort": item.sort,
        "assignee": item.assignee,
        "packedBy": dict(item.packed_by),
        "touched": item.touched,
        "createdBy": item.created_by,
        "createdAt": item.created_at,
        "updatedAt": item.updated_at,
    }


def serialize(doc: PackingDoc, updated_by: str, now: datetime) -> dict[str, Any]:
    return {
        "items": {item_id: _serialize_item(item) for item_id, item in doc.items.items()},
        "sections": {
            section.id: {"name": section.name, "sort": section.sort, "createdBy": section.created_by,
                         "createdAt": section.created_at}
            for section in doc.sections.values()
        },
        "dismissed": {key: True for key in sorted(doc.dismissed)},
        "generatedAt": doc.generated_at,
        "generatedForVersion": doc.generated_for_version,
        "updatedAt": now,
        "updatedBy": updated_by,
    }


def _trip_state(snap: firestore.DocumentSnapshot, uid: Optional[str]) -> TripState:
    if not snap.exists:
        raise TripNotFound()
    data = snap.to_dict() or {}
    members = data.get("tripMembers")
    member_ids = set(members) if isinstance(members, dict) else set()
    # Checked against the trip as it is now, so someone removed from it a moment ago can't still change the list.
    if uid is not None and uid not in member_ids:
        raise NotAMember()
    version = data.get("version")
    return TripState(member_ids=member_ids, version=version if isinstance(version, int) else 0)


@firestore.transactional
def _mutate_in_transaction(
    transaction: firestore.Transaction,
    trip_ref: firestore.DocumentReference,
    uid: str,
    change: Callable[[PackingDoc, TripState, datetime], T],
) -> tuple[PackingDoc, TripState, T]:
    trip = _trip_state(trip_ref.get(transaction=transaction), uid)
    ref = packing_ref(trip_ref)
    doc = parse(ref.get(transaction=transaction).to_dict())
    now = datetime.now(timezone.utc)
    result = change(doc, trip, now)  # changes `doc` in place; may raise to write nothing
    doc.updated_at = now
    transaction.set(ref, serialize(doc, uid, now))
    return doc, trip, result


def mutate(
    db: FirestoreClient, trip_id: str, uid: str, change: Callable[[PackingDoc, TripState, datetime], T],
) -> tuple[PackingDoc, TripState, T]:
    """Apply `change` to the trip's packing list as `uid`, in one transaction, and return the list as written, the
    trip's members and version as read with it, and what `change` returned. Raises TripNotFound or NotAMember (or
    whatever `change` raises) without writing anything."""
    trip_ref = db.collection(TRIPS).document(trip_id)
    return _mutate_in_transaction(db.transaction(max_attempts=_TRANSACTION_ATTEMPTS), trip_ref, uid, change)


def read(db: FirestoreClient, trip_id: str) -> PackingDoc:
    """The trip's packing list as stored (an empty one before anything was added)."""
    snap = packing_ref(db.collection(TRIPS).document(trip_id)).get()
    return parse(snap.to_dict() if snap.exists else None)
