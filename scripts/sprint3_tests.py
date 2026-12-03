#!/usr/bin/env python3
"""Run the unit tests behind a Sprint 3 user story (4, 5, 6 or 12) with one command.

    python3 scripts/sprint3_tests.py 4          # Story 4: the group packing list
    python3 scripts/sprint3_tests.py 5          # Story 5: traveling mode (start, check off, finish days, reviews)
    python3 scripts/sprint3_tests.py 6          # Story 6: the group budget (costs, splits, receipts, paying back)
    python3 scripts/sprint3_tests.py 12         # Story 12: several trip changes in one message, one proposal
    python3 scripts/sprint3_tests.py all        # all four
    python3 scripts/sprint3_tests.py 4 --no-emulator   # skip the Firestore emulator tests
    python3 scripts/sprint3_tests.py 6 -q              # totals only, without the line per test

Works like scripts/story_tests.py (Sprint 2): each story runs its backend pytest files (inside the Firestore emulator
when the story has emulator tests and the Firebase CLI is installed) and its frontend vitest files, then lists every
test with a sentence on what it checks and ends with the count and percentage passed. Nothing here calls Groq or any
other outside service: the receipt reader's model is scripted. Run it from anywhere, without activating the venv; it
needs backend/.venv and frontend/node_modules.
"""

from __future__ import annotations

import sys

from story_tests import Story, main

APP = "app/tests"

STORIES: dict[str, Story] = {
    "4": Story(
        title="Story 4 - the group packing list",
        checks=[
            "4.1 generating fills the list with suggestions by category that fit the trip (rain -> umbrella, hike -> shoes)",
            "4.2 a member's own items (category, quantity) and removals are saved and still there after a refresh",
            "4.3 items assigned to members, to Everyone or to nobody are grouped by who's bringing what",
            "4.4 checking off updates 'X of Y packed' (per member on Everyone items) and is saved",
            "4.5 regenerating adds new suggestions and keeps every item members added, assigned or checked off",
        ],
        backend=[f"{APP}/test_packing_rules.py", f"{APP}/test_packing_api.py"],
        uses_emulator=True,  # test_packing_api.py's end-to-end tests run on the emulator
        frontend=["src/lib/packing.test.ts", "src/lib/usePackingList.test.ts",
                  "src/components/packing/PackingSection.test.tsx", "src/components/packing/PackingItemRow.test.tsx"],
    ),
    "5": Story(
        title="Story 5 - traveling mode: start the trip, check off days, review places",
        checks=[
            "5.1 starting a trip in planning makes it traveling, on Day 1",
            "5.2 a traveling trip opens on the current day's activities, in order, with how many are done",
            "5.3 checking off marks it done with the time and updates the count; unchecking reverts both",
            "5.4 finishing the day locks it and moves on, or completes the trip on the last day",
            "5.5 a checked-off place takes 1-5 stars and a review, shown with the username and average; editable",
        ],
        backend=[f"{APP}/test_trip_travel.py", f"{APP}/test_trip_checkoffs.py", f"{APP}/test_place_reviews.py"],
        frontend=["src/components/trip/TripCompanion.test.tsx", "src/components/trip/PlaceReview.test.tsx",
                  "src/components/trip/PlaceReviews.test.tsx"],
    ),
    "6": Story(
        title="Story 6 - the group budget",
        checks=[
            "6.1 members see the group's estimated total and their own share, with hotel rooms split",
            "6.2 an expense split among only who was there leaves everyone else's balance alone",
            "6.3 custom amounts or percentages are owed exactly, and must add up before saving",
            "6.4 a receipt is read into items, tax and tip; each owes their items plus a proportional tax and tip",
            "6.5 Venmo/PayPal open with the amount and trip note; marking it paid clears the balance",
        ],
        backend=[f"{APP}/test_trip_costs.py", f"{APP}/test_splits.py", f"{APP}/test_group_budget_api.py",
                 f"{APP}/test_pay_links.py", "trip_assistant/tests/test_receipt_scan.py"],
        frontend=["src/components/budget/budget.test.tsx", "src/components/budget/budgetOverview.test.tsx",
                  "src/lib/splits.test.ts", "src/lib/tripCosts.test.ts"],
    ),
    "12": Story(
        title="Story 12 - several trip changes in one message, reviewed as one proposal",
        checks=[
            "12.1 a multi-step message makes one proposal listing every change; nothing is saved before Apply",
            "12.2 Apply saves every change in one transaction; Undo returns the trip and removes the change's pins",
            "12.3 each assistant step shows in a live checklist, then 'Checking the proposal'",
            "12.4 the validator (days not mentioned, kept items, overlaps, sources, booking time) gets one repair "
            "round, then what's still wrong is left out and said on the card",
            "12.5 a trip changed since the proposal gives 409 and the card offers Re-propose",
        ],
        backend=["trip_assistant/tests/test_story12_proposals.py", "trip_assistant/tests/test_story12_tools.py",
                 "trip_assistant/tests/test_changes_api.py"],
        emulator=["trip_assistant/tests/test_firestore_story12.py"],
        frontend=["src/components/assistant/AssistantProposals.test.tsx",
                  "src/components/assistant/AssistantChanges.test.tsx"],
    ),
}


if __name__ == "__main__":
    sys.exit(main(stories=STORIES, doc=__doc__))
