"""Paying a trip member back (Story S3-6): Venmo and PayPal links with the amount (and the trip note where the
service takes one), and the handles members save on their profile."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import ValidationError

from app.schemas.users import PaymentHandles
from app.services import pay_links


def test_a_venmo_link_fills_in_the_amount_and_the_trip_note():
    url = pay_links.venmo_link("alex-k", 4210, "Lisbon & Porto (Waypoint)")
    parsed = urlparse(url)
    assert parsed.scheme == "https" and parsed.netloc == "venmo.com" and parsed.path == "/alex-k"
    assert parse_qs(parsed.query) == {"txn": ["pay"], "amount": ["42.10"], "note": ["Lisbon & Porto (Waypoint)"]}


def test_a_paypal_link_has_the_amount_and_the_note_is_handed_back_to_copy():
    links = pay_links.links_for(PaymentHandles(paypal="alexk"), 1999, "Rome")
    assert links.paypal == "https://paypal.me/alexk/19.99USD"
    assert links.venmo is None and links.note == "Rome (Waypoint)"


def test_no_handles_no_links():
    links = pay_links.links_for(None, 1000, "Rome")
    assert links.venmo is None and links.paypal is None and links.note


def test_handles_are_tidied_as_typed():
    handles = PaymentHandles(venmo="@alex_k", paypal="https://paypal.me/AlexK/")
    assert (handles.venmo, handles.paypal) == ("alex_k", "AlexK")
    assert PaymentHandles(venmo="  ", paypal="").model_dump() == {"venmo": None, "paypal": None}


@pytest.mark.parametrize("field,value", [("venmo", "abc"), ("venmo", "has space"), ("venmo", "x" * 31),
                                         ("paypal", "a-b"), ("paypal", "x" * 21)])
def test_handles_that_cant_be_real_are_refused(field, value):
    with pytest.raises(ValidationError):
        PaymentHandles(**{field: value})
