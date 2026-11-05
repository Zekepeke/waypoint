"""pytest plugin for scripts/story_tests.py: writes each test's outcome and a one-sentence description to the JSON
file named by $STORY_REPORT. The description is the test's docstring (first line) or, without one, its name made
into a sentence. Loaded with `-p story_report_plugin` and scripts/ on PYTHONPATH."""

from __future__ import annotations

import json
import os
import re
from typing import Optional

import pytest

# Words a test name spells in lower case that read better as written.
_WORDS = {"mb": "MB", "pdf": "PDF", "pdfs": "PDFs", "ics": ".ics", "api": "API", "tomtom": "TomTom", "groq": "Groq",
          "json": "JSON", "url": "URL", "png": "PNG", "llm": "LLM", "sse": "SSE",
          "doesnt": "doesn't", "isnt": "isn't", "cant": "can't", "wont": "won't", "dont": "don't", "didnt": "didn't",
          "arent": "aren't", "whats": "what's", "theres": "there's", "thats": "that's"}

# Phrases a name can't spell: possessives and hyphens.
_PHRASES = [("utc", "UTC"), ("calendars zone", "calendar's zone"), ("pdfs text", "PDF's text"),
            ("trip pages tracker", "trip page's tracker"), ("long trips later", "long trip's later"),
            ("trips ", "trip's "), ("plans own", "plan's own"), ("elses", "else's"),
            ("members conversation", "member's conversation"), ("tools instructions", "tool's instructions"),
            ("tools results", "tools' results"), ("its told", "it's told"), ("if its closed", "if it's closed"),
            ("day its closed", "day it's closed"), ("last nights", "last night's"), ("days stop", "day's stop"),
            ("travelers local", "traveler's local"), ("must visit", "must-visit"), ("read only", "read-only"),
            ("all day", "all-day"), ("swapped in", "swapped-in"), ("osm only", "OSM-only"),
            ("openai shape", "OpenAI's format"), ("non member", "non-member"), ("where i am", "where I am")]

_descriptions: dict[str, tuple[str, str]] = {}  # nodeid -> (file, description)
_outcomes: dict[str, str] = {}
_order: list[str] = []


def sentence(name: str) -> str:
    words = [_WORDS.get(w, w) for w in re.sub(r"^test_", "", name).split("_") if w]
    text = " ".join(words)
    for plain, written in _PHRASES:
        text = re.sub(rf"(?i)\b{re.escape(plain)}", lambda _: written, text)
    return (text[:1].upper() + text[1:] + ".") if text else name


def describe(item: pytest.Item) -> str:
    doc: Optional[str] = getattr(getattr(item, "function", None), "__doc__", None)
    if doc and doc.strip():
        return " ".join(doc.strip().split("\n\n")[0].split())
    return sentence(getattr(item, "originalname", None) or item.name)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        _descriptions[item.nodeid] = (item.nodeid.split("::")[0].rsplit("/", 1)[-1], describe(item))
        _order.append(item.nodeid)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.failed:
        _outcomes[report.nodeid] = "failed"
    elif report.skipped and _outcomes.get(report.nodeid) != "failed":
        _outcomes[report.nodeid] = "skipped"
    elif report.when == "call" and report.passed and report.nodeid not in _outcomes:
        _outcomes[report.nodeid] = "passed"


def pytest_sessionfinish(session: pytest.Session) -> None:
    path = os.environ.get("STORY_REPORT")
    if not path:
        return
    tests = [{"file": _descriptions[n][0], "description": _descriptions[n][1], "id": n,
              "outcome": _outcomes.get(n, "not run")} for n in _order]
    with open(path, "w") as out:
        json.dump(tests, out)
