#!/usr/bin/env python3
"""Run the unit tests behind a Sprint 2 user story (8, 9 or 10) with one command.

    python3 scripts/story_tests.py 8          # Story 8: asking the trip assistant questions
    python3 scripts/story_tests.py 9          # Story 9: plain-language edits (preview, apply, discard, undo)
    python3 scripts/story_tests.py 10         # Story 10: shared files and conflict warnings
    python3 scripts/story_tests.py all        # all three
    python3 scripts/story_tests.py 9 --no-emulator   # skip the Firestore emulator tests
    python3 scripts/story_tests.py 8 -q              # totals only, without the line per test

Each story runs its backend pytest files (inside the Firestore emulator when the story has emulator tests and the
Firebase CLI is installed) and its frontend vitest files, then lists every test with a sentence on what it checks
and ends with the count and percentage passed. Nothing here calls Groq or any other outside service. Run it from
anywhere, without activating the venv; it needs backend/.venv and frontend/node_modules.

A test's sentence is its docstring, or its name made into a sentence (backend), or its title (frontend).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
PYTHON = BACKEND / ".venv" / "bin" / "python"
TESTS = "trip_assistant/tests"
MARKS = {"passed": "✓", "failed": "✗", "skipped": "-", "not run": "?"}


@dataclass(frozen=True)
class Story:
    title: str
    checks: list[str]
    backend: list[str]
    frontend: list[str]
    emulator: list[str] = field(default_factory=list)
    # Backend files that run without the emulator but have some tests that need it (they skip themselves without):
    # run them inside the emulator when it's available.
    uses_emulator: bool = False


@dataclass(frozen=True)
class TestResult:
    file: str
    description: str
    outcome: str  # passed, failed, skipped, not run


STORIES: dict[str, Story] = {
    "8": Story(
        title="Story 8 - ask the trip assistant about the trip",
        checks=[
            "8.1 a new conversation per opening; only trip members get in (403 otherwise)",
            "8.2 'open near my hotel' uses the saved hotel; closed places left out, hours never assumed",
            "8.3 answers come from the trip's data; tools say when the trip doesn't have it",
            "8.4 replies stream; the model falls back; an error shows Retry and keeps the question",
            "8.5 conversations are listed per trip with full history and stored in Firestore",
        ],
        backend=[f"{TESTS}/test_{name}.py" for name in (
            "conversations_api", "messages_stream", "agent_loop", "llm_client", "prompts_and_storage", "read_tools",
            "hotel_tools", "nearby", "hours", "context", "trip_info_tools", "weather_context")],
        emulator=[f"{TESTS}/test_firestore_store.py"],
        frontend=["src/components/assistant/AssistantPanel.test.tsx",
                  "src/components/assistant/AssistantPlaceCard.test.tsx",
                  "src/lib/assistantFormat.test.ts", "src/lib/assistantCache.test.ts"],
    ),
    "9": Story(
        title="Story 9 - plain-language edits",
        checks=[
            "9.1 proposing never touches the trip; relaxing a day keeps must-visits",
            "9.2 Apply saves the change (409 when stale); Discard writes nothing",
            "9.3 a swapped-in place takes the slot and warns if it's closed then",
            "9.4 date, pace and destination changes are checked like their own routes check them",
            "9.5 Undo restores exactly; each change is one Firestore transaction",
        ],
        backend=[f"{TESTS}/test_{name}.py" for name in ("write_tools", "changes_api", "trip_changes")],
        emulator=[f"{TESTS}/test_firestore_changes.py"],
        frontend=["src/components/assistant/AssistantChanges.test.tsx", "src/lib/changePreview.test.ts"],
    ),
    "10": Story(
        title="Story 10 - shared files and conflict warnings",
        checks=[
            "10.1 type comes from the file's contents; wrong type or over 10 MB is refused clearly",
            "10.2 .ics, PDF and image bookings become dated, timed items at the place at their address",
            "10.3 closed, overlap and travel-time warnings give the exact reason",
            "10.4 rain and budget warnings give the forecast or the amount over (counting the hotel)",
            "10.5 every alternative offered is re-checked; Apply this instead / Apply anyway",
        ],
        backend=[f"{TESTS}/test_{name}.py" for name in ("attachments", "shared_files", "conflicts")],
        frontend=["src/components/assistant/AssistantFiles.test.tsx"],
    ),
}


def run(label: str, command: list[str], cwd: Path, env: dict[str, str] | None = None) -> bool:
    print(f"\n--- {label}\n$ {shlex.join(command)}", flush=True)
    return subprocess.run(command, cwd=cwd, env=env).returncode == 0


def run_backend(story: Story, use_emulator: bool, report: Path) -> tuple[bool, list[TestResult]]:
    env = {**os.environ, "STORY_REPORT": str(report),
           "PYTHONPATH": os.pathsep.join(filter(None, [str(SCRIPTS), os.environ.get("PYTHONPATH")]))}
    files = story.backend + (story.emulator if use_emulator else [])
    pytest = [str(PYTHON), "-m", "pytest", "-q", "-p", "story_report_plugin", *files]
    wants_emulator = bool(story.emulator) or story.uses_emulator
    if wants_emulator and use_emulator:
        # One pytest run inside the emulator, so the emulator files run instead of skipping.
        inner = f"cd {shlex.quote(str(BACKEND))} && FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 {shlex.join(pytest)}"
        ok = run("backend (pytest, with the Firestore emulator)",
                 ["firebase", "emulators:exec", "--only", "firestore", "--project", "demo-waypoint", inner], ROOT, env)
    else:
        if story.emulator:
            print(f"\n(skipping {', '.join(Path(f).name for f in story.emulator)}: no Firestore emulator)")
        elif story.uses_emulator:
            print("\n(no Firestore emulator: the end-to-end tests that need it will be skipped)")
        ok = run("backend (pytest)", pytest, BACKEND, env)
    if not report.exists():
        return False, []
    return ok, [TestResult(t["file"], t["description"], t["outcome"]) for t in json.loads(report.read_text())]


def run_frontend(story: Story, report: Path) -> tuple[bool, list[TestResult]]:
    ok = run("frontend (vitest)", ["npx", "vitest", "run", "--reporter=dot", "--reporter=json",
                                   f"--outputFile.json={report}", *story.frontend], FRONTEND)
    if not report.exists():
        return False, []
    results: list[TestResult] = []
    for test_file in json.loads(report.read_text())["testResults"]:
        for test in test_file["assertionResults"]:
            title = test["title"].strip()
            outcome = {"passed": "passed", "failed": "failed"}.get(test["status"], "skipped")
            results.append(TestResult(Path(test_file["name"]).name, title[:1].upper() + title[1:].rstrip(".") + ".",
                                      outcome))
    return ok, results


def list_tests(heading: str, results: list[TestResult]) -> None:
    print(f"\n{heading}")
    current = None
    shown: dict[tuple[str, str], list[str]] = {}  # a parametrized test is one line with its cases counted
    for r in results:
        shown.setdefault((r.file, r.description), []).append(r.outcome)
    for (file, description), outcomes in shown.items():
        if file != current:
            print(f"  {file}")
            current = file
        worst = next((o for o in ("failed", "not run", "skipped") if o in outcomes), "passed")
        cases = f"  ({len(outcomes)} cases)" if len(outcomes) > 1 else ""
        print(f"    {MARKS[worst]} {description}{cases}")


def tally(results: list[TestResult]) -> str:
    passed = sum(r.outcome == "passed" for r in results)
    skipped = sum(r.outcome == "skipped" for r in results)
    counted = len(results) - skipped
    percent = f"{passed / counted:.0%}" if counted else "-"
    return f"{passed}/{counted} passed ({percent})" + (f", {skipped} skipped" if skipped else "")


def run_story(story: Story, key: str, use_emulator: bool, quiet: bool, scratch: Path) -> tuple[bool, list[TestResult]]:
    print(f"\n{'=' * 78}\n{story.title}\n{'=' * 78}")
    for line in story.checks:
        print(f"  {line}")
    backend_ok, backend = run_backend(story, use_emulator, scratch / f"backend-{key}.json")
    frontend_ok, frontend = run_frontend(story, scratch / f"frontend-{key}.json")
    if not quiet:
        list_tests("Backend tests (pytest)", backend)
        list_tests("Frontend tests (vitest)", frontend)
    print(f"\n{story.title}")
    print(f"  backend   {tally(backend)}" + ("" if backend_ok else "  - pytest reported a failure, see above"))
    print(f"  frontend  {tally(frontend)}" + ("" if frontend_ok else "  - vitest reported a failure, see above"))
    print(f"  total     {tally(backend + frontend)}")
    ok = backend_ok and frontend_ok and bool(backend) and bool(frontend)
    return ok, backend + frontend


def main(argv: list[str] | None = None, stories: dict[str, Story] = STORIES, doc: str | None = __doc__) -> int:
    """Run the given stories' tests (Sprint 2's by default; scripts/sprint3_tests.py passes Sprint 3's)."""
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("story", choices=[*stories, "all"], help="which story's tests to run")
    parser.add_argument("--no-emulator", action="store_true", help="skip the Firestore emulator tests")
    parser.add_argument("-q", "--quiet", action="store_true", help="only the totals, not a line per test")
    args = parser.parse_args(argv)

    if not PYTHON.exists():
        print(f"{PYTHON} not found: create backend/.venv first (see AGENTS.md)", file=sys.stderr)
        return 2
    if not (FRONTEND / "node_modules").exists():
        print("frontend/node_modules not found: run npm install in frontend/ first", file=sys.stderr)
        return 2
    use_emulator = not args.no_emulator and shutil.which("firebase") is not None
    if not args.no_emulator and not use_emulator:
        print("Firebase CLI not found, so the Firestore emulator tests will be skipped "
              "(npm install -g firebase-tools to run them).")

    keys = list(stories) if args.story == "all" else [args.story]
    with tempfile.TemporaryDirectory(prefix="story-tests-") as scratch:
        outcomes = {key: run_story(stories[key], key, use_emulator, args.quiet, Path(scratch)) for key in keys}

    if len(keys) > 1:
        print(f"\n{'=' * 78}\nAll stories")
        for key, (_, results) in outcomes.items():
            print(f"  Story {key:3s} {tally(results)}")
        print(f"  total     {tally([r for _, results in outcomes.values() for r in results])}")
    return 0 if all(ok for ok, _ in outcomes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
