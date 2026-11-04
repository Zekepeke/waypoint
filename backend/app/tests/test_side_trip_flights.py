import asyncio
from datetime import date, timedelta

import pytest

from app.errors import TripTooShort
from app.schemas.flights import FlightRouteResponse, FlightRouteResult, AirportLocation
from app.services.flights.side_trips import find_side_trip_flights, side_trip_legs, signature

DATES = [date(2026, 6, 1) + timedelta(days=i) for i in range(10)]


def flight(origin: str, destination: str, price: float = 150.0) -> FlightRouteResponse:
    apt = lambda code: AirportLocation(iata=code, name=code, latitude=0.0, longitude=0.0)
    result = FlightRouteResult(origin_airport=apt(origin[:3].upper()), destination_airport=apt(destination[:3].upper()),
                               airline="Test Air", flight_number=f"TA{abs(hash((origin, destination))) % 900}",
                               price_usd=price, duration_text="2h", stops=0)
    return FlightRouteResponse(has_flight=True, flight=result, options=[result], provider="test")


class Search:
    """A flight search that finds a flight unless the pair is in `missing`, and remembers what it was asked."""

    def __init__(self, missing=()):
        self.missing, self.asked = set(missing), []

    async def __call__(self, origin, destination, depart, back, airline):
        self.asked.append((origin, destination, depart, back))
        if (origin, destination) in self.missing:
            return FlightRouteResponse(has_flight=False, fallback_reason="none")
        return flight(origin, destination)


def run(extras, search=None, **kw):
    search = search or Search()
    return asyncio.run(find_side_trip_flights("Paris", extras, DATES, search, **kw)), search


def test_one_extra_destination_is_a_single_round_trip_flight_from_the_main_destination():
    result, search = run(["Nice"])
    assert [(l.kind, l.origin, l.destination) for l in result.legs] == [("round_trip", "Paris", "Nice")]
    leg = result.legs[0]
    assert leg.return_date is not None and leg.depart_date < leg.return_date
    assert search.asked == [("Paris", "Nice", date.fromisoformat(leg.depart_date), date.fromisoformat(leg.return_date))]
    assert result.mode == "flight" and result.note is None


def test_several_extras_are_chained_one_way_and_the_last_flies_back_to_the_main_destination():
    result, search = run(["Nice", "Rome", "Madrid"])
    assert [(l.kind, l.origin, l.destination) for l in result.legs] == [
        ("one_way", "Paris", "Nice"), ("one_way", "Nice", "Rome"), ("one_way", "Rome", "Madrid"),
        ("one_way", "Madrid", "Paris")]
    assert all(l.return_date is None for l in result.legs)
    departs = [l.depart_date for l in result.legs]
    assert departs == sorted(departs) and len(set(departs)) == len(departs)  # in order, each on a later day
    assert [a[3] for a in search.asked] == [None] * 4  # searched as one-way flights
    assert all(l.has_flight and l.flight for l in result.legs) and result.mode == "flight"


def test_every_extra_is_searched_for_a_flight():
    result, search = run(["Nice", "Rome"])
    assert len(search.asked) == 3 == len(result.legs)  # hub -> Nice, Nice -> Rome, Rome -> hub


def test_the_dates_are_the_days_the_plan_gives_each_place():
    from recommendation_system.domain import ResolvedStop, LatLng, RouteLeg, SearchPool
    from recommendation_system.scheduling import PlanContext
    from recommendation_system.scheduling.hub_trip import plan_hub_trip
    from recommendation_system.config import get_recommender_config

    stops = [ResolvedStop(index=i, query=n, name=n, place_id=n, location=LatLng(40 + i, 2 + i), radius_km=5)
             for i, n in enumerate(["Paris", "Nice", "Rome"])]
    pool = SearchPool(stops=stops, legs=[RouteLeg(500, 60)] * 3, candidates=[], bubbles=[])
    ctx = PlanContext(config=get_recommender_config(), activities_per_day=3, max_drive_hours=6)
    days, _, _ = plan_hub_trip(pool, DATES, lambda name: [], lambda name: [], ctx, "flight")
    first = {}
    for d in days:
        first.setdefault(d.stop_name, d.date)
    last_day = days[-1].date
    legs = side_trip_legs("Paris", ["Nice", "Rome"], DATES)
    assert date.fromisoformat(legs[0].depart_date) == first["Nice"]  # flies to Nice the day the plan starts Nice
    assert date.fromisoformat(legs[1].depart_date) == first["Rome"]
    assert date.fromisoformat(legs[2].depart_date) == last_day  # and back to Paris on the last day


