#!/usr/bin/env bash
# Runs every test for three user stories, story by story, backend and frontend:
#
#   Story 1  Suggested and premade trips: Browse Trips, Suggested for You, the preview, copying a trip
#   Story 2  The trip's shared photo album and journal
#   Story 3  The end of the trip: ending it with a review, the slideshow, the map, Trip Wrapped, downloads
#
# Each story starts with its acceptance tests (backend/app/tests/test_user_stories.py: one per acceptance criterion,
# through the API), then the rest of its backend tests, then its frontend tests (vitest).
#
# Usage:
#   scripts/test-sprint3.sh                 all three stories
#   scripts/test-sprint3.sh 2               one story (1, 2 or 3)
#   scripts/test-sprint3.sh --backend 3     only the backend tests (or --frontend)
#
# Needs the backend's virtualenv (backend/.venv, from the README) and the frontend's node_modules (npm install).
# No API keys or emulator: everything here runs against in-memory fakes.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="$ROOT/backend/.venv/bin/python"
[[ -x "$PYTHON" ]] || PYTHON="python3"

RUN_BACKEND=1
RUN_FRONTEND=1
STORIES=()
for arg in "$@"; do
  case "$arg" in
    --backend) RUN_FRONTEND=0 ;;
    --frontend) RUN_BACKEND=0 ;;
    1|2|3) STORIES+=("$arg") ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown argument: $arg (try --help)" >&2; exit 2 ;;
  esac
done
[[ ${#STORIES[@]} -eq 0 ]] && STORIES=(1 2 3)

title() {
  case "$1" in
    1) echo "Story 1: suggested and premade trips" ;;
    2) echo "Story 2: shared photo album and journal" ;;
    3) echo "Story 3: end-of-trip overview, review and Wrapped" ;;
  esac
}

# Backend: the story's acceptance tests first, then its other test files (paths under backend/).
backend_tests() {
  case "$1" in
    1) echo "app/tests/test_user_stories.py::TestStory1SuggestedTrips
            app/tests/test_browse_pages.py app/tests/test_recommendation_matching.py
            app/tests/test_stored_suggestions.py app/tests/test_derived_styles.py app/tests/test_browse_index.py
            app/tests/test_premade_trips.py app/tests/test_trip_copies.py app/tests/test_ratings.py" ;;
    2) echo "app/tests/test_user_stories.py::TestStory2PhotoAlbumAndJournal
            app/tests/test_trip_album.py app/tests/test_trip_journal.py" ;;
    3) echo "app/tests/test_user_stories.py::TestStory3EndOfTrip
            app/tests/test_trip_ended.py app/tests/test_trip_travel.py app/tests/test_trip_checkoffs.py
            app/tests/test_place_reviews.py app/tests/test_trip_wrapped.py app/tests/test_trip_stats.py
            app/tests/test_trip_export.py app/tests/test_group_budget_api.py" ;;
  esac
}

# Frontend: the pages and components each story's criteria are about (paths under frontend/).
frontend_tests() {
  case "$1" in
    1) echo "src/components/landing/TripShelf.test.tsx src/app/browse/page.test.tsx src/components/browse
            src/lib/browseFilters.test.ts src/lib/premadeTrips.test.ts src/app/trip-preview/page.test.tsx
            src/components/CopyTripDialog.test.tsx" ;;
    2) echo "src/app/trip-album/page.test.tsx src/lib/albumPhoto.test.ts src/lib/photoExif.test.ts
            src/components/trip/TripCompanion.test.tsx" ;;
    3) echo "src/components/trip/TripWrapUp.test.tsx src/components/trip/PlaceReview.test.tsx
            src/components/trip/PlaceReviews.test.tsx src/components/slideshow src/app/trip-wrapped/page.test.tsx
            src/components/wrapped src/app/trip-album/page.test.tsx" ;;
  esac
}

declare -a RESULTS=()
FAILED=0

run() {  # run <label> <dir> <command...>
  local label="$1" dir="$2"
  shift 2
  echo
  echo "── $label"
  if (cd "$dir" && "$@"); then
    RESULTS+=("  ✓ $label")
  else
    RESULTS+=("  ✗ $label")
    FAILED=1
  fi
}

for story in "${STORIES[@]}"; do
  echo
  echo "════════════════════════════════════════════════════════════════════"
  echo " $(title "$story")"
  echo "════════════════════════════════════════════════════════════════════"
  if [[ $RUN_BACKEND -eq 1 ]]; then
    # shellcheck disable=SC2046  # the lists are space-separated paths on purpose
    run "$(title "$story") · backend" "$ROOT/backend" "$PYTHON" -m pytest -q $(backend_tests "$story")
  fi
  if [[ $RUN_FRONTEND -eq 1 ]]; then
    # shellcheck disable=SC2046
    run "$(title "$story") · frontend" "$ROOT/frontend" npx vitest run $(frontend_tests "$story")
  fi
done

echo
echo "Summary"
printf '%s\n' "${RESULTS[@]}"
exit $FAILED
