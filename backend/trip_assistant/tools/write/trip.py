"""The edit tool for the trip's settings: dates, budget, pace, styles, must-visits, stops and excluded places.

It checks the new values the way the routes that change them do (check_dates, check_budget, the configured styles,
must-visit and stop limits), works out each setting before and after for the preview, and adds them to the turn's
change draft. Nothing is written: applying the change writes each setting through its own route and plans the trip
again (changes/service.py).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.trips import TripOut, check_budget, check_dates
from app.services import must_visit_rules as rules
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from scheduling.trip_input_adapter import map_style_to_engine
from trip_assistant.changes.draft import MIXED
from trip_assistant.changes.models import FieldDiff, PlaceRef, TripFieldChanges
from trip_assistant.tools.read.itinerary import _plain, _snapshot
from trip_assistant.tools.registry import Tool, ToolContext

NEXT = ("The traveler now sees this change as a card under your answer, with each setting before and after and an "
        "Apply button; nothing has changed yet. Answer with a short comment, saying applying it plans the itinerary "
        "again from these settings (replacing edits made to it by hand); word it as a suggestion, "
        "never as done; don't repeat the settings or ask them to approve.")


class TripChangeArgs(BaseModel):
    # Fields it doesn't take are kept, to be named back to the model (a smaller model sent "ops", 2026-11-04).
    model_config = ConfigDict(extra="allow")

    shift_days: Optional[int] = Field(default=None, ge=-365, le=365,
                                      description="Move the whole trip this many days (7 = a week later).")
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    budget: Optional[float] = Field(default=None, gt=0, le=1_000_000, description="One traveler, USD.")
    pace: Optional[Literal["relaxed", "moderate", "packed"]] = None
    add_styles: list[str] = Field(default_factory=list, max_length=6)
    remove_styles: list[str] = Field(default_factory=list, max_length=6)
    add_must_visit: list[str] = Field(default_factory=list, max_length=5,
                                      description="Trip places or places search_places found (names or ids).")
    remove_must_visit: list[str] = Field(default_factory=list, max_length=5)
    add_stops: list[str] = Field(default_factory=list, max_length=4,
                                 description="Towns or cities: stops along a road trip, or a destination trip's "
                                             "additional destinations.")
    remove_stops: list[str] = Field(default_factory=list, max_length=4)
    add_excluded: list[str] = Field(default_factory=list, max_length=5,
                                    description="Places the planner should leave out (names or ids).")
    remove_excluded: list[str] = Field(default_factory=list, max_length=5,
                                       description="Excluded places to allow again.")


class Problem(Exception):
    pass


def _day(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def _dates(start: date, end: date) -> str:
    return f"{_day(start)} - {_day(end)}"


def _names(items: Sequence[str]) -> str:
    return ", ".join(items) if items else "none"


def _style_key(name: str, config: RecommenderConfig) -> Optional[str]:
    key = map_style_to_engine(name)
    if key in config.styles:
        return key
    wanted = name.strip().lower()
    return next((k for k, style in config.styles.items() if style.label.lower() == wanted), None)


def _label(key: str, config: RecommenderConfig) -> str:
    style = config.styles.get(key)
    return style.label if style else key


def _match(items: Sequence[PlaceRef], ref: str) -> Optional[PlaceRef]:
    """The one item `ref` names, by id, exact name, then part of a name; None if none or several do."""
    wanted = _plain(ref)
    for found in ([p for p in items if p.place_id == ref], [p for p in items if _plain(p.name) == wanted],
                  [p for p in items if wanted and wanted in _plain(p.name)]):
        unique = list({p.place_id: p for p in found}.values())
        if unique:
            return unique[0] if len(unique) == 1 else None
    return None


class _Builder:
    def __init__(self, trip: TripOut, base: Optional[TripFieldChanges], config: RecommenderConfig,
                 user_id: str = "") -> None:
        self.trip, self.config, self.user_id = trip, config, user_id
        self.changes = (base or TripFieldChanges()).model_copy(deep=True)
        self.fields: list[FieldDiff] = []
        self.lines: list[str] = []

    def dates(self, args: TripChangeArgs) -> None:
        start = self.changes.start_date or self.trip.start_date
        end = self.changes.end_date or self.trip.end_date
        if start is None or end is None:
            raise Problem("This trip has no dates yet; they're set on the trip's edit page.")
        if args.shift_days:
            start, end = start + timedelta(days=args.shift_days), end + timedelta(days=args.shift_days)
        if args.start_date is not None:
            length = end - start
            start = args.start_date
            end = args.end_date or start + length
        elif args.end_date is not None:
            end = args.end_date
        if (start, end) == (self.trip.start_date, self.trip.end_date):
            return
        try:
            check_dates(start, end)
        except ValueError as exc:
            raise Problem(str(exc)) from exc
        self.changes.start_date, self.changes.end_date = start, end
        assert self.trip.start_date is not None and self.trip.end_date is not None
        self.fields.append(FieldDiff(field="dates", label="Dates", before=_dates(self.trip.start_date, self.trip.end_date),
                                     after=_dates(start, end)))
        self.lines.append(f"Change the dates to {_dates(start, end)}")

    def budget(self, value: Optional[float]) -> None:
        budget = value if value is not None else self.changes.budget
        start = self.changes.start_date or self.trip.start_date
        end = self.changes.end_date or self.trip.end_date
        current = self.trip.preferences.budget
        if budget is None and self.changes.start_date is None:
            return
        check = budget if budget is not None else current
        if check is not None and start is not None and end is not None:
            try:
                check_budget(check, start, end)
            except ValueError as exc:
                raise Problem(str(exc)) from exc
        if value is None or value == current:
            return
        self.changes.budget = value
        self.fields.append(FieldDiff(field="budget", label="Budget", before=f"${current:,.0f}" if current else "none",
                                     after=f"${value:,.0f}"))
        self.lines.append(f"Change the budget to ${value:,.0f}")

    def pace(self, value: Optional[str]) -> None:
        current = self.trip.preferences.pace
        if value is None or value == current:
            return
        self.changes.pace = value
        self.fields.append(FieldDiff(field="pace", label="Pace", before=current or "moderate", after=value))
        self.lines.append(f"Change the pace to {value}")

    def styles(self, add: Sequence[str], remove: Sequence[str]) -> None:
        if not add and not remove:
            return
        current = list(self.changes.styles if self.changes.styles is not None else self.trip.preferences.styles)
        keys = [k for k in (_style_key(s, self.config) for s in current) if k]
        for name in [*add, *remove]:
            if _style_key(name, self.config) is None:
                known = ", ".join(style.label for style in self.config.styles.values())
                raise Problem(f"'{name}' isn't a trip style. The styles are: {known}.")
        drop = {_style_key(s, self.config) for s in remove}
        new = [k for k in keys if k not in drop]
        new += [k for k in (_style_key(s, self.config) for s in add) if k and k not in new]
        if not new:
            raise Problem("A trip needs at least one style.")
        if new == keys:
            return
        self.changes.styles = new
        before = [_label(k, self.config) for k in keys]
        after = [_label(k, self.config) for k in new]
        self.fields.append(FieldDiff(field="styles", label="Styles", before=_names(before), after=_names(after)))
        added = [x for x in after if x not in before]
        dropped = [x for x in before if x not in after]
        self.lines.append("Change the styles: " + "; ".join(
            part for part in (f"add {_names(added)}" if added else "", f"drop {_names(dropped)}" if dropped else "")
            if part))

    def must_visit(self, add: Sequence[PlaceRef], remove: Sequence[str]) -> None:
        if not add and not remove:
            return
        current = self.changes.must_visit if self.changes.must_visit is not None else [
            PlaceRef(place_id=m.place_id, name=m.name) for m in self.trip.must_visit]
        new = list(current)
        for ref in remove:
            found = _match(new, ref)
            if found is None:
                raise Problem(f"'{ref}' isn't on the must-visit list ({_names([m.name for m in new])}).")
            # Must-visits are shared: only the member who added one, or the trip's owner, can take it off (Story 13).
            members = {uid: {"role": m.role, "username": m.username} for uid, m in self.trip.trip_members.items()}
            for entry in (m for m in self.trip.must_visit if m.place_id == found.place_id):
                if not rules.can_remove(entry.model_dump(), members, self.user_id):
                    who = rules.entry_username(entry.model_dump(), members) or "another member"
                    raise Problem(f"{found.name} is a must-visit {who} added, so only they or the trip's owner can "
                                  "take it off the list. Tell the traveler that, and offer to change something else.")
            new.remove(found)
        for place in add:
            if any(m.place_id == place.place_id for m in new):
                raise Problem(f"{place.name} is already a must-visit.")
            new.append(place)
        limit = self.config.must_visit.max_places
        if len(new) > limit:
            raise Problem(f"A trip can have at most {limit} must-visit places.")
        self.changes.must_visit = new
        self.fields.append(FieldDiff(field="mustVisit", label="Must-visits", before=_names([m.name for m in current]),
                                     after=_names([m.name for m in new])))
        if add:
            self.lines.append(f"Add {_names([p.name for p in add])} to the must-visits")
        if remove:
            self.lines.append(f"Take {_names([r for r in remove])} off the must-visits")

    def excluded(self, add: Sequence[PlaceRef], remove: Sequence[str]) -> None:
        if not add and not remove:
            return
        current = self.changes.excluded if self.changes.excluded is not None else [
            PlaceRef(place_id=p.place_id, name=p.name) for p in self.trip.excluded_locations]
        new = list(current)
        for ref in remove:
            found = _match(new, ref)
            if found is None:
                raise Problem(f"'{ref}' isn't on the excluded list ({_names([p.name for p in new])}).")
            new.remove(found)
        for place in add:
            if any(p.place_id == place.place_id for p in new):
                raise Problem(f"{place.name} is already excluded.")
            new.append(place)
        self.changes.excluded = new
        self.fields.append(FieldDiff(field="excluded", label="Excluded places",
                                     before=_names([p.name for p in current]), after=_names([p.name for p in new])))
        if add:
            self.lines.append(f"Leave {_names([p.name for p in add])} out of the trip")
        if remove:
            self.lines.append(f"Allow {_names(list(remove))} on the trip again")

    def destinations(self, add: Sequence[PlaceRef], remove: Sequence[str]) -> None:
        """A destination trip's additional destinations (Story 3): its main destination stays first and can't be
        removed here; the others are added after it, as the trip page's "Add to trip" adds them."""
        if not add and not remove:
            return
        current = self.changes.stops if self.changes.stops is not None else destination_list(self.trip)
        if not current:
            raise Problem("This trip has no destination yet; it's set on the trip's edit page.")
        main, extras = current[0], list(current[1:])
        for ref in remove:
            found = _match(extras, ref)
            if found is None:
                others = _names([e.name for e in extras])
                raise Problem(f"'{ref}' isn't one of the trip's additional destinations ({others}); its main "
                              f"destination, {main.name}, can't be removed here.")
            extras.remove(found)
        for place in add:
            if any(s.place_id == place.place_id or _plain(s.name) == _plain(place.name) for s in [main, *extras]):
                raise Problem(f"{place.name} is already on this trip.")
            extras.append(place)
        new = [main, *extras]
        limit = self.config.limits.max_stops
        if len(new) > limit:
            raise Problem(f"A trip can have at most {limit} destinations.")
        self.changes.stops = new
        self.fields.append(FieldDiff(field="stops", label="Destinations", before=" + ".join(s.name for s in current),
                                     after=" + ".join(s.name for s in new)))
        if add:
            self.lines.append(f"Add {_names([p.name for p in add])} as a destination")
        if remove:
            self.lines.append(f"Remove {_names(list(remove))} from the destinations")

    def stops(self, add: Sequence[PlaceRef], remove: Sequence[str]) -> None:
        if not add and not remove:
            return
        if self.trip.trip_type == "destination":
            self.destinations(add, remove)
            return
        current = self.changes.stops if self.changes.stops is not None else [
            PlaceRef(place_id=s.place_id, name=s.name) for s in self.trip.stops]
        new = list(current)
        for ref in remove:
            middle = new[1:-1]
            found = _match(middle, ref)
            if found is None:
                raise Problem(f"'{ref}' isn't a stop along the way; the trip's start and end can't be removed here.")
            new.remove(found)
        for place in add:
            if any(_plain(s.name) == _plain(place.name) for s in new):
                raise Problem(f"{place.name} is already a stop.")
            new.insert(len(new) - 1, place)  # along the way, before the final destination
        limit = self.config.limits.max_stops
        if len(new) > limit:
            raise Problem(f"A trip can have at most {limit} stops.")
        self.changes.stops = new
        self.fields.append(FieldDiff(field="stops", label="Stops", before=" → ".join(s.name for s in current),
                                     after=" → ".join(s.name for s in new)))
        if add:
            self.lines.append(f"Add {_names([p.name for p in add])} as a stop")
        if remove:
            self.lines.append(f"Remove {_names(list(remove))} from the stops")


