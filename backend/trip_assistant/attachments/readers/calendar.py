"""A .ics calendar file: each event is already structured (title, start, end, location), so no model reads it.

Times stay in the zone the event was written in: a booking made for a restaurant is written in the restaurant's time,
which is the itinerary's (its times are the destination's wall clock). A time given only in UTC is moved to the
calendar's own zone (X-WR-TIMEZONE) when it names one, else kept in UTC and marked so the assistant can say so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr
from icalendar import Calendar, Event

from app.errors import AttachmentUnreadable
from trip_assistant.attachments.models import MAX_ITEMS, AttachmentItem

_NOTES_CHARS = 300


@dataclass
class CalendarRead:
    items: list[AttachmentItem] = field(default_factory=list)
    text: str = ""
    note: Optional[str] = None


def _zone(name: object) -> Optional[ZoneInfo]:
    try:
        return ZoneInfo(str(name)) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _is_utc(moment: datetime) -> bool:
    return moment.tzinfo is not None and moment.utcoffset() == timedelta(0) and str(moment.tzinfo) in {"UTC", "Z", "Etc/UTC"}


def _first_on_trip(event: Event, start: date | datetime, trip_start: date, trip_end: date) -> date | datetime:
    """A repeating event's first occurrence during the trip (its first one when none falls in it)."""
    rule = event.get("RRULE")
    if rule is None:
        return start
    try:
        occurrences = rrulestr(rule.to_ical().decode(), dtstart=start if isinstance(start, datetime)
                               else datetime.combine(start, datetime.min.time()))
        for occurrence in occurrences:
            day = occurrence.date()
            if day > trip_end:
                break
            if day >= trip_start:
                return occurrence if isinstance(start, datetime) else day
    except (ValueError, TypeError):
        pass
    return start


def _text(value: object) -> Optional[str]:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def _item(event: Event, home_zone: Optional[ZoneInfo], trip_start: date, trip_end: date) -> Optional[AttachmentItem]:
    title = _text(event.get("SUMMARY")) or "Calendar event"
    if "DTSTART" not in event:
        return None
    first = event.decoded("DTSTART")
    start = _first_on_trip(event, first, trip_start, trip_end)
    end: Optional[date | datetime] = None
    try:
        if "DTEND" in event:
            end = start + (event.decoded("DTEND") - first)  # a repeat keeps its length
        elif "DURATION" in event:
            end = start + event.decoded("DURATION")
    except TypeError:  # an end that mixes a date with a time, or a zone with none
        end = None

    zone_label: Optional[str] = None
    if isinstance(start, datetime) and _is_utc(start):
        if home_zone is not None:
            start = start.astimezone(home_zone)
            end = end.astimezone(home_zone) if isinstance(end, datetime) else end
        else:
            zone_label = "UTC"

    location = _text(event.get("LOCATION"))
    place, _, address = (location or "").partition(",")
    description = _text(event.get("DESCRIPTION"))
    return AttachmentItem(
        kind="event",
        title=title,
        date=start.date() if isinstance(start, datetime) else start,
        start=start.strftime("%H:%M") if isinstance(start, datetime) else None,
        # An end on another day (past midnight) isn't a time on the start's day.
        end=end.strftime("%H:%M") if isinstance(end, datetime) and isinstance(start, datetime)
        and end.date() == start.date() else None,
        time_zone=zone_label,
        place=place.strip() or None,
        address=address.strip() or None,
        notes=description[:_NOTES_CHARS] if description else None,
    )


def _line(item: AttachmentItem) -> str:
    when = " ".join(part for part in (
        item.date.isoformat() if item.date else None,
        f"{item.start}-{item.end}" if item.start and item.end else item.start,
        item.time_zone) if part)
    where = ", ".join(part for part in (item.place, item.address) if part)
    return " | ".join(part for part in (item.title, when, where, item.notes) if part)


def read_calendar(data: bytes, trip_start: date, trip_end: date) -> CalendarRead:
    try:
        calendar = Calendar.from_ical(data)
    except ValueError as exc:
        raise AttachmentUnreadable("That calendar file couldn't be read.") from exc
    home_zone = _zone(calendar.get("X-WR-TIMEZONE"))
    events = calendar.walk("VEVENT")
    items = [item for item in (_item(event, home_zone, trip_start, trip_end) for event in events) if item is not None]
    items.sort(key=lambda i: (i.date or date.max, i.start or ""))
    read = CalendarRead(items=items[:MAX_ITEMS], text="\n".join(_line(item) for item in items))
    if not events:
        read.note = "The calendar file has no events."
    elif len(items) > MAX_ITEMS:
        read.note = f"The calendar file has {len(items)} events; the first {MAX_ITEMS} are listed."
    return read
