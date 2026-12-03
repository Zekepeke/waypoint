"""A pinned restaurant booking, or a kept restaurant stop the traveler added, inside a meal's window is that meal: the
day's clock plans no second one, and no "skipped" warning is given for it."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from recommendation_system import engine
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.one_day import DayConstraints
from recommendation_system.scheduling.pinned import FixedBlock, minutes
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request
from recommendation_system.tests.integration.test_one_day import _day, _regen

LUNCH = (minutes("12:00"), minutes("14:00"))  # the lunch window's earliest and latest start (defaults.yaml)


def _lunches(day) -> list[str]:  # type: ignore[no-untyped-def]
    return [a.name for a in day.activities if (a.is_meal or a.pinned_id) and LUNCH[0] <= minutes(a.start_time) <= LUNCH[1]]


def test_a_restaurant_booking_at_lunch_is_lunch(config):
    request = make_request()
    booking = FixedBlock(pinned_id="table", title="Lunch at Cal Pep", day=request.start_date, start=minutes("12:30"),
                         end=minutes("13:45"), location=LatLng(41.3843, 2.1835), venue_name="Cal Pep", meal=True)
    result = asyncio.run(engine.generate(request, FakePlacesClient(config), config, pinned=(booking,),
                                         now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    assert _lunches(result.days[0]) == ["Lunch at Cal Pep"]
    assert not any("lunch" in w.lower() for w in result.warnings)
    # an event at lunchtime isn't a meal: lunch is still planned around it
    show = FixedBlock(pinned_id="show", title="Matinee", day=request.start_date, start=minutes("12:30"),
                      end=minutes("13:15"), location=LatLng(41.3843, 2.1835), venue_name="Palau")
    plain = asyncio.run(engine.generate(request, FakePlacesClient(config), config, pinned=(show,),
                                        now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    assert len([a for a in plain.days[0].activities if a.is_meal and minutes("11:00") <= minutes(a.start_time) <= minutes("14:30")]) == 1


def test_a_kept_restaurant_stop_at_lunch_is_lunch():
    day = _day()
    i = next(i for i, a in enumerate(day.activities) if a.is_meal and LUNCH[0] <= minutes(a.start_time) <= LUNCH[1])
    day.activities[i] = day.activities[i].model_copy(update={"source": "user"})
    after = _regen(day, constraints=DayConstraints(pace="relaxed"))
    assert _lunches(after) == [day.activities[i].name]
