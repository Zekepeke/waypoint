"""A trip's shared expenses and paying each other back (Story S3-6). Money is in whole US cents."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import Field, StringConstraints, model_validator

from app.schemas.budget import TripCostEstimate
from app.schemas.trips import AlbumLocation, _CamelModel

SplitMode = Literal["equal", "amounts", "percent", "items"]
ExpenseCategory = Literal["food", "lodging", "transport", "activities", "shopping", "other"]
PayMethod = Literal["venmo", "paypal", "other"]
MAX_CENTS = 10_000_000  # $100,000: no single trip expense is more
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ReceiptItemIn(_CamelModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    price_cents: int = Field(ge=-MAX_CENTS, le=MAX_CENTS)  # a discount is negative
    member_ids: list[str] = Field(default_factory=list, max_length=50)


class ExpenseIn(_CamelModel):
    """An expense to add or save. Split by `split_mode`: `participants` (equal), `amounts` (cents each), `percents`
    (each person's percentage) or `items` with `tax_cents` and `tip_cents` (an itemized receipt)."""

    title: Title
    category: ExpenseCategory = "other"
    amount_cents: int = Field(gt=0, le=MAX_CENTS)
    paid_by: str = Field(min_length=1, max_length=128)
    split_mode: SplitMode = "equal"
    participants: list[str] = Field(default_factory=list, max_length=50)
    amounts: dict[str, int] = Field(default_factory=dict)
    percents: dict[str, float] = Field(default_factory=dict)
    items: list[ReceiptItemIn] = Field(default_factory=list, max_length=200)
    tax_cents: int = Field(default=0, ge=0, le=MAX_CENTS)
    tip_cents: int = Field(default=0, ge=0, le=MAX_CENTS)
    merchant: Optional[str] = Field(default=None, max_length=120)
    # Which trip day it was and where, like a journal entry: logged from a stop, or picked on the form.
    day: Optional[int] = Field(default=None, ge=1, le=366)
    location: Optional[AlbumLocation] = None

    @model_validator(mode="after")
    def _has_its_split(self) -> "ExpenseIn":
        if len(self.amounts) > 50 or len(self.percents) > 50:
            raise ValueError("Too many people in the split.")
        return self


class ReceiptItemOut(_CamelModel):
    name: str
    price_cents: int
    member_ids: list[str]


class ExpenseOut(_CamelModel):
    id: str
    title: str
    category: ExpenseCategory = "other"
    amount_cents: int
    paid_by: str
    split_mode: SplitMode = "equal"
    # What each person owes of it, worked out when it was saved: the split, in cents, adding up to amount_cents.
    shares: dict[str, int] = Field(default_factory=dict)
    # As entered, so the form can open it again the way it was split.
    participants: list[str] = Field(default_factory=list)
    amounts: dict[str, int] = Field(default_factory=dict)
    percents: dict[str, float] = Field(default_factory=dict)
    items: list[ReceiptItemOut] = Field(default_factory=list)
    tax_cents: int = 0
    tip_cents: int = 0
    merchant: Optional[str] = None
    day: Optional[int] = None
    location: Optional[AlbumLocation] = None
    # Names as they were when it was saved, so someone who's since left the trip still shows by name.
    usernames: dict[str, str] = Field(default_factory=dict)
    created_by: str
    created_at: datetime
    updated_at: Optional[datetime] = None
    can_edit: bool = False  # for the caller: they added it, paid for it, or own the trip


class ReceiptLine(_CamelModel):
    """A line read off a receipt: what it was and what it added to the bill (negative for a discount)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    quantity: Optional[float] = None
    price_cents: Optional[int] = Field(default=None, ge=-MAX_CENTS, le=MAX_CENTS)


ReceiptFlag = Literal["unreadable", "items_dont_match_subtotal", "total_mismatch", "not_usd"]


class ReceiptRead(_CamelModel):
    """A receipt as read (POST /trips/{id}/receipts/read), for the member to check and split. Nothing is saved."""

    merchant: Optional[str] = None
    date: Optional[str] = None
    currency: Optional[str] = None
    items: list[ReceiptLine] = Field(default_factory=list)
    subtotal_cents: Optional[int] = None
    tax_cents: int = 0
    tip_cents: int = 0
    total_cents: Optional[int] = None
    # What doesn't add up, for the review screen to point out (the receipt is never refused for it).
    flags: list[ReceiptFlag] = Field(default_factory=list)


class SettlementIn(_CamelModel):
    """Marking a payment back as made: `from_uid` paid `to_uid` this much."""

    from_uid: str = Field(min_length=1, max_length=128)
    to_uid: str = Field(min_length=1, max_length=128)
    amount_cents: int = Field(gt=0, le=MAX_CENTS)
    method: PayMethod = "other"


class SettlementOut(_CamelModel):
    id: str
    from_uid: str
    to_uid: str
    amount_cents: int
    method: PayMethod = "other"
    usernames: dict[str, str] = Field(default_factory=dict)
    created_by: str
    created_at: datetime
    can_undo: bool = False  # for the caller: either side of it, whoever marked it, or the trip's owner


class PayLinks(_CamelModel):
    venmo: Optional[str] = None
    paypal: Optional[str] = None
    note: str = ""  # the trip note: in the Venmo link, and for copying into PayPal (which can't take one)


class Payment(_CamelModel):
    """A payment that settles a balance: `from_uid` pays `to_uid`."""

    from_uid: str
    from_username: Optional[str] = None
    to_uid: str
    to_username: Optional[str] = None
    amount_cents: int
    links: PayLinks = PayLinks()


class Balance(_CamelModel):
    user_id: str
    username: Optional[str] = None
    net_cents: int  # positive: owed this much; negative: owes it
    paid_cents: int = 0
    share_cents: int = 0  # their part of the expenses
    former_member: bool = False


class BudgetMember(_CamelModel):
    user_id: str
    username: Optional[str] = None
    photo_url: Optional[str] = None
    role: str = "editor"
    venmo: Optional[str] = None
    paypal: Optional[str] = None


class GroupBudgetOut(_CamelModel):
    """Everything on a trip's Budget page (GET /trips/{id}/budget)."""

    trip_id: str
    trip_name: str = ""
    estimate: TripCostEstimate
    members: list[BudgetMember] = Field(default_factory=list)
    expenses: list[ExpenseOut] = Field(default_factory=list)
    settlements: list[SettlementOut] = Field(default_factory=list)
    balances: list[Balance] = Field(default_factory=list)
    payments: list[Payment] = Field(default_factory=list)  # the fewest payments that settle everyone up
    spent_cents: int = 0  # every expense, together
    my_share_cents: int = 0  # the caller's part of the expenses
    my_paid_cents: int = 0
    my_net_cents: int = 0
