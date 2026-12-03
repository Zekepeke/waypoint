#!/usr/bin/env python3
"""Run the tests for these user stories at once and print a summary of each:

    export    Exporting a trip to a calendar file (.ics) or a PDF
    sharing   Sharing a trip and making it public (link sharing, Browse Trips, members and roles)
    location  Sharing live locations with the trip's members (Story 38)
    voting    Group voting on suggested activities, and the must-visits a majority adds (Story 41)
    profile   Changing my profile's username and trip style preferences
    trips     Creating and viewing multiple trip plans
    delete    Deleting a trip
    versions  Restoring a trip's earlier versions (Sprint 3 Story 7)
    bookings  Importing my own bookings from a confirmation (Sprint 3 Story 8)
    game      The photo guessing game that builds a trip (Sprint 3 Story 9)

Usage, from anywhere in the repo:
    python3 scripts/test_stories.py                   # every story, backend and frontend
    python3 scripts/test_stories.py voting location   # just these stories
    python3 scripts/test_stories.py versions bookings game   # the Sprint 3 stories
    python3 scripts/test_stories.py --frontend-only   # or --backend-only
    python3 scripts/test_stories.py --no-emulator     # don't start Firestore (its tests are skipped)
    python3 scripts/test_stories.py -v                # show every test's output, not just failures

Several backend tests run against the Firestore emulator. Unless FIRESTORE_EMULATOR_HOST is already set, this
starts it (`firebase emulators:exec`, which needs the Firebase CLI and Java) and runs everything inside it.

Needs backend/.venv set up (see AGENTS.md) and `npm install` done in frontend/. Exits non-zero if any test fails.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

# This version of Vitest needs at least this Node; an older one is swapped for MIN_NODE through npx.
MIN_NODE = (22, 19)
NPX_NODE = "node@22.20.0"

# `firebase emulators:exec` puts its own bundled Node first on PATH, which can't run Vitest; the frontend tests run
# with the PATH this script was started with.
PATH_VAR = "WAYPOINT_TEST_STORIES_PATH"


def _frontend_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = os.environ.get(PATH_VAR, env.get("PATH", ""))
    return env


@dataclass(frozen=True)
class Story:
    title: str
    backend: list[str] = field(default_factory=list)  # pytest paths or node ids, relative to backend/
    frontend: list[str] = field(default_factory=list)  # vitest files, relative to frontend/


TRIPS_API = "app/tests/test_trips_api.py::"

STORIES: dict[str, Story] = {
    # Export runs entirely in the browser (nothing goes through the backend), so it has frontend tests only.
    "export": Story(
        title="Export a trip to .ics / PDF",
        frontend=[
            # Calendar file: one event per timed activity, at the plan's local times; event IDs stay the same when an
            # untimed activity is skipped; commas, semicolons, backslashes and newlines are escaped; events past
            # midnight end the next day, and one with no end time gets an hour; lines over 75 bytes are wrapped
            # without splitting a multi-byte character; the download is named after the trip.
            # PDF: the trip overview (days, totals, budget, pace, cost), one section per planned day in time order,
            # meal / must-visit / walk / drive labels, weather in the traveler's unit, trip and place text escaped so
            # it can't inject HTML, and the print dialog opening from a hidden frame that stays until printing ends.
            # A trip with nothing planned is refused.
            "src/lib/tripExport.test.ts",
            # The export buttons: disabled until the trip loads and while an export runs, a ✓ when done, Google
            # Calendar import steps after an .ics export only, and the error when an export fails.
            "src/components/planning/TripExportOptions.test.tsx",
        ],
    ),
    "sharing": Story(
        title="Share a trip / make it public",
        backend=[
            # Visibility: only the owner can make a trip public (an editor gets 403, signed-out callers 401); a guest
            # can open a public trip; only a public trip can be listed in Browse Trips (422 otherwise), and making it
            # private unlists it; Browse Trips hides member details from guests.
            TRIPS_API + "test_create_trip_with_public_and_sharing_fields",
            TRIPS_API + "test_set_visibility_as_owner_makes_trip_public",
            TRIPS_API + "test_set_visibility_as_editor_forbidden",
            TRIPS_API + "test_set_visibility_without_token_is_401",
            TRIPS_API + "test_get_public_trip_as_guest_success",
            TRIPS_API + "test_set_visibility_lists_and_private_unlists",
            TRIPS_API + "test_set_visibility_listed_but_private_is_422",
            TRIPS_API + "test_browse_trips_as_guest_hides_member_details",
            # What each role (owner, editor, stranger) can do on every route; strangers are turned away before
            # anything is written, and editors can't do what only the owner can.
            "app/tests/test_access.py",
            # Inviting people: searching users, owner-only invites, accepting (the invitee becomes an editor) or
            # declining, the owner removing an editor (who then loses access), and the members list.
            "app/tests/test_members_api.py",
            # Membership stays consistent: joining, leaving (the owner leaving hands ownership on), and old trips
            # being converted to the current membership format without losing anyone.
            "app/tests/test_membership_model.py",
            # firestore.rules on the emulator: who can read and write each document.
            "app/tests/test_firestore_rules.py",
        ],
        frontend=[
            # The Share dialog: only the owner can flip the switches; making a trip public shows the change while it
            # saves; listing needs the trip to be public and making it private unlists it; a failed save goes back
            # to the old value and shows why; copying the link; the Export tab; closing it.
            "src/components/planning/ShareTripModal.test.tsx",
            # The members panel: Owner / Editor badges and pending invites, the owner's search, Invite and Remove
            # (with a confirmation), and an editor seeing only Leave.
            "src/components/planning/TripMembersPanel.test.tsx",
        ],
    ),
    "location": Story(
        title="Share live locations",
        backend=[
            # Storing a position on the member's own doc, moving it, and clearing it when sharing stops; a non-member
            # or removed member can't share and nothing is written; bad coordinates are rejected and updates are
            # rate limited; only members see positions (not a public trip's visitors); the count of who shares
            # updates without bumping the trip version.
            "app/tests/test_location_sharing.py",
        ],
        frontend=[
            # The header switch: its label and tooltip for each state (off, locating, sharing, blocked,
            # unavailable), the "members still see your last location" note, and that it can't be turned on where
            # the browser can't share a location but can still be turned off.
            "src/components/planning/LocationSharingToggle.test.tsx",
            # Fetching members' positions: only while someone shares, every 30 seconds, stopping when they stop.
            "src/lib/useTripLocations.test.ts",
            # "Viewing now": a heartbeat every 30 seconds, paused while the tab is hidden, removed on leaving; others
            # count as viewing while seen in the last minute.
            "src/lib/usePresence.test.ts",
        ],
    ),
    "voting": Story(
        title="Group voting",
        backend=[
            # Voting and taking a vote back; a majority is more than half the members; a winner becomes a must-visit,
            # including a Wikipedia place found again by name nearby, and not-found / off-the-trip / outage cases;
            # a group pick that drops below a majority comes off the list, a hand-added place never does; a vetoed
            # pick isn't added again; votes of people who left don't count; non-members are refused.
            "app/tests/test_suggestion_votes.py",
            # Who may remove what: only the owner removes a group pick; a hand-added place is removed by whoever
            # added it or the owner; a member leaving takes their own places but not the group's.
            "app/tests/test_must_visit_rules_votes.py",
            # Must-visits in Firestore (emulator): the owner removing a group pick vetoes it, adding it by hand lifts
            # the veto, and a pick dropping below a majority comes off without a veto.
            "app/tests/test_must_visit_repo.py",
            # The must-visit API: places are credited to whoever added them, duplicates are refused, and members
            # remove their own while the owner removes any.
            "app/tests/test_must_visit_routes.py",
        ],
        frontend=[
            # The votes listener: everyone's votes shown live, only current members counted, your vote shown at once
            # and dropped if it fails to save, which suggestions were picked or vetoed; sorting by most votes.
            "src/lib/useSuggestionVotes.test.ts",
            # The Vote / ✓ Voted button: the count, who voted, and voting without opening the card.
            "src/components/planning/SuggestionVoteButtons.test.tsx",
            # The must-visit list: who added each place; Remove on a group pick only for the owner, not even the
            # member whose vote decided it; explaining a refused removal.
            "src/components/planning/MustVisitSection.test.tsx",
            # The messages shown when a stop can't be removed: "only the owner can remove a place the group voted
            # for", or ask the member who added it.
            "src/lib/mustVisit.test.ts",
            # The header's must-visit count, which group picks add to.
            "src/components/planning/PlanningHeader.test.tsx",
        ],
    ),
    # No frontend tests yet for the profile page (app/profile) or the preferences page (app/preferences).
    "profile": Story(
        title="Change username / trip styles",
        backend=[
            # Registering: invalid usernames are 422, a taken one is 409 and creates nothing, retrying the same name is
            # fine, two people racing for one name get exactly one winner, availability checks. The profile:
            # reading it (404 until it's complete, 401 signed out), changing the username and the saved preferences
            # (trip styles, accommodations, ...) with PATCH /user/me, rejecting an invalid new username, and fields
            # that come from the sign-in token never being overwritten by the request body.
            "app/tests/test_users_api.py",
        ],
    ),
    "trips": Story(
        title="Create / view multiple trips",
        backend=[
            # Creating a destination trip and a road trip, with their preferences (budget, pace, trip styles) and
            # must-visits stored; a place or route that can't be resolved is 422; a member opening a trip and its
            # plan; listing the caller's own trips (401 signed out).
            TRIPS_API + "test_create_destination_trip_success",
            TRIPS_API + "test_create_road_trip_success",
            TRIPS_API + "test_trip_preferences_fields",
            TRIPS_API + "test_create_trip_stores_must_visit_places_with_who_added_them",
            TRIPS_API + "test_create_destination_trip_invalid_or_unresolvable_location_is_422",
            TRIPS_API + "test_create_road_trip_no_available_route_is_422",
            TRIPS_API + "test_create_road_trip_unroutable_stop_fails",
            TRIPS_API + "test_get_trip_as_member_success",
            TRIPS_API + "test_get_trip_plan_endpoint",
            TRIPS_API + "test_list_trips_without_token_is_401",
            TRIPS_API + "test_list_trips_returns_user_trips",
            # My Trips finds every trip the user is on (owned and shared, in old and new formats) without duplicates,
            # and one failing lookup doesn't hide the rest.
            "app/tests/test_membership_model.py::test_create_trip_puts_the_creator_in_member_ids",
            "app/tests/test_membership_model.py::test_my_trips_merges_member_ids_and_legacy_trips_without_duplicates",
            "app/tests/test_membership_model.py::test_my_trips_finds_a_memberuids_only_trip_as_owner",
            "app/tests/test_membership_model.py::test_a_failing_query_is_logged_and_the_others_still_answer",
        ],
        frontend=[
            # The create-trip form: steps can be visited in any order, and what's missing is listed on the review
            # page (each linking to its step) with nothing sent until it's filled in.
            "src/app/trips/create/freeSteps.test.tsx",
            # Round trips keep the destination the traveler chose instead of the starting city.
            "src/app/trips/create/roundTripDestination.test.tsx",
        ],
    ),
    # No frontend tests yet for deleting a trip from My Trips (app/trips).
    "delete": Story(
        title="Delete a trip",
        backend=[
            # Only the owner can delete (an editor or non-member gets 403), and a missing trip is 404.
            TRIPS_API + "test_delete_trip_as_owner_success",
            TRIPS_API + "test_delete_trip_as_editor_forbidden",
            TRIPS_API + "test_delete_trip_as_non_member_forbidden",
            TRIPS_API + "test_delete_trip_not_found",
            # In Firestore (emulator): every subcollection goes with the trip (days, members, recommendations, ...),
            # other trips are left alone, and deleting twice is harmless.
            "app/tests/test_trip_delete.py",
        ],
    ),
    # Planner-page tests for previewing a version and clicking Restore (app/trip-planning) don't exist yet.
    "versions": Story(
        title="Restore earlier trip versions",
        backend=[
            # One test per acceptance criterion, on the emulator: every edit is listed newest first with who, when and
            # a summary (an edit that changes nothing adds none); a preview shows the earlier plan and settings with
            # stops added, removed and moved, and changes nothing; restoring changes the trip and tells open
            # planners; a restore is a new version and can be undone; a restore from a stale trip, without
            # expectedVersion or of an unknown version is refused; viewers, strangers and visitors can't see or
            # restore versions.
            "app/tests/test_trip_history.py",
            # The version numbers restores rely on: every edit bumps the trip and its live state, a stale edit is a
            # 409 and changes nothing, and reads report the version.
            "app/tests/test_trip_versions.py",
        ],
        frontend=[
            # The history panel: newest first with who, when and what changed; Preview only on earlier versions;
            # reloading when the trip's version moves; a retry when it can't load; how a restore is named.
            "src/components/planning/VersionHistoryPanel.test.tsx",
            # The history button opens the panel, and viewers and visitors don't get it.
            "src/components/planning/PlanningHeader.test.tsx",
            # Other members' open planners reload when the version moves (a restore shows up without a refresh).
            "src/lib/useLiveTrip.test.ts",
            "src/lib/liveTripRefetch.test.tsx",
        ],
    ),
    # Planner-page tests for removing a booking (app/trip-planning) don't exist yet, and reading real confirmations
    # is only tested with the model mocked.
    "bookings": Story(
        title="Import my own bookings",
        backend=[
            # Reading a confirmation: pasted email, a PDF's text and a screenshot each read the right way; every
            # field the review shows; a bad field dropped, not guessed; matching the booked place by address and
            # name, and flights by airport; a file that isn't a confirmation, a damaged PDF, empty text and nothing
            # found; a busy model is retryable; only owners and editors can import, save and remove.
            "trip_assistant/tests/test_booking_import.py",
            # Each booking's slot (restaurants and tours at their times, flights departure to arrival, overnight
            # flights, hotels at check-in); saving puts it in its day and moves what it overlaps; a date outside the
            # trip saves nothing; the same booking twice is refused; removing it puts back what it made way for, with
            # meals and travel times worked out again; strangers and stale versions save nothing.
            "app/tests/test_bookings.py",
            # Booked flights: kept as printed, built from the confirmation, taking the suggested flight's place on
            # the first day and giving it back when removed.
            "app/tests/test_booked_flights.py",
            # Fixed-time stops the bookings are built on: what they overlap goes back to suggestions, they survive
            # planning again and date changes, and the assistant edits around them.
            "app/tests/test_pinned_items.py",
        ],
        frontend=[
            # The Import Booking dialog: pasted text read and every detail editable; saving the corrected booking and
            # listing what moved; a date outside the trip, an unreadable confirmation, nothing found and a wrong
            # file type each say why and add nothing; picking the place by hand; saving only the ticked bookings.
            "src/components/bookings/ImportBookingDialog.test.tsx",
            # The booking's details on its stop: the Booked tag, type, confirmation number, end time and notes.
            "src/components/bookings/BookingDetails.test.tsx",
            # Checking the review (files, airports, dates inside the trip, end after start, hotel check-out), what's
            # sent, the "what moved" message, and where flights, hotels, restaurants and tours are shown in the day.
            "src/lib/bookings.test.ts",
        ],
    ),
    "game": Story(
        title="Photo guessing game",
        backend=[
            # Scoring by distance and the city bonus (names, aliases, accents and typos); a round names nothing and
            # serves its photo through the API; rounds skip places seen recently; keeping and tossing (only after the
            # guess, changeable), with later rounds leaning toward the countries and kinds kept; removing one place
            # or the whole suitcase; the suitcase becoming a trip to the most-kept city with its kept places as
            # must-visits and kept kinds as styles; a place or city the map can't find; another player's round.
            "app/tests/test_game.py",
            # The place pool: which landmarks get in (famous enough, a free photo, a 360° street view, not too many
            # of one kind), summaries, photo credits, the Mapillary lookup, and writing and refreshing the pool.
            "app/tests/test_game_pool.py",
        ],
        frontend=[
            # The game page: the photo or street view with nothing giving the place away, guessing and the reveal,
            # Keep and Toss, five rounds and the total, removing from and emptying the suitcase, and planning the
            # trip (removed again if its plan can't be made).
            "src/app/game/page.test.tsx",
            # Distances, how close a guess was, the suitcase by country and the likely destination.
            "src/lib/game.test.ts",
        ],
    ),
}


@dataclass
class Result:
    story: str
    side: str  # "backend" or "frontend"
    ok: bool
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    note: str = ""


def _count(pattern: str, text: str) -> int:
    match = re.search(pattern, text)
    return int(match.group(1)) if match else 0


def _run(cmd: list[str], cwd: Path, verbose: bool, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Runs cmd and returns its exit code and output (streamed as it runs when verbose)."""
    if verbose:
        print(f"$ {shlex.join(cmd)}", flush=True)
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        lines: list[str] = []
        for line in proc.stdout:
            print(line, end="", flush=True)
            lines.append(line)
        return proc.wait(), "".join(lines)
    done = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return done.returncode, done.stdout


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _on_apple_silicon() -> bool:
    if sys.platform != "darwin":
        return False
    out = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
    return out.stdout.strip() == "1"


