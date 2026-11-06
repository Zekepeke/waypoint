"""US1-3: the test suite that validates the acceptance criteria of User Stories 1-3.

    python3 scripts/us1_3.py              # from the repo root (or: cd frontend && npm run test:US1-3)
    python3 scripts/us1_3.py --story 2    # one story's criteria only

Runs the backend tests (pytest, in backend/) and the frontend tests (vitest, in frontend/) that check each criterion,
then prints every criterion with what checked it and whether it passed. Exits non-zero if any test failed, or a test
a criterion names no longer exists (renamed or removed: the criterion would go unchecked). No external APIs are
called: places, flights and hotels are fakes, and nothing spends Geoapify, flight or Groq quota.

  US1  Excluded locations and activities, and switching flight and hotel suggestions off
  US2  Preferred airlines and hotels, the suggested flight and hotels, swaps, the calendar and the cost tracker
  US3  Round trips, additional stops and destinations, and suggested places to add

Each criterion lists its tests: backend ones by pytest id (backend/...), described in BACKEND_TESTS, and frontend ones by
file and the start of the test's full name ("describe > test"; "" takes every test in the file), described with it.
The report prints every test under its criterion with what it checks: "ok" passed, "FAIL" failed, "MISS" not found.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
ACC = "recommendation_system/tests/acceptance"
FE_ACC = "src/test/acceptance"
FE_US = "src/test/us1-3"


@dataclass
class Criterion:
    id: str
    text: str
    backend: list[str] = field(default_factory=list)  # "path.py::test_name" (described in BACKEND_TESTS)
    # (file, start of the full test name, what those tests check); each test found prints with its own name too
    frontend: list[tuple[str, str, str]] = field(default_factory=list)


def be(file: str, *tests: str) -> list[str]:
    return [f"{ACC}/{file}::{t}" for t in tests]


# What each backend test checks, in a line (printed beside its result).
BACKEND_TESTS: dict[str, str] = {
    "test_a_profile_keeps_every_kind_of_exclusion":
        "The profile saves excluded locations, activity types, activities, hotel types, airlines and the flight/hotel switches",
    "test_a_new_trip_takes_its_exclusions_and_switches_from_the_form":
        "A new trip is saved with the exclusions and switches chosen on the form",
    "test_a_trips_exclusions_can_be_changed_after_it_is_made":
        "A trip's exclusions can be changed after it's created",
    "test_with_flights_off_no_flight_is_shown_even_one_found_before":
        "With flights off, no flight is shown, even one found earlier",
    "test_with_flights_off_no_side_trip_flight_is_searched":
        "With flights off, no flights between destinations are searched",
    "test_switching_hotels_off_means_no_hotels_are_looked_for":
        "With hotels off, no hotels are searched",
    "test_an_excluded_location_leaves_out_everything_in_and_around_it":
        "Nothing inside (or right around) an excluded location is planned",
    "test_an_excluded_activity_type_is_not_planned":
        "An excluded activity type (e.g. nightlife) is never planned",
    "test_an_excluded_activity_leaves_out_only_that_place":
        "An excluded activity leaves out that one place, not its neighbours",
    "test_activities_saved_by_older_trips_as_excluded_locations_no_longer_empty_the_area_around_them":
        "Older trips' excluded activities still work without blanking the area around them",
    "test_a_city_the_traveler_excluded_is_never_added_on_the_way":
        "An excluded city is never added as a stop on the way",
    "test_a_round_trip_never_comes_home_through_an_excluded_place":
        "A round trip never routes home through an excluded place",
    "test_excluded_places_are_not_suggested_as_stops_to_add":
        "Excluded places never appear in the suggested places to add",
    "test_flights_on_an_avoided_airline_never_show_and_picking_counts_the_rest":
        "Flights on avoided airlines never show; picking counts only the flights shown",
    "test_a_side_trip_only_avoided_airlines_fly_is_driven_instead":
        "A leg only avoided airlines fly is driven instead",
    "test_avoided_kinds_of_place_to_stay_are_never_offered":
        "Excluded kinds of places to stay (e.g. hostels) are never offered",
    "test_with_flights_off_the_plan_prices_no_flights_not_even_the_side_trips":
        "With flights off, the plan's budget prices no flights at all",
    "test_no_hotels_are_looked_for_after_generating_when_hotels_are_off":
        "With hotels off, generating the plan searches no hotels",
    "test_activities_excluded_on_the_planning_page_reach_the_next_replan":
        "Activities excluded on the planning page stay out of the next replan",
    "test_an_activity_excluded_without_replanning_is_not_suggested_again":
        "An activity excluded without replanning is no longer suggested",
    "test_bare_names_left_in_excluded_activities_by_an_early_draft_still_read":
        "Excluded activities saved in an older format still load",
    "test_the_profile_holds_several_preferred_airlines_and_stay_types_to_prefer_and_avoid":
        "The profile holds several preferred airlines and hotel types to prefer and avoid",
    "test_profiles_and_trips_saved_with_one_airline_read_it_as_their_list":
        "Profiles and trips saved with a single airline read it as their list",
    "test_the_preferred_airlines_are_saved_with_the_first_as_the_one":
        "Preferred airlines are saved in order, the first as the default",
    "test_a_destination_trip_is_made_with_its_airlines_and_stay_types":
        "A destination trip is created with its chosen airlines and hotel types",
    "test_the_planning_page_gets_the_suggested_flight_and_its_options":
        "The planning page gets the suggested flight and the other options",
    "test_a_flight_on_the_preferred_airline_is_chosen_when_one_is_available":
        "A flight on a preferred airline is chosen when one is available",
    "test_each_stay_gets_suggested_hotels_with_one_chosen_and_others_to_swap_to":
        "Each stay gets a chosen hotel plus others to swap to",
    "test_a_place_is_looked_up_in_one_request_with_preferred_and_everyday_kinds_together":
        "Each place's hotels are found in one request, preferred kinds included",
    "test_a_road_night_uses_the_hotels_the_plan_already_found_there":
        "A night on the road reuses hotels the plan already found there",
    "test_the_hotels_are_looked_for_once_however_many_requests_ask_while_they_are_found":
        "Hotels are searched once, however many requests ask at the same time",
    "test_generating_a_road_trip_starts_looking_for_its_hotels_right_away":
        "Hotels are searched as soon as a road trip's plan is saved",
    "test_swapping_the_flight_saves_the_pick":
        "Swapping the flight saves the pick with the trip",
    "test_a_flight_the_traveler_picked_is_kept_and_says_a_preferred_one_is_there":
        "A flight the traveler picked is kept, with a note a preferred one exists",
    "test_swapping_a_side_trip_flight_saves_the_pick_with_the_trip":
        "Swapping a flight between destinations saves the pick",
    "test_a_side_trip_pick_counts_only_the_flights_shown_and_needs_the_version":
        "A side-trip pick counts only flights shown and needs the trip's version",
    "test_swapping_a_stays_hotel_changes_only_that_stay":
        "Swapping a stay's hotel changes only that stay",
    "test_coming_back_from_the_last_extra_destination_is_the_same_day_as_the_flight_home":
        "The flight back from the last extra destination is on the same day as the flight home",
    "test_the_night_before_the_day_home_is_booked_where_the_traveler_is":
        "The last night is booked where the traveler is, with no night after the day home",
    "test_a_round_trip_books_no_hotel_for_the_night_it_gets_home":
        "A round trip books no hotel for the night it gets home",
    "test_flights_to_the_additional_destinations_are_priced_with_the_trip":
        "Flights to the extra destinations are counted in the trip's cost",
    "test_a_road_trips_round_trip_and_stops_on_the_way_are_saved_and_planned":
        "A road trip's round trip and stops on the way are saved and planned in order",
    "test_a_destination_trips_extra_destinations_are_saved_and_planned":
        "A destination trip's extra destinations are saved and planned",
    "test_each_additional_stop_is_on_the_route_with_activities_there":
        "Each additional stop is on the route, in order, with activities there",
    "test_a_long_drive_with_days_to_spare_adds_a_city_worth_a_stop_on_the_way":
        "A long drive with spare days adds a city worth stopping at",
    "test_a_stop_added_to_a_road_trip_goes_where_it_adds_the_least_driving":
        "An added stop goes where it adds the least driving",
    "test_a_drive_a_little_over_the_daily_maximum_is_one_day":
        "A drive slightly over the daily limit stays one day",
    "test_no_driving_day_of_a_road_trip_is_a_stub_after_a_full_one":
        "No driving day is a short leftover after a full one",
    "test_every_driving_day_stays_near_the_daily_maximum":
        "No driving day runs much over the daily limit",
    "test_a_round_trip_comes_home_by_a_route_of_its_own":
        "A round trip comes home by a different route than the way out",
    "test_the_way_home_has_different_activities_than_the_way_out":
        "The way home has different activities than the way out",
    "test_a_round_trip_with_no_destination_goes_as_far_as_its_days_allow":
        "A round trip with no destination picks one as far as the days allow",
    "test_a_round_trip_too_short_for_any_destination_asks_for_one":
        "A round trip too short for any destination asks for one",
    "test_breakfast_after_a_night_on_the_road_is_in_town_or_ahead_never_back_the_way_the_trip_came":
        "Breakfast after a night on the road is in town or ahead, never back the way",
    "test_each_additional_destination_gets_its_own_days_and_suggestions":
        "Each extra destination gets its own days, suggestions and flights there and back",
    "test_a_destination_trips_last_day_is_only_the_way_home":
        "A destination trip's last day holds only the way home",
    "test_a_destination_trip_is_offered_places_within_reach_to_add":
        "A destination trip is offered places within reach to add",
    "test_a_road_trip_is_offered_places_just_off_its_road_in_driving_order":
        "A road trip is offered places just off its road, in driving order",
    "test_adding_a_suggested_place_makes_it_an_additional_destination":
        "Adding a suggested place makes it a stop (and not twice)",
    "test_the_suggested_places_come_with_their_photos_and_none_is_looked_up_again":
        "Suggested places come with stored photos, none looked up again",
}


CRITERIA: list[Criterion] = [
    # ---- User Story 1 ----
    Criterion(
        "US1-AC1",
        "The preferences page offers locations and activity types not to suggest, and hotels and flights not to suggest",
        backend=be("test_exclusions.py", "test_a_profile_keeps_every_kind_of_exclusion"),
        frontend=[(f"{FE_US}/preferencesPage.test.tsx", "US1 AC1",
                   "Preferences page: location, activity-type, hotel and airline exclusions and the flight/hotel switches are there")],
    ),
    Criterion(
        "US1-AC2",
        "The trip creation page starts with the profile's excluded locations, activity types, hotels and flights",
        backend=be("test_exclusions.py", "test_a_new_trip_takes_its_exclusions_and_switches_from_the_form"),
        frontend=[(f"{FE_US}/tripForm.test.tsx", "US1 AC2",
                   "Trip form: opens with the profile's exclusions already filled in")],
    ),
    Criterion(
        "US1-AC3",
        "The trip creation page can change the trip's exclusions and switch flight and hotel suggestions off",
        backend=be("test_exclusions.py", "test_a_trips_exclusions_can_be_changed_after_it_is_made")
        + be("test_flights_and_hotels.py",
             "test_with_flights_off_no_flight_is_shown_even_one_found_before",
             "test_with_flights_off_no_side_trip_flight_is_searched",
             "test_switching_hotels_off_means_no_hotels_are_looked_for"),
        frontend=[(f"{FE_US}/tripForm.test.tsx", "US1 AC3",
                   "Trip form: exclusions can be changed and flights/hotels switched off for the trip"),
                  (f"{FE_ACC}/preferences.test.tsx", "airlines to prefer or avoid, one card each > can't be changed",
                   "Airline cards lock while flight suggestions are off")],
    ),
    Criterion(
        "US1-AC4",
        "A trip's excluded options don't appear in its plan",
        backend=be("test_exclusions.py",
                   "test_an_excluded_location_leaves_out_everything_in_and_around_it",
                   "test_an_excluded_activity_type_is_not_planned",
                   "test_an_excluded_activity_leaves_out_only_that_place",
                   "test_activities_saved_by_older_trips_as_excluded_locations_no_longer_empty_the_area_around_them",
                   "test_a_city_the_traveler_excluded_is_never_added_on_the_way",
                   "test_a_round_trip_never_comes_home_through_an_excluded_place",
                   "test_excluded_places_are_not_suggested_as_stops_to_add")
        + be("test_flights_and_hotels.py",
             "test_flights_on_an_avoided_airline_never_show_and_picking_counts_the_rest",
             "test_a_side_trip_only_avoided_airlines_fly_is_driven_instead",
             "test_avoided_kinds_of_place_to_stay_are_never_offered",
             "test_with_flights_off_the_plan_prices_no_flights_not_even_the_side_trips")
        + be("test_planning_reliability.py", "test_no_hotels_are_looked_for_after_generating_when_hotels_are_off"),
    ),
    Criterion(
        "US1-AC5",
        "The planning page excludes activities from the suggestions or the itinerary",
        backend=be("test_exclusions.py",
                   "test_activities_excluded_on_the_planning_page_reach_the_next_replan",
                   "test_an_activity_excluded_without_replanning_is_not_suggested_again",
                   "test_bare_names_left_in_excluded_activities_by_an_early_draft_still_read"),
        frontend=[("src/app/trip-planning/page.test.tsx", "US1 AC5",
                   "Planning page: excluding a suggestion or itinerary stop saves it, with no replan")],
    ),
    # ---- User Story 2 ----
    Criterion(
        "US2-AC1",
        "The preferences page selects preferred airline(s) and hotel(s)",
        backend=be("test_flights_and_hotels.py",
                   "test_the_profile_holds_several_preferred_airlines_and_stay_types_to_prefer_and_avoid",
                   "test_profiles_and_trips_saved_with_one_airline_read_it_as_their_list",
                   "test_the_preferred_airlines_are_saved_with_the_first_as_the_one"),
        frontend=[(f"{FE_US}/preferencesPage.test.tsx", "US2 AC1",
                   "Preferences page: preferred airlines and hotel types, several allowed"), (f"{FE_ACC}/preferences.test.tsx", "",
                   "Include/exclude cards for airlines and hotel types")],
    ),
    Criterion(
        "US2-AC2",
        "The trip creation page selects airlines (destination trips only) and kinds of places to stay to suggest",
        backend=be("test_flights_and_hotels.py", "test_a_destination_trip_is_made_with_its_airlines_and_stay_types"),
        frontend=[(f"{FE_US}/tripForm.test.tsx", "US2 AC2",
                   "Trip form: airlines on destination trips only, and hotel types to include")],
    ),
    Criterion(
        "US2-AC3",
        "The planning page shows a suggested flight and suggested hotels for the trip",
        backend=be("test_flights_and_hotels.py",
                   "test_the_planning_page_gets_the_suggested_flight_and_its_options",
                   "test_a_flight_on_the_preferred_airline_is_chosen_when_one_is_available",
                   "test_each_stay_gets_suggested_hotels_with_one_chosen_and_others_to_swap_to",
                   "test_a_place_is_looked_up_in_one_request_with_preferred_and_everyday_kinds_together",
                   "test_a_road_night_uses_the_hotels_the_plan_already_found_there",
                   "test_the_hotels_are_looked_for_once_however_many_requests_ask_while_they_are_found")
        + be("test_planning_reliability.py", "test_generating_a_road_trip_starts_looking_for_its_hotels_right_away"),
        frontend=[(f"{FE_US}/planningTravel.test.tsx", "US2 AC3",
                   "Planning page: the map's suggested flight and each day's hotel")],
    ),
    Criterion(
        "US2-AC4",
        "Clicking a flight or hotel shows suggested swaps for it",
        backend=be("test_flights_and_hotels.py",
                   "test_swapping_the_flight_saves_the_pick",
                   "test_a_flight_the_traveler_picked_is_kept_and_says_a_preferred_one_is_there",
                   "test_swapping_a_side_trip_flight_saves_the_pick_with_the_trip",
                   "test_a_side_trip_pick_counts_only_the_flights_shown_and_needs_the_version",
                   "test_swapping_a_stays_hotel_changes_only_that_stay"),
        frontend=[(f"{FE_US}/planningTravel.test.tsx", "US2 AC4",
                   "Planning page: flight and hotel swap lists, and picking one swaps it"),
                  (f"{FE_ACC}/flightsAndCosts.test.tsx", "a flight not on a preferred airline",
                   "Preferred-airline notice and its swap button")],
    ),
    Criterion(
        "US2-AC5",
        "The calendar page shows the flight and travel times and the hotels",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_coming_back_from_the_last_extra_destination_is_the_same_day_as_the_flight_home",
                   "test_the_night_before_the_day_home_is_booked_where_the_traveler_is")
        + be("test_planning_reliability.py", "test_a_round_trip_books_no_hotel_for_the_night_it_gets_home"),
        frontend=[(f"{FE_ACC}/calendar.test.tsx", "",
                   "Calendar: flights with times, drives, check-ins, nights and check-outs")],
    ),
    Criterion(
        "US2-AC6",
        "The planning page's cost tracker includes plane and hotel costs",
        backend=be("test_round_trips_and_extra_stops.py", "test_flights_to_the_additional_destinations_are_priced_with_the_trip")
        + be("test_flights_and_hotels.py", "test_with_flights_off_the_plan_prices_no_flights_not_even_the_side_trips"),
        frontend=[(f"{FE_ACC}/flightsAndCosts.test.tsx", "the cost tracker",
                   "Cost tracker: adds every flight and every stay"),
                  (f"{FE_ACC}/flightsAndCosts.test.tsx", "the collapsed budget figure",
                   "Header budget: shows the tracker's full total")],
    ),
    # ---- User Story 3 ----
    Criterion(
        "US3-AC1",
        "The trip creation page toggles a round trip and additional stops (road trip) or destinations (destination trip)",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_a_road_trips_round_trip_and_stops_on_the_way_are_saved_and_planned",
                   "test_a_destination_trips_extra_destinations_are_saved_and_planned"),
        frontend=[(f"{FE_US}/tripForm.test.tsx", "US3 AC1",
                   "Trip form: round trip switch, stops along the way, extra destinations"), ("src/app/trips/create/roundTripDestination.test.tsx", "",
                   "Trip form: turning Round Trip on or off keeps the chosen destination")],
    ),
    Criterion(
        "US3-AC2",
        "A road trip's additional stops are detours on its route, with activities there",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_each_additional_stop_is_on_the_route_with_activities_there",
                   "test_a_long_drive_with_days_to_spare_adds_a_city_worth_a_stop_on_the_way",
                   "test_a_stop_added_to_a_road_trip_goes_where_it_adds_the_least_driving")
        + be("test_planning_reliability.py",
             "test_a_drive_a_little_over_the_daily_maximum_is_one_day",
             "test_no_driving_day_of_a_road_trip_is_a_stub_after_a_full_one",
             "test_every_driving_day_stays_near_the_daily_maximum"),
        frontend=[(f"{FE_ACC}/tripRoutes.test.ts", "a road trip's driving day on the map",
                   "Map: a driving day's line reaches that night's hotel")],
    ),
    Criterion(
        "US3-AC3",
        "A round trip comes home by its own route, with activities distinct from the way out, sized to the trip",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_a_round_trip_comes_home_by_a_route_of_its_own",
                   "test_the_way_home_has_different_activities_than_the_way_out",
                   "test_a_round_trip_with_no_destination_goes_as_far_as_its_days_allow",
                   "test_a_round_trip_too_short_for_any_destination_asks_for_one")
        + be("test_planning_reliability.py",
             "test_breakfast_after_a_night_on_the_road_is_in_town_or_ahead_never_back_the_way_the_trip_came"),
    ),
    Criterion(
        "US3-AC4",
        "Additional destinations are flown to (shown on the map) with suggestions of their own, and a flight back",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_each_additional_destination_gets_its_own_days_and_suggestions",
                   "test_flights_to_the_additional_destinations_are_priced_with_the_trip",
                   "test_a_destination_trips_last_day_is_only_the_way_home",
                   "test_coming_back_from_the_last_extra_destination_is_the_same_day_as_the_flight_home"),
        frontend=[(f"{FE_ACC}/tripRoutes.test.ts", "the flights of a trip with an additional destination",
                   "Map: flights out, between destinations, back to the main one and home")],
    ),
    Criterion(
        "US3-AC5",
        "The planning page suggests additional stops (road trip) or destinations (destination trip) to add",
        backend=be("test_round_trips_and_extra_stops.py",
                   "test_a_destination_trip_is_offered_places_within_reach_to_add",
                   "test_a_road_trip_is_offered_places_just_off_its_road_in_driving_order",
                   "test_adding_a_suggested_place_makes_it_an_additional_destination",
                   "test_the_suggested_places_come_with_their_photos_and_none_is_looked_up_again")
        + be("test_exclusions.py", "test_excluded_places_are_not_suggested_as_stops_to_add"),
        frontend=[("src/components/planning/SuggestedPlacesPanel.test.tsx", "",
                   "Suggested places panel: reasons, distances, picking on the map, adding")],
    ),
]


# ---- running them -------------------------------------------------------------------------------------------------


def _python() -> str:
    venv = BACKEND / ".venv" / "bin" / "python"
    return str(venv) if venv.exists() else sys.executable


def _results(junit: Path, key) -> dict[str, str]:
    """Each test case's outcome ("passed", "failed", "skipped"), keyed by key(testcase)."""
    out: dict[str, str] = {}
    if not junit.exists():
        return out
    for case in ET.parse(junit).getroot().iter("testcase"):
        outcome = "passed"
        if case.find("failure") is not None or case.find("error") is not None:
            outcome = "failed"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        out[key(case)] = outcome
    return out


