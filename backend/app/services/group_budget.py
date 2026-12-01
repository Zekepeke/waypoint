"""The group budget (Story S3-6): a trip's shared expenses, split by who was there, by amounts, by percentages or by
an itemized receipt (services/splits.py); each member's balance; the fewest payments that settle everyone up, with
Venmo and PayPal links (services/pay_links.py); and marking a payment as made, which clears that much of the
balance.

Any member can add an expense. Only whoever added it, whoever paid for it, or the trip's owner can change or delete
it. A payment can be marked by either person in it, or the owner, and undone by them or whoever marked it. It keeps
working after the trip ends: settling up usually comes after. Storage: repositories/expenses.py.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import ExpenseNotFound, InvalidExpense, NotExpenseOwner, SettlementNotFound
from app.repositories import expenses as repo
from app.repositories import users as users_repo
from app.schemas.expenses import (
    Balance,
    BudgetMember,
    ExpenseIn,
    ExpenseOut,
    GroupBudgetOut,
    Payment,
    SettlementIn,
    SettlementOut,
)
from app.schemas.trips import TripOut
from app.schemas.users import PaymentHandles, UserOut
from app.services import pay_links, splits, trip_costs
from app.services.rooms import member_order

logger = logging.getLogger(__name__)


def _is_owner(trip: TripOut, uid: str) -> bool:
    member = trip.trip_members.get(uid)
    return member is not None and member.role == "owner"


def can_edit(trip: TripOut, doc: dict[str, Any], uid: str) -> bool:
    return uid in (doc.get("createdBy"), doc.get("paidBy")) or _is_owner(trip, uid)


def _trip_days(trip: TripOut) -> int:
    return (trip.end_date - trip.start_date).days + 1


def resolve_shares(payload: ExpenseIn, order: list[str]) -> dict[str, int]:
    """What each person owes of the expense, in cents, adding up to its amount."""
    total = payload.amount_cents
    if payload.split_mode == "equal":
        return splits.equal(total, payload.participants)
    if payload.split_mode == "amounts":
        return splits.amounts(total, payload.amounts)
    if payload.split_mode == "percent":
        return splits.percent(total, payload.percents, order)
    receipt = [splits.Item(i.name, i.price_cents, tuple(dict.fromkeys(i.member_ids))) for i in payload.items]
    return splits.items(receipt, payload.tax_cents, payload.tip_cents, total, order)


def _check_people(trip: TripOut, payload: ExpenseIn, shares: dict[str, int]) -> None:
    members = set(trip.trip_members)
    if payload.paid_by not in members:
        raise InvalidExpense("Whoever paid has to be on the trip.")
    if any(uid not in members for uid in shares):
        raise InvalidExpense("Only people on the trip can be in the split.")
    if payload.day is not None and payload.day > _trip_days(trip):
        raise InvalidExpense("That day isn't on the trip.")


def _doc(trip: TripOut, payload: ExpenseIn, shares: dict[str, int]) -> dict[str, Any]:
    people = dict.fromkeys([payload.paid_by, *shares])
    names = {uid: trip.trip_members[uid].username or "" for uid in people if uid in trip.trip_members}
    return {
        "title": payload.title,
        "category": payload.category,
        "amountCents": payload.amount_cents,
        "paidBy": payload.paid_by,
        "splitMode": payload.split_mode,
        "shares": shares,
        "participants": list(dict.fromkeys(payload.participants)) if payload.split_mode == "equal" else list(shares),
        "amounts": {k: int(v) for k, v in payload.amounts.items()} if payload.split_mode == "amounts" else {},
        "percents": {k: float(v) for k, v in payload.percents.items()} if payload.split_mode == "percent" else {},
        "items": ([i.model_dump(by_alias=True) for i in payload.items] if payload.split_mode == "items" else []),
        "taxCents": payload.tax_cents if payload.split_mode == "items" else 0,
        "tipCents": payload.tip_cents if payload.split_mode == "items" else 0,
        "merchant": payload.merchant,
        "day": payload.day,
        "location": payload.location.model_dump(by_alias=True) if payload.location else None,
        "usernames": names,
    }


def _expense_out(trip: TripOut, doc: dict[str, Any], uid: str) -> ExpenseOut:
    return ExpenseOut.model_validate({**doc, "canEdit": can_edit(trip, doc, uid)})


def add_expense(db: FirestoreClient, trip: TripOut, caller: UserOut, payload: ExpenseIn) -> ExpenseOut:
    shares = resolve_shares(payload, member_order(trip.trip_members))
    _check_people(trip, payload, shares)
    expense_id = repo.new_id()
    doc = {**_doc(trip, payload, shares), "createdBy": caller.uid, "createdAt": datetime.now(timezone.utc),
           "updatedAt": None}
    repo.save_expense(db, trip.id, expense_id, doc)
    return _expense_out(trip, {**doc, "id": expense_id}, caller.uid)


def update_expense(db: FirestoreClient, trip: TripOut, caller: UserOut, expense_id: str,
                   payload: ExpenseIn) -> ExpenseOut:
    current = repo.get_expense(db, trip.id, expense_id)
    if current is None:
        raise ExpenseNotFound()
    if not can_edit(trip, current, caller.uid):
        raise NotExpenseOwner()
    shares = resolve_shares(payload, member_order(trip.trip_members))
    _check_people(trip, payload, shares)
    doc = {**_doc(trip, payload, shares), "createdBy": current.get("createdBy"),
           "createdAt": current.get("createdAt"), "updatedAt": datetime.now(timezone.utc)}
    doc["usernames"] = {**(current.get("usernames") or {}), **doc["usernames"]}
    repo.save_expense(db, trip.id, expense_id, doc)
    return _expense_out(trip, {**doc, "id": expense_id}, caller.uid)


def delete_expense(db: FirestoreClient, trip: TripOut, caller: UserOut, expense_id: str) -> None:
    current = repo.get_expense(db, trip.id, expense_id)
    if current is None:
        raise ExpenseNotFound()
    if not can_edit(trip, current, caller.uid):
        raise NotExpenseOwner()
    repo.delete_expense(db, trip.id, expense_id)


def _can_undo(trip: TripOut, doc: dict[str, Any], uid: str) -> bool:
    return uid in (doc.get("fromUid"), doc.get("toUid"), doc.get("createdBy")) or _is_owner(trip, uid)


def add_settlement(db: FirestoreClient, trip: TripOut, caller: UserOut, payload: SettlementIn) -> SettlementOut:
    """Mark a payment back as made, which clears that much of the balance between the two."""
    if payload.from_uid == payload.to_uid:
        raise InvalidExpense("A payment needs two different people.")
    known = set(trip.trip_members) | _people_in_expenses(db, trip.id)
    if payload.from_uid not in known or payload.to_uid not in known:
        raise InvalidExpense("Only people on the trip can pay each other back here.")
    if caller.uid not in (payload.from_uid, payload.to_uid) and not _is_owner(trip, caller.uid):
        raise NotExpenseOwner("Only the two people in a payment, or the trip's owner, can mark it paid.")
    names = {uid: trip.trip_members[uid].username or "" for uid in (payload.from_uid, payload.to_uid)
             if uid in trip.trip_members}
    settlement_id = repo.new_id()
    doc = {"fromUid": payload.from_uid, "toUid": payload.to_uid, "amountCents": payload.amount_cents,
           "method": payload.method, "usernames": names, "createdBy": caller.uid,
           "createdAt": datetime.now(timezone.utc)}
    repo.save_settlement(db, trip.id, settlement_id, doc)
    return SettlementOut.model_validate({**doc, "id": settlement_id, "canUndo": True})


def delete_settlement(db: FirestoreClient, trip: TripOut, caller: UserOut, settlement_id: str) -> None:
    current = repo.get_settlement(db, trip.id, settlement_id)
    if current is None:
        raise SettlementNotFound()
    if not _can_undo(trip, current, caller.uid):
        raise NotExpenseOwner("Only the two people in a payment, or the trip's owner, can undo it.")
    repo.delete_settlement(db, trip.id, settlement_id)


def _people_in_expenses(db: FirestoreClient, trip_id: str) -> set[str]:
    people: set[str] = set()
    for doc in repo.list_expenses(db, trip_id):
        people.add(doc.get("paidBy", ""))
        people.update((doc.get("shares") or {}).keys())
    people.discard("")
    return people


def _handles(db: FirestoreClient, uid: str) -> Optional[PaymentHandles]:
    try:
        profile = users_repo.get_user(db, uid)
    except Exception:  # a profile that can't be read only leaves its pay buttons out
        logger.warning("Couldn't read %s's payment handles", uid, exc_info=True)
        return None
    return profile.payment_handles if profile is not None else None


def _created(doc: dict[str, Any]) -> datetime:
    when = doc.get("createdAt")
    if isinstance(when, datetime):
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def group_budget(db: FirestoreClient, trip: TripOut, caller: UserOut) -> GroupBudgetOut:
    """Everything on the Budget page: the estimate with each member's share, the expenses newest first, each
    person's balance and the payments that settle them, with links to pay anyone who saved Venmo or PayPal."""
    order = member_order(trip.trip_members)
    # Every read here is independent, so they go out together: the page waits for the slowest one, not their sum
    # (each is a Firestore round trip, and there's one per member for the pay handles).
    with ThreadPoolExecutor(max_workers=4 + len(order)) as pool:
        summary_job = pool.submit(trip_costs.current_summary, db, trip)
        expenses_job = pool.submit(repo.list_expenses, db, trip.id)
        settlements_job = pool.submit(repo.list_settlements, db, trip.id)
        handle_jobs = {uid: pool.submit(_handles, db, uid) for uid in order}
        estimate = trip_costs.estimate(trip, summary_job.result())
        expense_docs = sorted(expenses_job.result(), key=_created, reverse=True)
        settlement_docs = sorted(settlements_job.result(), key=_created, reverse=True)
        handles = {uid: job.result() for uid, job in handle_jobs.items()}

    names: dict[str, str] = {}
    for doc in [*expense_docs, *settlement_docs]:
        names.update({k: v for k, v in (doc.get("usernames") or {}).items() if v})
    names.update({uid: m.username or names.get(uid, "") for uid, m in trip.trip_members.items()})

    net = splits.balances(
        [(d["paidBy"], int(d["amountCents"])) for d in expense_docs],
        [{k: int(v) for k, v in (d.get("shares") or {}).items()} for d in expense_docs],
        [(d["fromUid"], d["toUid"], int(d["amountCents"])) for d in settlement_docs],
    )
    paid: dict[str, int] = {}
    share: dict[str, int] = {}
    for doc in expense_docs:
        paid[doc["paidBy"]] = paid.get(doc["paidBy"], 0) + int(doc["amountCents"])
        for uid, cents in (doc.get("shares") or {}).items():
            share[uid] = share.get(uid, 0) + int(cents)
    everyone = order + sorted(uid for uid in net if uid not in trip.trip_members and net[uid] != 0)
    balances = [Balance(user_id=uid, username=names.get(uid) or None, net_cents=net.get(uid, 0),
                        paid_cents=paid.get(uid, 0), share_cents=share.get(uid, 0),
                        former_member=uid not in trip.trip_members) for uid in everyone]

    members = [BudgetMember(user_id=uid, username=trip.trip_members[uid].username,
                            photo_url=trip.trip_members[uid].photo_url, role=trip.trip_members[uid].role,
                            venmo=handles[uid].venmo if handles[uid] else None,
                            paypal=handles[uid].paypal if handles[uid] else None) for uid in order]
    payments = [Payment(from_uid=a, from_username=names.get(a) or None, to_uid=b, to_username=names.get(b) or None,
                        amount_cents=cents, links=pay_links.links_for(handles.get(b), cents, trip.name))
                for a, b, cents in splits.settle(net, everyone)]
    return GroupBudgetOut(
        trip_id=trip.id, trip_name=trip.name, estimate=estimate, members=members,
        expenses=[_expense_out(trip, d, caller.uid) for d in expense_docs],
        settlements=[SettlementOut.model_validate({**d, "canUndo": _can_undo(trip, d, caller.uid)})
                     for d in settlement_docs],
        balances=balances, payments=payments,
        spent_cents=sum(int(d["amountCents"]) for d in expense_docs),
        my_share_cents=share.get(caller.uid, 0), my_paid_cents=paid.get(caller.uid, 0),
        my_net_cents=net.get(caller.uid, 0),
    )
