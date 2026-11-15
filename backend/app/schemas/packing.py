"""The group packing list's API shapes (Sprint 3, Story 4; routers/packing.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.services.packing_rules import PackingCategory

# Which section an item is in: "everyone" (each member packs their own), one member's uid (they bring it), one of the
# members' own sections (its id, "g_..."), or None (nobody yet).
EVERYONE = "everyone"
UNASSIGNED = "unassigned"  # the Not assigned section, as a section key (DELETE .../sections/unassigned)
SECTION_PREFIX = "g_"
MAX_ITEMS = 200  # a list this long is plenty, and keeps its one Firestore doc small
MAX_SECTIONS = 20


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PackingItemOut(_CamelModel):
    id: str
    name: str
    category: PackingCategory
    quantity: int
    source: Literal["suggested", "custom"]
    rule_key: Optional[str] = None
    reason: Optional[str] = None  # why it was suggested ("Rain likely on Day 2 (60% chance)")
    assignee: Optional[str] = None  # "everyone", a current member's uid, a section's id, or None
    # Who checked it off, and when. On an "everyone" item each member checks their own; any other item is packed
    # once anyone checks it. Current members only.
    packed_by: dict[str, datetime] = Field(default_factory=dict)
    created_by: Optional[str] = None
    updated_at: Optional[datetime] = None


class PackingGeneration(_CamelModel):
    """What the last generate call changed, for a "3 new suggestions" note."""

    added: int = 0
    updated: int = 0
    removed: int = 0


class PackingSectionOut(_CamelModel):
    id: str
    name: str
    created_by: Optional[str] = None


class PackingListOut(_CamelModel):
    items: list[PackingItemOut] = Field(default_factory=list)  # by category, then the order they were suggested or added
    sections: list[PackingSectionOut] = Field(default_factory=list)  # members' own sections, in the order made
    generated_at: Optional[datetime] = None  # None until suggestions were first generated
    generated_for_version: Optional[int] = None  # the trip's version they were generated from
    trip_version: int = 0
    # When the list last changed. Members' pages also get it from Firestore, and drop snapshots older than this.
    updated_at: Optional[datetime] = None
    # The trip changed since the suggestions were made: regenerating may add some.
    stale: bool = False
    generation: Optional[PackingGeneration] = None  # set only on the response to a generate call


def _clean_name(value: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("Give the item a name.")
    return cleaned


class PackingItemCreate(_CamelModel):
    name: str = Field(min_length=1, max_length=80)
    category: PackingCategory = "Misc"
    quantity: int = Field(default=1, ge=1, le=99)
    assignee: Optional[str] = Field(default=None, max_length=128)

    _name = field_validator("name")(_clean_name)


class PackingItemUpdate(_CamelModel):
    """Only the fields sent change; send "assignee": null to unassign."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    category: Optional[PackingCategory] = None
    quantity: Optional[int] = Field(default=None, ge=1, le=99)
    assignee: Optional[str] = Field(default=None, max_length=128)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _clean_name(value)


class PackedUpdate(_CamelModel):
    packed: bool


class PackingItemsRemove(_CamelModel):
    """Several items at once (a whole category of a section). Ids no longer on the list are skipped."""

    item_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]] = Field(min_length=1, max_length=MAX_ITEMS)


class PackingSectionCreate(_CamelModel):
    name: str = Field(min_length=1, max_length=40)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Give the section a name.")
        return cleaned
