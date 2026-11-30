"""Splitting expenses and settling up (Story S3-6): every split adds up to the cent, the same inputs always split the
same way, and settling up takes at most one payment fewer than the people with a balance."""

from __future__ import annotations

import itertools
import random

import pytest

from app.errors import InvalidExpense, SplitMismatch
from app.services import splits

ORDER = ["ana", "ben", "cy", "dee"]


def test_an_even_split_hands_the_odd_cents_out_in_member_order():
    assert splits.equal(10_000, ["ana", "ben", "cy"]) == {"ana": 3334, "ben": 3333, "cy": 3333}
    assert splits.equal(200, ["ben", "ana"]) == {"ben": 100, "ana": 100}
    assert splits.equal(1, ["ana", "ben"]) == {"ana": 1, "ben": 0}


def test_an_even_split_needs_someone_in_it():
    with pytest.raises(InvalidExpense):
        splits.equal(1000, [])


def test_custom_amounts_must_add_up_to_the_total():
    assert splits.amounts(12_000, {"ana": 7000, "ben": 5000}) == {"ana": 7000, "ben": 5000}
    with pytest.raises(SplitMismatch, match=r"\$110\.00, not the \$120\.00"):
        splits.amounts(12_000, {"ana": 6000, "ben": 5000})
    with pytest.raises(InvalidExpense):
        splits.amounts(1000, {"ana": 1500, "ben": -500})


def test_percentages_must_add_up_to_100_and_round_to_the_total():
    shares = splits.percent(10_000, {"ana": 33.33, "ben": 33.33, "cy": 33.34}, ORDER)
    assert sum(shares.values()) == 10_000 and shares == {"ana": 3333, "ben": 3333, "cy": 3334}
    assert sum(splits.percent(999, {"ana": 33.33, "ben": 33.33, "cy": 33.33}, ORDER).values()) == 999  # 99.99%
    with pytest.raises(SplitMismatch, match="90%"):
        splits.percent(10_000, {"ana": 50, "ben": 40}, ORDER)


def test_a_receipt_charges_each_person_their_items_plus_a_share_of_tax_and_tip():
    # Ana's $20 pasta, Ben's $10 salad, a $6 bread they shared; $3.60 tax and $7.20 tip: $46.80.
    receipt = [splits.Item("Pasta", 2000, ("ana",)), splits.Item("Salad", 1000, ("ben",)),
               splits.Item("Bread", 600, ("ana", "ben"))]
    shares = splits.items(receipt, 360, 720, 4680, ORDER)
    assert sum(shares.values()) == 4680
    # Ana's items are $23 of $36: 23/36 of the $10.80 extra is $6.90; Ben's $13 gets $3.90.
    assert shares == {"ana": 2300 + 690, "ben": 1300 + 390}


def test_a_receipt_that_doesnt_add_up_is_refused():
    with pytest.raises(SplitMismatch, match=r"\$31\.00, not the \$35\.00"):
        splits.items([splits.Item("A", 3000, ("ana",))], 100, 0, 3500, ORDER)
    with pytest.raises(InvalidExpense, match="Assign every item"):
        splits.items([splits.Item("A", 3000, ())], 0, 0, 3000, ORDER)


def test_odd_receipt_cents_still_add_up():
    receipt = [splits.Item("A", 333, ("ana", "ben", "cy")), splits.Item("B", 101, ("cy",))]
    shares = splits.items(receipt, 37, 51, 333 + 101 + 37 + 51, ORDER)
    assert sum(shares.values()) == 522


def test_random_splits_always_add_up():
    rng = random.Random(7)
    for _ in range(300):
        total = rng.randint(1, 500_000)
        people = rng.sample(ORDER, rng.randint(1, 4))
        weights = {p: rng.randint(0, 50) for p in people}
        assert sum(splits.allocate(total, weights, ORDER).values()) == total


def test_balances_count_what_each_paid_owes_and_paid_back():
    # Ana paid a $120 dinner for Ana and Ben; Cy paid $30 for everyone; Ben paid Ana back $20.
    net = splits.balances([("ana", 12_000), ("cy", 3_000)],
                          [{"ana": 6000, "ben": 6000}, {"ana": 1000, "ben": 1000, "cy": 1000}],
                          [("ben", "ana", 2000)])
    assert net == {"ana": 12_000 - 6000 - 1000 - 2000, "ben": -7000 + 2000, "cy": 2000}
    assert sum(net.values()) == 0


def test_settling_up_takes_the_fewest_payments_it_can():
    net = {"ana": 5000, "ben": -3000, "cy": -2000}
    assert splits.settle(net, ORDER) == [("ben", "ana", 3000), ("cy", "ana", 2000)]
    assert splits.settle({"ana": 0, "ben": 0}, ORDER) == []


@pytest.mark.parametrize("seed", range(40))
def test_settling_up_squares_everyone_in_at_most_n_minus_one_payments(seed):
    rng = random.Random(seed)
    people = ORDER + ["eve", "fin"]
    raw = {p: rng.randint(-10_000, 10_000) for p in people[:-1]}
    raw[people[-1]] = -sum(raw.values())
    payments = splits.settle(raw, people)
    after = dict(raw)
    for a, b, cents in payments:
        assert cents > 0
        after[a] += cents
        after[b] -= cents
    assert all(v == 0 for v in after.values())
    assert len(payments) <= sum(1 for v in raw.values() if v != 0) - 1


def test_settling_up_is_the_same_whatever_order_balances_come_in():
    net = {"ana": 3000, "ben": 3000, "cy": -3000, "dee": -3000}
    results = {tuple(splits.settle(dict(p), ORDER)) for p in itertools.permutations(net.items())}
    assert len(results) == 1