def run_backend(tests: list[str], out: Path) -> dict[str, str]:
    junit = out / "backend.xml"
    files = sorted({t.split("::")[0] for t in tests})
    subprocess.run([_python(), "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}", *files],
                   cwd=BACKEND)

    def key(case: ET.Element) -> str:  # classname "recommendation_system.tests.acceptance.test_x", name "test_y"
        path = case.get("classname", "").replace(".", "/") + ".py"
        return f"{path}::{case.get('name', '').split('[')[0]}"
    return _results(junit, key)


def run_frontend(files: list[str], out: Path) -> dict[str, str]:
    junit = out / "frontend.xml"
    subprocess.run(["npx", "vitest", "run", "--reporter=default", "--reporter=junit", f"--outputFile.junit={junit}",
                    *sorted(set(files))], cwd=FRONTEND, env={**os.environ, "FORCE_COLOR": "0"})

    def key(case: ET.Element) -> str:  # classname "src/test/x.test.tsx", name "describe > test"
        return f"{case.get('classname', '')}::{case.get('name', '')}"
    return _results(junit, key)


def main() -> int:
    parser = argparse.ArgumentParser(description="US1-3: run the tests behind User Stories 1-3's acceptance criteria")
    parser.add_argument("--story", type=int, choices=(1, 2, 3), help="only this story's criteria")
    args = parser.parse_args()
    criteria = [c for c in CRITERIA if args.story is None or c.id.startswith(f"US{args.story}-")]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        print("== US1-3: backend tests (pytest) ==", flush=True)
        backend = run_backend([t for c in criteria for t in c.backend], out)
        print("\n== US1-3: frontend tests (vitest) ==", flush=True)
        frontend = run_frontend([f for c in criteria for f, *_ in c.frontend], out)

    print("\n" + "=" * 100)
    print("US1-3 acceptance criteria")
    print("=" * 100)
    failed = 0
    for c in criteria:
        lines: list[tuple[str, str, str]] = []  # (indent, what it checks, outcome; "" for a group's heading)
        for t in c.backend:
            name = t.split("::")[1]
            lines.append(("backend   ", BACKEND_TESTS.get(name, name), backend.get(t, "missing")))
        for file, prefix, what in c.frontend:
            found = [(name.split("::", 1)[1].split(" > ")[-1], outcome) for name, outcome in frontend.items()
                     if name.split("::")[0] == file and name.split("::", 1)[1].startswith(prefix)]
            lines.append(("frontend  ", f"{what}  [{Path(file).name}]", "" if found else "missing"))
            lines += [("            ", test, outcome) for test, outcome in found]
        outcomes = [outcome for *_, outcome in lines if outcome]
        ok = all(outcome in ("passed", "skipped") for outcome in outcomes)
        failed += not ok
        passed = sum(outcome == "passed" for outcome in outcomes)
        print(f"\n{'PASS' if ok else 'FAIL'}  {c.id}  {c.text}  ({passed}/{len(outcomes)} tests passed)")
        for indent, what, outcome in lines:
            mark = {"passed": "ok  ", "skipped": "skip", "": "    "}.get(outcome, outcome.upper()[:4])
            print(f"      {mark}  {indent}{what}")
    print("\n" + "=" * 100)
    print(f"{len(criteria) - failed} of {len(criteria)} criteria pass" + (f", {failed} fail" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
