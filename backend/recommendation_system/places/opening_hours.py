"""OpenStreetMap opening_hours -> opening periods (day 0 = Sunday), the shape Place.is_open_for reads.

Covers the forms that make up nearly all real tags: "24/7", weekday ranges and lists ("Mo-Fr", "Sa,Su"),
several time spans per day ("10:00-14:00,16:00-20:00"), spans past midnight ("18:00-02:00", "17:00-24:00+"),
"off"/"closed", and later rules overriding earlier ones for the days they name. Rules limited to months,
dates, weeks or holidays are skipped (we plan ordinary weeks), and anything unreadable returns None, which
the scheduler treats as "always open" rather than dropping the place.
"""

from __future__ import annotations

import re
from typing import Any, Optional

# OSM weekday -> day number with Sunday = 0.
_DAYS = {"Su": 0, "Mo": 1, "Tu": 2, "We": 3, "Th": 4, "Fr": 5, "Sa": 6}
_ORDER = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]  # OSM ranges run Monday-first ("Fr-Mo" wraps)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SUN = {"sunrise": 6 * 60, "sunset": 21 * 60, "dawn": 6 * 60, "dusk": 21 * 60}  # rough, but never too strict

_TIME = r"(?:\d{1,2}:\d{2}|sunrise|sunset|dawn|dusk)"
_SPAN = re.compile(rf"^({_TIME})\s*-\s*({_TIME})\+?$")
_DAY_TOKEN = re.compile(r"^(Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(Mo|Tu|We|Th|Fr|Sa|Su))?$")


def _minutes(token: str) -> int:
    if token in _SUN:
        return _SUN[token]
    hours, minutes = token.split(":")
    return int(hours) * 60 + int(minutes)


def _days(selector: str) -> Optional[list[int]]:
    """'Mo-Fr,Su' -> [1, 2, 3, 4, 5, 0]. None if the selector isn't plain weekdays."""
    days: list[int] = []
    for part in selector.split(","):
        part = part.strip()
        if part == "PH" or part == "SH":
            continue  # holidays: not part of an ordinary week
        match = _DAY_TOKEN.match(part)
        if not match:
            return None
        first, last = match.group(1), match.group(2) or match.group(1)
        i, j = _ORDER.index(first), _ORDER.index(last)
        span = _ORDER[i:j + 1] if i <= j else _ORDER[i:] + _ORDER[:j + 1]
        days.extend(_DAYS[d] for d in span)
    return days


def _spans(text: str) -> Optional[list[tuple[int, int]]]:
    """'10:00-14:00,16:00-20:00' -> [(600, 840), (960, 1200)]. An end at or before the start runs past midnight."""
    spans: list[tuple[int, int]] = []
    for part in text.split(","):
        match = _SPAN.match(part.strip())
        if not match:
            return None
        start, end = _minutes(match.group(1)), _minutes(match.group(2))
        if end <= start:
            end += 24 * 60
        spans.append((start, end))
    return spans


def _rule(rule: str) -> Optional[tuple[list[int], list[tuple[int, int]]]]:
    """One ';'-separated rule -> (days it sets, their spans; [] = closed). None to skip the rule."""
    commented = '"' in rule
    rule = re.sub(r'"[^"]*"', "", rule).strip()  # comments
    if not rule:
        return None
    if any(m in rule for m in _MONTHS) or re.search(r"\bweek\b|\b\d{4}\b|easter", rule):
        return None
    closed = bool(re.search(r"\b(off|closed)\b", rule))
    rule = re.sub(r"\b(off|closed|open)\b", "", rule).strip()
    match = re.match(r"^((?:(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH)(?:\s*-\s*(?:Mo|Tu|We|Th|Fr|Sa|Su))?\s*,?\s*)+)(.*)$", rule)
    if match:
        days = _days(match.group(1).strip().rstrip(","))
        times = match.group(2).strip()
    else:
        if closed and commented:
            # 'off "Thanksgiving, Christmas Day"': an exception the comment names, not a week closed every day
            return None
        days, times = list(range(7)), rule
    if days is None:
        return None
    if closed:
        return days, []
    if not times:
        return days, [(0, 24 * 60)]  # "Mo-Fr" alone: open those days
    spans = _spans(times)
    return (days, spans) if spans is not None else None


def parse_opening_hours(value: Optional[str]) -> Optional[list[dict[str, Any]]]:
    if not value:
        return None
    value = value.strip()
    if value in ("24/7", "Mo-Su 00:00-24:00", "00:00-24:00"):
        return [{"open": {"day": 0, "hour": 0, "minute": 0}}]
    week: dict[int, list[tuple[int, int]]] = {}
    understood = False
    for raw in re.split(r";|\|\|", value):
        parsed = _rule(raw)
        if parsed is None:
            continue
        understood = True
        days, spans = parsed
        for day in days:
            week[day] = list(spans)  # a later rule replaces what earlier ones said about its days
    if not understood:
        return None
    if all(week.get(d) == [(0, 24 * 60)] for d in range(7)):
        return [{"open": {"day": 0, "hour": 0, "minute": 0}}]
    periods = []
    for day in sorted(week):
        for start, end in week[day]:
            close_day = (day + end // (24 * 60)) % 7
            end_in_day = end % (24 * 60)
            periods.append({
                "open": {"day": day, "hour": start // 60, "minute": start % 60},
                "close": {"day": close_day, "hour": end_in_day // 60, "minute": end_in_day % 60},
            })
    return periods


_OSM_DAY = {0: "Su", 1: "Mo", 2: "Tu", 3: "We", 4: "Th", 5: "Fr", 6: "Sa"}


def _clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def format_opening_hours(periods: Optional[list[dict[str, Any]]]) -> Optional[str]:
    """Periods back to an OSM opening_hours string ("Mo-Fr 09:00-18:00; Sa 10:00-14:00; Su off"), for hours that
    came from another source: the trip page shows it and parse_opening_hours reads it back to the same periods.
    Weekdays with the same spans are grouped Monday-first; a weekday with none is written "off"."""
    if periods is None:
        return None
    if any(p.get("close") is None for p in periods if p.get("open")):
        return "24/7"
    spans: dict[int, list[str]] = {day: [] for day in range(7)}
    for period in sorted(periods, key=lambda p: (p["open"].get("day", 0), p["open"].get("hour", 0), p["open"].get("minute", 0))):
        opened, closed = period["open"], period["close"]
        start = opened.get("hour", 0) * 60 + opened.get("minute", 0)
        end = closed.get("hour", 0) * 60 + closed.get("minute", 0)
        end_label = "24:00" if end == 0 and closed.get("day") != opened.get("day") else _clock(end)
        spans[opened.get("day", 0)].append(f"{_clock(start)}-{end_label}")
    rules: list[str] = []
    order = [_DAYS[d] for d in _ORDER]  # Monday first
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and spans[order[j + 1]] == spans[order[i]]:
            j += 1
        days = _OSM_DAY[order[i]] if i == j else f"{_OSM_DAY[order[i]]}-{_OSM_DAY[order[j]]}"
        times = ",".join(spans[order[i]]) or "off"
        rules.append(f"{days} {times}")
        i = j + 1
    return "; ".join(rules)
