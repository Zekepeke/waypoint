"""replan_day (Story 12): plan one stay day again, the way the trip page's "Regenerate day" does (Story 11's
recommendation_system/scheduling/one_day.py), as part of the turn's change draft.

The model only picks the day and the settings (pace, indoor only, what to avoid); the planner picks every stop, from
the trip's own place pool. The day keeps its pinned items (the trip's and any this turn pinned), the traveler's own
stops and its must-visits (at their times), and the day the traveler lands starts after the landing (arrivals()). It's planned against
the plan as the draft leaves it, so places other edits this turn put on other days aren't taken.

The new day goes into the draft as it was planned (changes/draft.ReplacedDay, with its hash) and is saved that way
on Apply (changes/proposal.py). Nothing is written to the trip.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal, Optional, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.errors import (
    DayConstraintsInvalid,
    DomainError,
    PlanDayNotFound,
    RecommendationsNotGenerated,
    RegenerateNotStayDay,
    RegeneratePlaceholderPlan,
    RegenerateRoadTrip,
    RegenerateSettingsChanged,
    RegenerateTooFewPlaces,
)
from app.services.trip_costs import live_costs
from recommendation_system.api.regenerate_day import RegenerateDayIn, inputs_from, plan_day
from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.one_day import DayAvoid, DayConstraints
from recommendation_system.schemas import Day, Recommendation
from trip_assistant.changes.draft import MIXED, build_preview
from trip_assistant.changes.verify import verify_plan
from trip_assistant.conflicts.check import conflict_view
from trip_assistant.tools.day_ref import day_name, find_day
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext
from trip_assistant.tools.write.plan import NEXT, WARNED, _matching

MAX_AVOID = 10

# What the planner can't do, in words for the traveler (the trip page's messages, app/errors.py, for these cases).
_REFUSED: dict[type[DomainError], str] = {
    RegenerateNotStayDay: "Only a day spent at a destination can be planned again; travel days and the way home can't.",
    RegenerateRoadTrip: "A road trip's days can't be planned again one at a time yet; regenerate the whole trip.",
    RegenerateSettingsChanged: ("The trip's settings changed since its plan was made, so one day can't be planned on "
                                "its own; regenerate the whole trip first."),
    RegeneratePlaceholderPlan: "This trip's plan is a placeholder; regenerate the whole trip first.",
    RecommendationsNotGenerated: "This trip has no plan yet; generate it on the trip page first.",
    PlanDayNotFound: "This trip's plan has nothing on that day.",
    RegenerateTooFewPlaces: "Not enough of the trip's places fit those settings for that day. Try fewer limits.",
}


class ReplanDayArgs(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    day: Optional[int] = Field(default=None, validation_alias=AliasChoices("day", "day_number"),
                               description="The day to plan again (Day 1 is the first date).")
    on_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("on_date", "date"),
                                    description="Its date, instead of day.")
    pace: Literal["default", "relaxed"] = Field(default="default", description="relaxed: fewer stops that day.")
    indoor_only: bool = Field(default=False, description="Leave out outdoor places (rain).")
    avoid: list[str] = Field(default_factory=list, max_length=MAX_AVOID,
                             description="Places (name or place_id) or kinds of place (museum, park...) to leave out.")


def _constraints(args: ReplanDayArgs, places: Sequence[Recommendation],
                 config: RecommenderConfig) -> Union[DayConstraints, str]:
    """The planner's settings for the day; or which thing to avoid isn't a place or kind of place the trip has."""
    kinds: list[str] = []
    ids: list[str] = []
    for ref in args.avoid:
        word = ref.strip().lower()
        kind = next((c for c in config.categories if word in (c, c + "s", c.replace("_", " "))), None)
        if kind is not None:
            kinds.append(kind)
            continue
        matches = _matching(places, ref)
        if not matches:
            return f"'{ref}' isn't one of this trip's places or a kind of place the planner knows."
        ids += [r.place_id for r in matches]
    return DayConstraints(pace=args.pace, indoor_only=args.indoor_only,
                          avoid=DayAvoid(place_ids=sorted(set(ids)), categories=sorted(set(kinds))))


def _stops(day: Day) -> list[str]:
    """The day as the model needs it: "10:00-11:30 Name [place_id]", meals marked."""
    return [f"{a.start_time}-{a.end_time} {a.name}" + (" (meal)" if a.is_meal else "")
            + (f" [{a.place_id}]" if a.place_id else "") for a in day.activities]


class ReplanDay(Tool[ReplanDayArgs]):
    name = "replan_day"
    description = ("Plan one stay day again from the trip's places (the trip page's Regenerate day): new stops picked "
                   "by the planner, keeping pinned items, the traveler's own stops and must-visits. For 'redo day 2', "
                   "'make day 3 indoors', 'a lighter day 2 without museums'. Adds to the proposal; changes nothing.")
    args_model = ReplanDayArgs
    read_only = False

    def label(self, args: ReplanDayArgs) -> str:
        return f"Replanning day {args.day}" if args.day else "Replanning a day"

    def label_in(self, args: ReplanDayArgs, ctx: ToolContext) -> str:
        how = [w for w, on in (("relaxed", args.pace == "relaxed"), ("indoor only", args.indoor_only)) if on]
        return f"Replanning {day_name(ctx.trip, args.day, args.on_date)}" + (f": {', '.join(how)}" if how else "")

    async def run(self, args: ReplanDayArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        draft = ctx.change_draft
        if draft.trip_changes is not None:
            return {"ok": False, "problems": [MIXED], "note": "Nothing was proposed."}
        current = list(draft.current_days(snapshot.days))
        target = find_day(snapshot.trip, current, args.day, args.on_date)
        if isinstance(target, str):
            return {"ok": False, "problems": [target], "note": "Nothing was proposed."}
        config = ctx.recommender_config()
        stored = await ctx.stored_places()
        constraints = _constraints(args, stored, config)
        if isinstance(constraints, str):
            return {"ok": False, "problems": [constraints], "note": "Nothing was proposed. Fix this and call again."}
        forecasts = await ctx.forecasts()
        try:
            inputs = inputs_from(snapshot.trip, snapshot.latest, lambda: current, lambda: stored, target.date,
                                 extra_pins=draft.pin_items)
            # Must-visits keep their times (the proposal check holds every change to that).
            new_day = plan_day(inputs, RegenerateDayIn(constraints=constraints), config, fixed_must_visits=True)
        except DayConstraintsInvalid as exc:
            return {"ok": False, "problems": [exc.message or "Those settings can't be used for that day."],
                    "note": "Nothing was proposed."}
        except DomainError as exc:
            return {"ok": False, "problems": [_REFUSED.get(type(exc)) or exc.message or "That day can't be planned "
                                              "again."], "note": "Nothing was proposed."}
        days = [new_day if d.date == target.date else d for d in current]
        if not build_preview(current, days).days:
            return {"ok": False, "problems": ["Planned again, the day comes out the same."], "note": "Nothing was proposed."}
        verdict = verify_plan(snapshot.days, days, None, latest=snapshot.latest, forecasts=forecasts,
                              live=live_costs(snapshot.trip))
        if verdict.problems:
            return {"ok": False, "problems": verdict.problems, "note": "Nothing was proposed."}
        number = target.day_index + 1
        how = [w for w, on in (("relaxed", args.pace == "relaxed"), ("indoors", args.indoor_only)) if on]
        line = f"Plan day {number} again" + (f" ({', '.join(how)})" if how else "")
        draft.replace_days(days, [new_day], line, verdict.warnings,
                           conflicts=[conflict_view(c) for c in verdict.conflicts])
        out: dict[str, object] = {"ok": True, "day": number, "date": new_day.date.isoformat(),
                                  "stops": _stops(new_day), "change_log": draft.summary, "next": NEXT}
        if draft.warnings:
            out["warnings"] = draft.warnings
            out["next"] = f"{NEXT} {WARNED}"
        return out