def destination_list(trip: TripOut) -> list[PlaceRef]:
    """A destination trip's destinations, main one first, as planning reads them (scheduling/trip_input_adapter.py):
    the stored stops when they list the extras too, else the main stop and the form's additional destinations."""
    if len(trip.stops) > 1:
        return [PlaceRef(place_id=s.place_id, name=s.name) for s in trip.stops]
    if trip.stops:
        main = PlaceRef(place_id=trip.stops[0].place_id, name=trip.stops[0].name)
    elif trip.primary_destination_place_id and trip.primary_destination:
        main = PlaceRef(place_id=trip.primary_destination_place_id, name=trip.primary_destination.split(",")[0].strip())
    else:
        return []
    found = [main]
    for i, name in enumerate(trip.additional_stops):
        pid = trip.additional_stop_place_ids[i] if i < len(trip.additional_stop_place_ids) else ""
        if pid and all(p.place_id != pid for p in found):
            found.append(PlaceRef(place_id=pid, name=name.split(",")[0].strip()))
    return found


async def _trip_place(ctx: ToolContext, ref: str) -> PlaceRef:
    """A place the trip's data has (scored, excluded ones too, or on the itinerary) or that search_places found on
    the trip this turn, as a must-visit or an excluded place: no lookup needed to propose it."""
    snapshot = _snapshot(ctx)
    searched = list(ctx.searched.values())
    candidates: list[PlaceRef] = [PlaceRef(place_id=r.place_id, name=r.name) for r in await ctx.stored_places()]
    candidates += [PlaceRef(place_id=a.place_id, name=a.name) for d in snapshot.days for a in d.activities if a.place_id]
    found = _match(candidates, ref) or _match(searched, ref)
    if found is None:
        raise Problem(f"'{ref}' isn't one of this trip's places (or matches several). Find it with search_places "
                      "first, then use the place_id it returns.")
    return found


