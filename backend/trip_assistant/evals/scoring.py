"""Scoring an answer against its case: every expected fact present, nothing forbidden, and no place link left that
points at a place the trip doesn't have (the agent strips those, so one surviving here is a bug)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from trip_assistant.agent.links import LINK
from trip_assistant.evals.cases import Case, Expectation


@dataclass
class Score:
    passed: bool
    missing: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    bad_links: list[str] = field(default_factory=list)


_TYPOGRAPHY = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u202f": " ",
                              "\u00a0": " ", "\u2009": " ", "\u2011": "-", "\u2013": "-", "\u2014": "-"})


def normalize(text: str) -> str:
    """Curly quotes, no-break and thin spaces and typographic dashes (models write them) as plain characters."""
    return text.translate(_TYPOGRAPHY).casefold()


def _missing(expectations: Sequence[Expectation], text: str) -> list[str]:
    missing = []
    for expectation in expectations:
        options = expectation if isinstance(expectation, tuple) else (expectation,)
        if not any(normalize(option) in text for option in options):
            missing.append(" | ".join(options[:4]) + (" | …" if len(options) > 4 else ""))
    return missing


def score(case: Case, answer: str, known_place_ids: set[str], change_log: Sequence[str] = ()) -> Score:
    text = normalize(LINK.sub(lambda m: m.group(2), answer))  # links read as their names
    missing = _missing(case.expect, text)
    if case.change is None and change_log and not case.may_propose:
        missing.append(f"no change proposed (proposed: {list(change_log)})")
    elif case.change is not None:
        if not change_log:
            missing.append("a proposed change")
        else:
            missing += [f"change log: {m}" for m in _missing(case.change, normalize(" ".join(change_log)))]
    forbidden = [word for word in case.forbid if normalize(word) in text]
    bad_links = [m.group(1) for m in LINK.finditer(answer) if m.group(1) not in known_place_ids]
    return Score(passed=not (missing or forbidden or bad_links), missing=missing, forbidden=forbidden,
                 bad_links=bad_links)