def test_a_leg_with_no_flight_turns_the_side_trips_into_a_road_trip_and_says_so():
    result, _ = run(["Nice", "Rome"], Search(missing={("Nice", "Rome")}))
    assert result.mode == "road"
    assert "Nice" in result.note and "Rome" in result.note and "road trip" in result.note and "Paris" in result.note
    assert [l.has_flight for l in result.legs] == [True, False, True]  # what was found is kept


def test_a_search_that_fails_counts_as_no_flight_rather_than_failing_the_trip():
    class Down(Search):
        async def __call__(self, *a):
            raise RuntimeError("provider down")
    result, _ = run(["Nice"], Down())
    assert result.mode == "road" and result.legs[0].has_flight is False and "provider down" in result.legs[0].fallback_reason


def test_nothing_is_decided_when_flights_can_not_be_searched_at_all():
    result, search = run(["Nice"], can_search=False)
    assert result is None and search.asked == []
    assert run([])[0] is None  # and a trip with no extras has no side trips


def test_a_trip_too_short_for_its_extras_is_refused_as_the_plan_would():
    with pytest.raises(TripTooShort):
        side_trip_legs("Paris", ["Nice", "Rome", "Madrid"], DATES[:3])


def test_a_stored_answer_is_for_one_search_only():
    a = signature("Paris", ["Nice"], DATES, "Delta")
    assert a == signature("PARIS", ["nice"], DATES, "delta")
    assert a != signature("Paris", ["Nice"], DATES[:-1], "Delta")  # other dates
    assert a != signature("Paris", ["Rome"], DATES, "Delta")  # other places


class _Db:
    """Remembers what is stored with a trip, as the real database would."""

    def __init__(self):
        self.written = []
        outer = self

        class Doc:
            def set(self, data, merge=False):
                outer.written.append((data, merge))

        class Col:
            def document(self, _id):
                return Doc()

        self.collection = lambda _name: Col()


def resolve(search, stored=None, now=None, **kw):
    from app.services.flights.side_trips import resolve_side_trips
    db = _Db()
    found = asyncio.run(resolve_side_trips(db, "t1", stored, "Paris", ["Nice"], DATES, "Delta", search=search,
                                           can_search=True, now=now, **kw))
    return found, db


def test_the_answer_is_stored_with_the_trip_and_reused_for_the_same_search():
    from datetime import datetime, timezone
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    search = Search()
    found, db = resolve(search, now=now)
    assert db.written and "sideTripFlights" in db.written[0][0] and db.written[0][1] is True
    assert len(search.asked) == 1
    again = Search()
    reused, db2 = resolve(again, stored=found, now=now)
    assert reused is found and again.asked == [] and db2.written == []  # no new search, nothing rewritten


def test_a_different_search_is_searched_again():
    from datetime import datetime, timezone
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    found, _ = resolve(Search(), now=now)
    other = Search()
    asyncio.run(__import__("app.services.flights.side_trips", fromlist=["x"]).resolve_side_trips(
        _Db(), "t1", found, "Paris", ["Rome"], DATES, "Delta", search=other, can_search=True, now=now))
    assert other.asked  # Rome is not Nice


def test_no_flight_is_only_trusted_for_a_few_hours_but_flights_found_stay_found():
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)
    none_found, _ = resolve(Search(missing={("Paris", "Nice")}), now=t0)
    assert none_found.mode == "road"
    soon, _ = resolve(Search(), stored=none_found, now=t0 + timedelta(hours=2))
    assert soon is none_found  # too soon to ask again
    later_search = Search()
    later, _ = resolve(later_search, stored=none_found, now=t0 + timedelta(hours=7))
    assert later_search.asked and later.mode == "flight"  # unlucky the first time: found now
    stays_found, _ = resolve(Search(), now=t0)
    much_later, _ = resolve(Search(missing={("Paris", "Nice")}), stored=stays_found, now=t0 + timedelta(days=30))
    assert much_later is stays_found


def test_a_refresh_searches_again_whatever_is_stored():
    from datetime import datetime, timezone
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    found, _ = resolve(Search(), now=now)
    again = Search()
    resolve(again, stored=found, now=now, refresh=True)
    assert again.asked
