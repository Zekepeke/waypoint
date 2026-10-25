"""Scoring an answer against its case: every expected fact present, nothing forbidden, and no place link left that
points at a place the trip doesn't have (the agent strips those, so one surviving here is a bug)."""

from __future__ import annotations

from dataclasses import dataclass, field

from trip_assistant.agent.links import LINK
from trip_assistant.evals.cases import Case


@dataclass
class Score:
    passed: bool
    missing: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    bad_links: list[str] = field(default_factory=list)


def score(case: Case, answer: str, known_place_ids: set[str]) -> Score:
    text = LINK.sub(lambda m: m.group(2), answer).casefold()  # links read as their names
    missing = []
    for expectation in case.expect:
        options = expectation if isinstance(expectation, tuple) else (expectation,)
        if not any(option.casefold() in text for option in options):
            missing.append(" | ".join(options[:4]) + (" | …" if len(options) > 4 else ""))
    forbidden = [word for word in case.forbid if word.casefold() in text]
    bad_links = [m.group(1) for m in LINK.finditer(answer) if m.group(1) not in known_place_ids]
    return Score(passed=not (missing or forbidden or bad_links), missing=missing, forbidden=forbidden,
                 bad_links=bad_links)