def _python_cmd() -> list[str]:
    python = BACKEND / ".venv" / "bin" / "python"
    if not python.exists():
        sys.exit("backend/.venv is missing: set it up first (see 'Running the app' in AGENTS.md).")
    # The venv's Python is a universal binary; under the emulator (or Rosetta) it can start as x86_64, which the
    # installed arm64 packages don't load in.
    return (["arch", "-arm64"] if _on_apple_silicon() else []) + [str(python)]


def _vitest_cmd(files: list[str]) -> list[str]:
    vitest = FRONTEND / "node_modules" / "vitest" / "vitest.mjs"
    if not vitest.exists():
        sys.exit("frontend/node_modules is missing: run `npm install` in frontend/ first.")
    node_args = [str(vitest.relative_to(FRONTEND)), "run", *files]
    node = shutil.which("node", path=_frontend_env()["PATH"]) or "node"
    try:
        version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        major, minor = (int(part) for part in version.lstrip("v").split(".")[:2])
    except (OSError, ValueError):
        major, minor = 0, 0
    if (major, minor) >= MIN_NODE:
        return [node, *node_args]
    return ["npx", "-y", "-p", NPX_NODE, "-c", shlex.join(["node", *node_args])]


def run_backend(name: str, story: Story, verbose: bool) -> Result:
    code, out = _run([*_python_cmd(), "-m", "pytest", "-q", "-rs", *story.backend], BACKEND, verbose)
    out = _strip_ansi(out)
    summary = out.strip().splitlines()[-1] if out.strip() else ""
    result = Result(
        story=name,
        side="backend",
        ok=code == 0,
        passed=_count(r"(\d+) passed", summary),
        failed=_count(r"(\d+) failed", summary) + _count(r"(\d+) errors?", summary),
        skipped=_count(r"(\d+) skipped", summary),
    )
    if result.skipped and "FIRESTORE_EMULATOR_HOST not set" in out:
        result.note = "emulator tests skipped"
    if not result.ok and not verbose:
        print(out)
    return result


