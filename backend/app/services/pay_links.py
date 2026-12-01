"""Paying a trip member back through Venmo or PayPal (Story S3-6): a link that opens the app with the amount, and the
trip note where the service allows one. No payment goes through Waypoint, and no key is needed.

- Venmo: https://venmo.com/{username}?txn=pay&amount=12.34&note=... (opens the Venmo app on a phone, the site on a
  computer), with the amount and the note filled in.
- PayPal: https://paypal.me/{name}/12.34USD. PayPal.me takes the amount but not a note, so the note is handed back
  separately for the page to copy.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import quote, urlencode

from app.schemas.expenses import PayLinks
from app.schemas.users import PaymentHandles

NOTE_LIMIT = 120


def note_for(trip_name: str) -> str:
    name = " ".join((trip_name or "our trip").split())
    return f"{name} (Waypoint)"[:NOTE_LIMIT]


def _amount(cents: int) -> str:
    return f"{cents / 100:.2f}"


def venmo_link(username: str, cents: int, note: str) -> str:
    query = urlencode({"txn": "pay", "amount": _amount(cents), "note": note}, quote_via=quote)
    return f"https://venmo.com/{quote(username, safe='')}?{query}"


def paypal_link(name: str, cents: int) -> str:
    return f"https://paypal.me/{quote(name, safe='')}/{_amount(cents)}USD"


def links_for(handles: Optional[PaymentHandles], cents: int, trip_name: str) -> PayLinks:
    """The ways to pay `cents` to someone with these handles (none when they haven't saved any)."""
    note = note_for(trip_name)
    if handles is None or cents <= 0:
        return PayLinks(note=note)
    return PayLinks(
        venmo=venmo_link(handles.venmo, cents, note) if handles.venmo else None,
        paypal=paypal_link(handles.paypal, cents) if handles.paypal else None,
        note=note,
    )
