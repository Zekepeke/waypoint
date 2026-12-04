from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional

import re

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, StringConstraints, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.schemas.flights import sync_preferred_airlines
from app.schemas.trips import PlaceItem
from app.services.content_filter import allowed_username

# Doc ids may not contain "/", be "." / "..", or match __.*__, so the first
# character must be alphanumeric and only [a-z0-9_] is allowed after it.
USERNAME_PATTERN = r"^[a-z0-9][a-z0-9_]{2,19}$"

AuthProvider = Literal["password", "google.com"]


def _normalize_username(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


Username = Annotated[
    str,
    BeforeValidator(_normalize_username),
    StringConstraints(pattern=USERNAME_PATTERN),
    AfterValidator(allowed_username),  # no profanity or slurs (services/content_filter.py)
]


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UserPreferences(_CamelModel):
    styles: list[str] = []
    pacing: Optional[str] = None
    preferred_airline: Optional[str] = None  # the first of preferred_airlines
    preferred_airlines: list[str] = []
    accommodations: list[str] = []
    excluded_accommodations: list[str] = []
    temperature_unit: Optional[str] = None
    excluded_locations: list[PlaceItem] = []
    suggest_hotels: bool = True
    suggest_transport: bool = True
    excluded_styles: list[str] = []
    excluded_activities: list[str] = []
    excluded_airlines: list[str] = []

    @model_validator(mode="after")
    def _one_airline_or_several(self) -> "UserPreferences":
        self.preferred_airlines, self.preferred_airline = sync_preferred_airlines(
            self.preferred_airlines, self.preferred_airline)
        return self


_VENMO = re.compile(r"^[A-Za-z0-9_-]{5,30}$")
_PAYPAL = re.compile(r"^[A-Za-z0-9]{1,20}$")


class PaymentHandles(_CamelModel):
    """Where trip members can pay this traveler back (Story S3-6): a Venmo username and a PayPal.me name. Shown only
    to the people on their trips (GET /trips/{id}/budget), never in user search. Blank clears one."""

    venmo: Optional[str] = None
    paypal: Optional[str] = None

    @field_validator("venmo", mode="before")
    @classmethod
    def _venmo(cls, value: object) -> Optional[str]:
        text = str(value or "").strip().removeprefix("@").strip()
        if not text:
            return None
        if not _VENMO.match(text):
            raise ValueError("A Venmo username is 5 to 30 letters, numbers, hyphens or underscores.")
        return text

    @field_validator("paypal", mode="before")
    @classmethod
    def _paypal(cls, value: object) -> Optional[str]:
        text = str(value or "").strip()
        for prefix in ("https://", "http://", "www.", "paypal.me/", "PayPal.me/"):
            text = text.removeprefix(prefix)
        text = text.strip("/ ")
        if not text:
            return None
        if not _PAYPAL.match(text):
            raise ValueError("A PayPal.me name is up to 20 letters and numbers.")
        return text


class UserCreate(_CamelModel):
    """POST /user body. Email, provider and photo come from the verified token."""

    username: Username


class UserUpdate(_CamelModel):
    """PATCH /user/me body."""

    username: Optional[Username] = None
    preferences: Optional[UserPreferences] = None
    payment_handles: Optional[PaymentHandles] = None


class UserOut(_CamelModel):
    uid: str
    username: str
    email: str
    auth_provider: AuthProvider
    photo_url: Optional[str] = None
    created_at: datetime
    preferences: Optional[UserPreferences] = None
    payment_handles: PaymentHandles = PaymentHandles()


class UsernameAvailability(_CamelModel):
    username: str
    available: bool


class UserSearchResult(_CamelModel):
    """One match of GET /users/search. Deliberately no email: a search must not reveal it."""

    uid: str
    username: str
    invited: bool = False  # has a pending invite to the trip being searched from
