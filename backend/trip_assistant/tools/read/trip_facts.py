"""Weather for a day and the trip's budget."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pydantic import BaseModel

from trip_assistant.context.views import budget_view
from trip_assistant.context.weather import weather_for_day
from trip_assistant.tools.read.itinerary import DayArgs, _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext


class GetWeather(Tool[DayArgs]):
    name = "get_weather"
    description = ("A day's weather: condition, high/low °F, rain chance, sunrise/sunset, and per-activity "
                   "weather when known. Says when it's a monthly average rather than a forecast, or why there's none.")
    args_model = DayArgs

    def label(self, args: DayArgs) -> str:
        return f"Checking the weather on day {args.day}"

    async def run(self, args: DayArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        today = ctx.today or datetime.now(timezone.utc).date()
        return await weather_for_day(snapshot, args.day, ctx.weather, today)


class NoArgs(BaseModel):
    pass


class GetBudget(Tool[NoArgs]):
    name = "get_budget"
    description = ("The trip's estimated cost for one traveler against their budget: total, remaining, getting "
                   "there, activities, meals, local transit, per day. Hotels aren't included.")
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your budget"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        return budget_view(_snapshot(ctx))
