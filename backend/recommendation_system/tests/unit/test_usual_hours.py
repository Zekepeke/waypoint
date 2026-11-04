"""Places whose opening hours aren't known are scheduled by their kind's usual hours (config usual_hours): a museum
isn't planned at 8 AM or 9 PM. Their own hours, when known, always win, and the usual ones are never stored."""

from datetime import datetime, timezone

from recommendation_system.domain import Candidate, LatLng, Place
from recommendation_system.engine import _give_usual_hours
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.domain.candidate import ScoredCandidate
from recommendation_system.schemas.conversion import to_recommendation

MONDAY = 1  # opening periods count from Sunday


def museum(hours: str | None = None) -> Candidate:
    place = Place(id="m", name="Art Museum", location=LatLng(41.88, -87.62), types=("museum",), primary_type="museum",
                  opening_periods=parse_opening_hours(hours), opening_hours=hours)
    return Candidate(place, "museum", "stop:0")


def test_a_museum_with_no_known_hours_is_visited_in_museum_hours(config):
    c = museum()
    assert c.place.is_open_for(MONDAY, 8 * 60, 10 * 60)  # unknown: treated as open, as before
    _give_usual_hours([c], config)
    assert not c.place.is_open_for(MONDAY, 8 * 60, 10 * 60)
    assert c.place.is_open_for(MONDAY, 11 * 60, 13 * 60)
    assert not c.place.is_open_for(MONDAY, 20 * 60, 22 * 60)


def test_a_places_own_hours_win_over_the_usual_ones(config):
    c = museum("Mo-Su 08:00-21:00")
    _give_usual_hours([c], config)
    assert c.place.usual_periods is None and c.place.is_open_for(MONDAY, 8 * 60, 10 * 60)


def test_kinds_without_usual_hours_stay_open_whenever(config):
    place = Place(id="s", name="Statue", location=LatLng(0, 0), types=("monument",), primary_type="monument")
    c = Candidate(place, "landmark", "stop:0")
    _give_usual_hours([c], config)
    assert c.place.usual_periods is None and c.place.is_open_for(MONDAY, 21 * 60, 22 * 60)


def test_the_usual_hours_are_never_stored_or_shown_as_the_places_hours(config):
    c = museum()
    _give_usual_hours([c], config)
    rec = to_recommendation(ScoredCandidate(c, 3.0, {}, []), datetime(2026, 10, 1, tzinfo=timezone.utc))
    assert rec.opening_hours is None and not rec.opening_periods


def test_a_holiday_note_in_a_places_hours_doesnt_close_it_every_day():
    hours = '09:30-16:00; off "Thanksgiving, Christmas Day"; "See website for hours around holidays"'
    periods = parse_opening_hours(hours)
    assert periods and len(periods) == 7 and periods[0]["close"]["hour"] == 16  # its own 9:30-16:00, every day
    assert parse_opening_hours("Tu-Su 10:00-17:00; Mo off") and len(parse_opening_hours("Tu-Su 10:00-17:00; Mo off")) == 6
