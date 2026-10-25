"""Weather for a day and the trip's budget."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pydantic import BaseModel

from trip_assistant.context.views import budget_view
from trip_assistant.context.weather import weather_for_day
from typing import Optional

from pydantic import Field

from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext


class WeatherArgs(BaseModel):
    day: Optional[int] = Field(default=None, ge=1, description="Day number; leave out for the whole trip.")


class GetWeather(Tool[WeatherArgs]):
    name = "get_weather"
    description = "Weather for one day, or with no day a line per day for the whole trip."
    args_model = WeatherArgs

    def label(self, args: WeatherArgs) -> str:
        return f"Checking the weather on day {args.day}" if args.day else "Checking the weather for your trip"

    async def run(self, args: WeatherArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        today = ctx.today or datetime.now(timezone.utc).date()
        if args.day is not None:
            return await weather_for_day(snapshot, args.day, ctx.weather, today)
        days = []
        for number in snapshot.day_numbers:
            facts = await weather_for_day(snapshot, number, ctx.weather, today)
            weather = facts.get("weather")
            days.append({"day": number, "date": facts.get("date"),
                         **(weather if isinstance(weather, dict) else {"note": facts.get("note")})})
        return {"found": True, "days": days}


class NoArgs(BaseModel):
    pass


class GetBudget(Tool[NoArgs]):
    name = "get_budget"
    description = "Estimated cost for one traveler against the budget, by category and day."
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your budget"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        return budget_view(_snapshot(ctx))