def run_frontend(name: str, story: Story, verbose: bool) -> Result:
    code, out = _run(_vitest_cmd(story.frontend), FRONTEND, verbose, _frontend_env())
    out = _strip_ansi(out)
    tests_line = next((line for line in out.splitlines() if line.strip().startswith("Tests ")), "")
    result = Result(
        story=name,
        side="frontend",
        ok=code == 0,
        passed=_count(r"(\d+) passed", tests_line),
        failed=_count(r"(\d+) failed", tests_line),
        skipped=_count(r"(\d+) skipped", tests_line),
    )
    if not result.ok and not verbose:
        print(out)
    return result


def print_summary(results: list[Result]) -> None:
    print("\n" + "=" * 78)
    print(f"{'Story':<34}{'Side':<10}{'Result':<8}{'Passed':>7}{'Failed':>7}{'Skipped':>8}")
    print("-" * 78)
    for r in results:
        title = STORIES[r.story].title
        status = "PASS" if r.ok else "FAIL"
        line = f"{title:<34}{r.side:<10}{status:<8}{r.passed:>7}{r.failed:>7}{r.skipped:>8}"
        print(line + (f"  ({r.note})" if r.note else ""))
    print("-" * 78)
    total = (sum(r.passed for r in results), sum(r.failed for r in results), sum(r.skipped for r in results))
    print(f"{'Total':<52}{total[0]:>7}{total[1]:>7}{total[2]:>8}")
    print("=" * 78)
    if any(r.note for r in results):
        print("Some Firestore emulator tests were skipped. Run without --no-emulator to include them.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stories", nargs="*", metavar="story",
                        help=f"which stories to test ({', '.join(STORIES)}); all when left out")
    side = parser.add_mutually_exclusive_group()
    side.add_argument("--backend-only", action="store_true")
    side.add_argument("--frontend-only", action="store_true")
    parser.add_argument("--no-emulator", action="store_true", help="don't start the Firestore emulator")
    parser.add_argument("-v", "--verbose", action="store_true", help="show every test run's output")
    args = parser.parse_args()
    unknown = [n for n in args.stories if n not in STORIES]
    if unknown:
        parser.error(f"unknown story {', '.join(unknown)} (choose from {', '.join(STORIES)})")
    names = list(dict.fromkeys(args.stories)) or list(STORIES)

    needs_emulator = not args.frontend_only and any(STORIES[n].backend for n in names)
    if needs_emulator and not args.no_emulator and not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        if shutil.which("firebase") is None:
            print("The Firebase CLI isn't installed, so the emulator tests will be skipped "
                  "(npm install -g firebase-tools, or pass --no-emulator to silence this).")
        else:
            # Run this same command again inside the emulator, which sets FIRESTORE_EMULATOR_HOST.
            print("Starting the Firestore emulator...", flush=True)
            inner = shlex.join([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
            env = {**os.environ, PATH_VAR: os.environ.get("PATH", "")}
            return subprocess.run(
                ["firebase", "emulators:exec", "--only", "firestore", inner], cwd=ROOT, env=env
            ).returncode

    results: list[Result] = []
    for name in names:
        story = STORIES[name]
        if story.backend and not args.frontend_only:
            print(f"--- {story.title}: backend", flush=True)
            results.append(run_backend(name, story, args.verbose))
        if story.frontend and not args.backend_only:
            print(f"--- {story.title}: frontend", flush=True)
            results.append(run_frontend(name, story, args.verbose))

    print_summary(results)
    return 0 if results and all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
