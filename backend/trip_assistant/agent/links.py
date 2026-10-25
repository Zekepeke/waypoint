"""Place links in answers: [[place:PLACE_ID|Name]], which the trip page turns into a link to the place's card and
map pin. A link is kept only if its id is one the trip's data or this conversation's tool results actually
contain; anything else (a made-up or mistyped id) is reduced to the plain name, so a link never points nowhere."""

from __future__ import annotations

import re
from collections.abc import Iterable

LINK = re.compile(r"\[\[place:([^|\]\s]+)\|([^\]]+)\]\]")
# An id written out instead of linked: "(place_id osm_N123)", "(place ID: p_orsay)".
_BARE_ID = re.compile(r"\s*\(\s*place[_ ]id[:\s]+[^)\s]+\s*\)", re.IGNORECASE)
_RESULT_ID = re.compile(r'"place_id":"([^"]+)"')


def ids_in_tool_result(content: str) -> set[str]:
    """place_ids in a tool's compact JSON result."""
    return set(_RESULT_ID.findall(content))


def ids_in_links(texts: Iterable[str]) -> set[str]:
    return {match.group(1) for text in texts for match in LINK.finditer(text)}


def clean_links(text: str, known_ids: set[str]) -> str:
    """Unknown ids' links become plain names; ids written out in the text are dropped (they mean nothing to a
    traveler)."""
    return LINK.sub(lambda m: m.group(0) if m.group(1) in known_ids else m.group(2), _BARE_ID.sub("", text))
