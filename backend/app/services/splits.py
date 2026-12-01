"""Splitting an expense among the people in it, and settling up (Story S3-6). Pure arithmetic in whole cents, so
every split adds up to the expense exactly and the same inputs always give the same split.

- equal: among the people who were there.
- amounts: an exact amount each, which must add up to the total.
- percent: a percentage each, which must add up to 100.
- items: an itemized receipt. Each item is split among the people who had it; tax and tip are divided in
  proportion to what each person's items came to, and the shares add up to the receipt's total.

Leftover cents from rounding go to the largest remainders, ties broken by the order the people are listed in (the
trip's members in the order they joined), so nobody is always the one rounded up.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from app.errors import InvalidExpense, SplitMismatch

PERCENT_SCALE = 100  # percentages are kept to hundredths of a percent: 33.33
PERCENT_TOLERANCE = 1  # in hundredths of a percent: 33.33 x 3 = 99.99 is fine


def allocate(total: int, weights: Mapping[str, int], order: Sequence[str]) -> dict[str, int]:
    """`total` cents split in proportion to integer `weights`, adding up to `total` exactly (largest remainder). People
    with no weight get nothing. All weights zero: split equally among those listed."""
    people = [p for p in order if p in weights] + [p for p in weights if p not in order]
    if not people:
        return {}
    if total == 0:
        return {p: 0 for p in people}
    whole = sum(max(0, weights[p]) for p in people)
    if whole <= 0:
        return allocate(total, {p: 1 for p in people}, people)
    shares: dict[str, int] = {}
    remainders: list[tuple[int, int, str]] = []
    for i, person in enumerate(people):
        exact = total * max(0, weights[person])
        shares[person], rest = divmod(exact, whole)
        remainders.append((-rest, i, person))
    left = total - sum(shares.values())
    for _, _, person in sorted(remainders)[:left]:
        shares[person] += 1
    return shares


def equal(total: int, participants: Sequence[str]) -> dict[str, int]:
    people = list(dict.fromkeys(participants))
    if not people:
        raise InvalidExpense("Pick at least one person to split it with.")
    return allocate(total, {p: 1 for p in people}, people)


def amounts(total: int, each: Mapping[str, int]) -> dict[str, int]:
    shares = {p: int(c) for p, c in each.items() if int(c) != 0}
    if any(c < 0 for c in shares.values()):
        raise InvalidExpense("An amount can't be negative.")
    if not shares:
        raise InvalidExpense("Give at least one person an amount.")
    if sum(shares.values()) != total:
        given = sum(shares.values())
        raise SplitMismatch(f"The amounts come to ${given / 100:,.2f}, not the ${total / 100:,.2f} total.")
    return shares


def percent(total: int, each: Mapping[str, float], order: Sequence[str]) -> dict[str, int]:
    scaled = {p: round(float(v) * PERCENT_SCALE) for p, v in each.items() if float(v) != 0}
    if any(v < 0 for v in scaled.values()):
        raise InvalidExpense("A percentage can't be negative.")
    if not scaled:
        raise InvalidExpense("Give at least one person a percentage.")
    whole = sum(scaled.values())
    if abs(whole - 100 * PERCENT_SCALE) > PERCENT_TOLERANCE:
        raise SplitMismatch(f"The percentages come to {whole / PERCENT_SCALE:g}%, not 100%.")
    return allocate(total, scaled, order)


@dataclass(frozen=True)
class Item:
    name: str
    price_cents: int
    member_ids: tuple[str, ...]


def items(receipt: Sequence[Item], tax: int, tip: int, total: int, order: Sequence[str]) -> dict[str, int]:
    """Each person's own items (shared items split among the people who had them), plus tax and tip in proportion
    to their items. Items, tax and tip must add up to the total (fix the receipt on the review screen if not)."""
    if not receipt:
        raise InvalidExpense("Add the receipt's items.")
    if tax < 0 or tip < 0:
        raise InvalidExpense("A receipt's tax and tip can't be negative.")
    if any(not i.member_ids for i in receipt):
        raise InvalidExpense("Assign every item to the people who had it.")
    subtotal = sum(i.price_cents for i in receipt)
    if subtotal + tax + tip != total:
        raise SplitMismatch(f"The items, tax and tip come to ${(subtotal + tax + tip) / 100:,.2f}, not the "
                            f"${total / 100:,.2f} total.")
    own: dict[str, int] = {}
    for item in receipt:  # a discount is an item with a negative price, taken off the items of whoever had it
        for person, cents in equal(item.price_cents, item.member_ids).items():
            own[person] = own.get(person, 0) + cents
    if any(cents < 0 for cents in own.values()):
        raise InvalidExpense("A discount can't come to more than the items of the people it's for.")
    extras = allocate(tax + tip, own, order)
    return {p: own[p] + extras.get(p, 0) for p in own}


def balances(paid: Sequence[tuple[str, int]], owed: Sequence[Mapping[str, int]],
             settled: Sequence[tuple[str, str, int]]) -> dict[str, int]:
    """Each person's balance in cents: positive when they're owed, negative when they owe. `paid`: (payer, amount)
    for each expense; `owed`: each expense's shares; `settled`: (from, to, amount) paid back."""
    net: dict[str, int] = {}
    for payer, cents in paid:
        net[payer] = net.get(payer, 0) + cents
    for shares in owed:
        for person, cents in shares.items():
            net[person] = net.get(person, 0) - cents
    for payer, payee, cents in settled:
        net[payer] = net.get(payer, 0) + cents
        net[payee] = net.get(payee, 0) - cents
    return net


def settle(net: Mapping[str, int], order: Sequence[str]) -> list[tuple[str, str, int]]:
    """Who pays whom to settle up: whoever owes the most pays whoever is owed the most, as much as they can, until
    everyone's square. At most one payment fewer than the people with a balance."""
    rank = {p: i for i, p in enumerate(order)}
    owes = sorted(([p, -c] for p, c in net.items() if c < 0), key=lambda x: (-x[1], rank.get(x[0], len(rank))))
    owed = sorted(([p, c] for p, c in net.items() if c > 0), key=lambda x: (-x[1], rank.get(x[0], len(rank))))
    payments: list[tuple[str, str, int]] = []
    while owes and owed:
        debtor, creditor = owes[0], owed[0]
        cents = min(debtor[1], creditor[1])
        payments.append((debtor[0], creditor[0], cents))
        debtor[1] -= cents
        creditor[1] -= cents
        if debtor[1] == 0:
            owes.pop(0)
        if creditor[1] == 0:
            owed.pop(0)
        owes.sort(key=lambda x: (-x[1], rank.get(x[0], len(rank))))
        owed.sort(key=lambda x: (-x[1], rank.get(x[0], len(rank))))
    return payments