class ProposeTripChange(Tool[TripChangeArgs]):
    name = "propose_trip_change"
    description = ("Propose new trip settings for the traveler to approve: shift or set dates, budget, pace, styles, "
                   "must-visits (trip places, or any place search_places found on the trip), stops (a road trip's "
                   "stops along the way, or a destination trip's additional destinations), excluded places. Applying "
                   "plans the itinerary again.")
    args_model = TripChangeArgs
    read_only = False

    def label(self, args: TripChangeArgs) -> str:
        return "Drafting the trip change"

    async def run(self, args: TripChangeArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        draft = ctx.change_draft
        if draft.days is not None:
            return {"ok": False, "problems": [MIXED], "note": "Nothing was proposed."}
        trip = snapshot.trip
        config = ctx.recommender_config()
        try:
            must_add = [await _trip_place(ctx, ref) for ref in args.add_must_visit]
            excluded_add = [await _trip_place(ctx, ref) for ref in args.add_excluded]
            stops_add: list[PlaceRef] = []
            near = [LatLng(s.location.lat, s.location.lng) for s in snapshot.stops]  # where the trip is
            for name in args.add_stops:
                found = await ctx.find_stop(name, near) if ctx.find_stop else None
                if found is None:
                    raise Problem(f"Couldn't find a town or city called '{name}'.")
                stops_add.append(found)
            builder = _Builder(trip, draft.trip_changes, config, ctx.user_id)
            builder.stops(stops_add, args.remove_stops)
            builder.dates(args)
            builder.budget(args.budget)
            builder.pace(args.pace)
            builder.styles(args.add_styles, args.remove_styles)
            builder.excluded(excluded_add, args.remove_excluded)
            builder.must_visit(must_add, args.remove_must_visit)
        except Problem as exc:
            return {"ok": False, "problems": [str(exc)], "note": "Nothing was proposed. Fix this and call again."}
        unknown = sorted(args.model_extra or {})
        if not builder.lines and unknown:
            fields = ", ".join(TripChangeArgs.model_fields)
            return {"ok": False, "problems": [f"propose_trip_change doesn't take {', '.join(unknown)}; its fields are "
                                              f"{fields}. Itinerary edits (adding a place to a day, moving, "
                                              "removing) are propose_plan_change."],
                    "note": "Nothing was proposed. Fix this and call again."}
        if not builder.lines:
            return {"ok": False, "problems": ["Those are already the trip's settings."], "note": "Nothing was proposed."}
        draft.propose_trip(builder.changes, builder.fields, builder.lines)
        return {"ok": True, "change_log": draft.summary, "replans": True, "next": NEXT}
