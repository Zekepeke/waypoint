"""A trip's shared expenses and the payments back between its members (Story S3-6), in Firestore:

  trips/{tripId}/expenses/{expenseId}       one expense: who paid, how much, and each person's share (in cents)
  trips/{tripId}/settlements/{settlementId} one payment back, marked as made
  trips/{tripId}/live/budget                {version, changedAt}: bumped on every write, so members' Budget pages
                                            (listening to it, as to live/votes) fetch the budget again

Only the backend writes any of it (firestore.rules lets members read live/* and nothing else here). Deleted with the
trip (recursive_delete). A member who leaves keeps their expenses and payments: the others' balances depend on them.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories.trip_versions import LIVE, TRIPS

EXPENSES = "expenses"
SETTLEMENTS = "settlements"
BUDGET = "budget"


def _trip(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id)


def new_id() -> str:
    return uuid.uuid4().hex


def list_expenses(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    return [{**(s.to_dict() or {}), "id": s.id} for s in _trip(db, trip_id).collection(EXPENSES).stream()]


def get_expense(db: FirestoreClient, trip_id: str, expense_id: str) -> Optional[dict[str, Any]]:
    snap = _trip(db, trip_id).collection(EXPENSES).document(expense_id).get()
    return {**(snap.to_dict() or {}), "id": snap.id} if snap.exists else None


def save_expense(db: FirestoreClient, trip_id: str, expense_id: str, doc: dict[str, Any]) -> None:
    _trip(db, trip_id).collection(EXPENSES).document(expense_id).set(doc)
    budget_changed(db, trip_id)


def delete_expense(db: FirestoreClient, trip_id: str, expense_id: str) -> None:
    _trip(db, trip_id).collection(EXPENSES).document(expense_id).delete()
    budget_changed(db, trip_id)


def list_settlements(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    return [{**(s.to_dict() or {}), "id": s.id} for s in _trip(db, trip_id).collection(SETTLEMENTS).stream()]


def get_settlement(db: FirestoreClient, trip_id: str, settlement_id: str) -> Optional[dict[str, Any]]:
    snap = _trip(db, trip_id).collection(SETTLEMENTS).document(settlement_id).get()
    return {**(snap.to_dict() or {}), "id": snap.id} if snap.exists else None


def save_settlement(db: FirestoreClient, trip_id: str, settlement_id: str, doc: dict[str, Any]) -> None:
    _trip(db, trip_id).collection(SETTLEMENTS).document(settlement_id).set(doc)
    budget_changed(db, trip_id)


def delete_settlement(db: FirestoreClient, trip_id: str, settlement_id: str) -> None:
    _trip(db, trip_id).collection(SETTLEMENTS).document(settlement_id).delete()
    budget_changed(db, trip_id)


def budget_changed(db: FirestoreClient, trip_id: str) -> None:
    """Tell the members' open Budget pages to fetch it again (they listen to live/budget)."""
    _trip(db, trip_id).collection(LIVE).document(BUDGET).set(
        {"version": new_id(), "changedAt": datetime.now(timezone.utc)}, merge=True)
