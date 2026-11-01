"""Place links in answers: [[place:PLACE_ID|Name]], which the trip page turns into a link to the place's card and
map pin. A link is kept only if its id is one the trip's data or this conversation's tool results actually
contain; anything else (a made-up or mistyped id) is reduced to the plain name, so a link never points nowhere.

The model doesn't link every place it names (it writes **Escribà** or just the name, seen 2026-10-30), so after the
answer, names of places the itinerary or this turn's tools returned are linked here as well: in code, every time,
for no extra tokens.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping

LINK = re.compile(r"\[\[place:([^|\]\s]+)\|([^\]]+)\]\]")
# An id written out instead of linked: "(place_id osm_N123)", "(place ID: p_orsay)".
_BARE_ID = re.compile(r"\s*\(\s*place[_ ]id[:\s]+[^)\s]+\s*\)", re.IGNORECASE)
_RESULT_ID = re.compile(r'"place_id":"([^"]+)"')
# Every view puts a place's name right after its id ({"place_id":"osm_N1","name":"Café Léon",...}).
_RESULT_PLACE = re.compile(r'"place_id":"([^"]+)","name":"((?:[^"\\]|\\.)*)"')
MIN_LINKED_NAME = 4  # shorter names ("Bar") are too likely to be ordinary words
# Models write names with no-break and thin spaces and typographic hyphens ("Sainte‑Chapelle" with U+2011): a name
# matches whichever it's written with.
_SPACES = "\u00a0\u202f\u2009\u2007"
_DASHES = "\u2010\u2011\u2012\u2013\u2014"
_PLAIN = str.maketrans({**{c: " " for c in _SPACES}, **{c: "-" for c in _DASHES}})


def _norm(name: str) -> str:
    return name.translate(_PLAIN).casefold()


def _name_pattern(name: str) -> str:
    return "".join(rf"[\s{_SPACES}]+" if c == " " else rf"[-{_DASHES}]" if c == "-" else re.escape(c) for c in name)


def ids_in_tool_result(content: str) -> set[str]:
    """place_ids in a tool's compact JSON result."""
    return set(_RESULT_ID.findall(content))


def ids_in_links(texts: Iterable[str]) -> set[str]:
    return {match.group(1) for text in texts for match in LINK.finditer(text)}


def clean_links(text: str, known_ids: set[str]) -> str:
    """Unknown ids' links become plain names; ids written out in the text are dropped (they mean nothing to a
    traveler)."""
    return LINK.sub(lambda m: m.group(0) if m.group(1) in known_ids else m.group(2), _BARE_ID.sub("", text))


def names_in_tool_result(content: str) -> dict[str, str]:
    """name -> place_id for each place in a tool's compact JSON result (read from the text, so a result cut off at
    the size cap still gives the places before the cut)."""
    found: dict[str, str] = {}
    for place_id, raw in _RESULT_PLACE.findall(content):
        try:
            found[json.loads(f'"{raw}"')] = place_id
        except json.JSONDecodeError:
            continue
    return found


def merge_names(names: dict[str, str | None], more: Mapping[str, str]) -> None:
    """Add `more` to `names`; a name two different places share maps to None (never linked: which one is meant?)."""
    for name, place_id in more.items():
        key = _norm(name)
        names[key] = place_id if names.get(key, place_id) == place_id else None


def link_names(text: str, names: Mapping[str, str | None]) -> str:
    """Link each plain mention of a known place's name (case-insensitive, whole words, the longest name first),
    outside existing links. Bold around a name is dropped: the link already stands out."""
    usable = {n: pid for n, pid in names.items() if pid and len(n) >= MIN_LINKED_NAME}
    if not usable:
        return text
    alternatives = "|".join(_name_pattern(n) for n in sorted(usable, key=len, reverse=True))
    mention = re.compile(rf"(\*\*)?(?<![\w|])({alternatives})(?![\w\]])(\*\*)?", re.IGNORECASE)

    def link(match: re.Match[str]) -> str:
        place_id = usable.get(re.sub(rf"[\s{_SPACES}]+", " ", _norm(match.group(2))))
        if place_id is None:
            return match.group(0)
        name = f"[[place:{place_id}|{match.group(2)}]]"
        if match.group(1) and match.group(3):
            return name
        return (match.group(1) or "") + name + (match.group(3) or "")

    parts: list[str] = []
    last = 0
    for existing in LINK.finditer(text):
        parts.append(mention.sub(link, text[last:existing.start()]))
        parts.append(existing.group(0))
        last = existing.end()
    parts.append(mention.sub(link, text[last:]))
    return "".join(parts)
