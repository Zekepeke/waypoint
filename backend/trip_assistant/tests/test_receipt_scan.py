"""Reading a receipt for the group budget (Sprint 3, Story 6): the assistant's file reading with a receipt prompt,
amounts in cents, what doesn't add up flagged (never refused), and the route's roles and errors. Nothing is saved.

Kept beside the assistant's tests for their harness (the real app, the model scripted)."""

from __future__ import annotations

import pytest

from app.services.receipt_scan import _cents, parse_receipt
from trip_assistant.llm.types import BUSY_MESSAGE, LLMBusy, LLMUnavailable
from trip_assistant.tests.helpers import EDITOR, OUTSIDER, TRIP_ID, Harness
from trip_assistant.tests.test_attachments import make_pdf, make_png

URL = f"/trips/{TRIP_ID}/receipts/read"

TABERNA = {
    "merchant": "Taberna da Rua", "date": "2026-11-03", "currency": "USD",
    "items": [{"title": "Pasta", "quantity": 1, "price": 20}, {"title": "Salad", "price": "10.00"},
              {"title": "Bread", "price": 6}],
    "subtotal": 36, "tax": 3.6, "tip": 7.2, "total": 46.8,
}


def _answer(**changes: object) -> str:
    import json
    return json.dumps({**TABERNA, **changes})


def test_reads_items_tax_tip_and_total_in_cents() -> None:
    read = parse_receipt(_answer())
    assert [(i.name, i.price_cents) for i in read.items] == [("Pasta", 2000), ("Salad", 1000), ("Bread", 600)]
    assert (read.subtotal_cents, read.tax_cents, read.tip_cents, read.total_cents) == (3600, 360, 720, 4680)
    assert read.merchant == "Taberna da Rua" and read.flags == []


def test_a_receipt_that_doesnt_add_up_is_flagged_not_refused() -> None:
    read = parse_receipt(_answer(total=50))
    assert read.flags == ["total_mismatch"] and len(read.items) == 3
    read = parse_receipt(_answer(subtotal=40, total=50.8))
    assert "items_dont_match_subtotal" in read.flags


def test_a_few_cents_of_rounding_in_the_items_is_fine() -> None:
    assert parse_receipt(_answer(subtotal=36.04, total=46.84)).flags == []


def test_another_currency_and_an_empty_read_are_flagged() -> None:
    assert parse_receipt(_answer(currency="eur")).flags == ["not_usd"]
    assert parse_receipt(_answer(items=[])).flags == ["unreadable"]


def test_bad_lines_are_dropped_and_a_discount_kept() -> None:
    read = parse_receipt(_answer(items=[{"title": "Pasta", "price": "twenty"}, {"price": 5},
                                        {"title": "Happy hour", "price": -4}, {"title": "Wine", "price": "$1,204.00"}]))
    assert [(i.name, i.price_cents) for i in read.items] == [("Happy hour", -400), ("Wine", 120400)]


def test_without_a_subtotal_the_items_are_checked_against_the_total() -> None:
    assert parse_receipt(_answer(subtotal=None)).flags == []
    assert parse_receipt(_answer(subtotal=None, total=40)).flags == ["total_mismatch"]


# ---- the route ----



@pytest.mark.parametrize(("printed", "cents"), [
    ("12.50", 1250), (12.5, 1250), ("$1,204.00", 120400), (-3, -300), ("about ten", None), (None, None),
    (True, None), (10**9, None),
])
def test_amounts_are_read_as_printed_and_nonsense_is_dropped(printed: object, cents: object) -> None:
    assert _cents(printed) == cents


def test_missing_tax_and_tip_are_zero_and_never_negative() -> None:
    read = parse_receipt(_answer(tax=None, tip=-2, total=36))
    assert (read.tax_cents, read.tip_cents) == (0, 0)
    assert read.flags == []

def test_a_member_reads_a_receipt_photo(harness: Harness) -> None:
    harness.as_user(EDITOR)
    harness.reader.answers = [TABERNA]
    response = harness.client.post(URL, files={"file": ("receipt.png", make_png(), "image/png")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totalCents"] == 4680 and [i["priceCents"] for i in body["items"]] == [2000, 1000, 600]
    [call] = harness.reader.calls
    assert call.image_data_url is not None and "receipt" in call.system


def test_a_pdf_receipt_is_read_as_text(harness: Harness) -> None:
    harness.as_user(EDITOR)
    harness.reader.answers = [TABERNA]
    response = harness.client.post(URL, files={"file": ("r.pdf", make_pdf(["Taberna da Rua", "Pasta 20.00"]),
                                                        "application/pdf")})
    assert response.status_code == 200
    assert "Taberna da Rua" in harness.reader.calls[0].text


def test_someone_not_on_the_trip_cant_read_receipts_for_it(harness: Harness) -> None:
    harness.as_user(OUTSIDER)
    response = harness.client.post(URL, files={"file": ("receipt.png", make_png(), "image/png")})
    assert response.status_code in (403, 404)
    assert harness.reader.calls == []


def test_a_busy_model_says_its_busy(harness: Harness) -> None:
    harness.reader.answers = [LLMBusy(17)]
    response = harness.client.post(URL, files={"file": ("receipt.png", make_png(), "image/png")})
    assert response.status_code == 503
    assert response.json()["error"]["message"] == BUSY_MESSAGE


def test_a_failed_model_names_the_receipt(harness: Harness) -> None:
    harness.reader.answers = [LLMUnavailable("down")]
    response = harness.client.post(URL, files={"file": ("receipt.png", make_png(), "image/png")})
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "We couldn't read the receipt right now. Please try again in a minute."


@pytest.mark.parametrize("name,data,kind", [("event.ics", b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",
                                             "text/calendar"), ("notes.pdf", b"just some text", "application/pdf")])
def test_files_that_arent_receipts_are_refused(harness: Harness, name: str, data: bytes, kind: str) -> None:
    response = harness.client.post(URL, files={"file": (name, data, kind)})
    assert response.status_code == 415
    assert harness.reader.calls == []


def test_no_file_is_a_validation_error(harness: Harness) -> None:
    assert harness.client.post(URL, data={"x": "y"}).status_code == 422
