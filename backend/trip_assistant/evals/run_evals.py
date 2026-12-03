"""Grounding evals: ask the real model the questions in cases.py about the fixed Paris trip and score the answers.

    cd backend && source .venv/bin/activate
    python -m trip_assistant.evals.run_evals            # all cases (~16 turns, ~60-80K tokens, a few minutes)
    python -m trip_assistant.evals.run_evals --only hours --json /tmp/evals.json
    python -m trip_assistant.evals.run_evals --only story12    # Story 12's multi-step proposals (12 cases)

It runs the same agent loop, tools and prompt as the app (no Firestore: the trip and its places are in memory),
with no weather service and no TomTom, so answers are deterministic data-wise. Calls are paced to stay under the
free tier's tokens-per-minute limit. Exit code 1 when fewer than --min-pass of the cases pass. Run it after changing
the prompt, the tools or the model, and paste the summary into the PR.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from datetime import date
from typing import Any

from app.config import get_settings
from recommendation_system.api import regenerate_day as regen
from trip_assistant.agent.events import ToolStarted, TurnFailed
from trip_assistant.agent.links import ids_in_tool_result
from trip_assistant.agent.loop import (
    EDIT_TURN_DEADLINE_S,
    MAX_EDIT_TOOL_ROUNDS,
    MAX_TOOL_ROUNDS,
    TURN_DEADLINE_S,
    TurnCompleted,
    run_turn,
)
from trip_assistant.attachments.models import Attachment
from trip_assistant.attachments.render import shared_file
from trip_assistant.changes.validate import ProposalCheck
from trip_assistant.context.snapshot import TripSnapshot, build_snapshot
from trip_assistant.evals import barcelona
from trip_assistant.evals.cases import CASES, SHARED_FILES, Case
from trip_assistant.evals.scoring import score
from trip_assistant.llm.client import GroqLLMClient, LLMClient
from trip_assistant.llm.types import Usage
from trip_assistant.llm.usage import TokenBudget
from trip_assistant.prompts.builder import build_messages
from trip_assistant.prompts.context_block import render_trip_section
from trip_assistant.prompts.system import rules_for
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write import WRITE_TOOLS

# Wait before a case until the last minute's spend is under this, so a turn (two or three calls, ~4-6K tokens
# uncached) fits under the free tier's 8K a minute and the run measures the assistant, not the rate limit.
PACE_TOKENS = 2000
# As the app gives them: the trip's owner gets the edit tools, a viewer only the lookups.
EDITOR_TOOLS = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)
VIEWER_TOOLS = ToolRegistry(READ_TOOLS)


@dataclass
class CaseResult:
    name: str
    passed: bool
    answer: str
    tools: list[str] = field(default_factory=list)
    change_log: list[str] = field(default_factory=list)
    tool_results: list[str] = field(default_factory=list)  # each "name: result", shortened, for failed cases
    missing: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    bad_links: list[str] = field(default_factory=list)
    error: Optional[str] = None
    total_ms: int = 0
    first_token_ms: Optional[int] = None
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    story12: Optional[dict[str, Any]] = None  # Story 12's measures (story12_measures)


class RecordingCheck(ProposalCheck):
    """The app's proposal check, keeping what each run found (Story 12's evals measure the model, not the check)."""

    def __init__(self, registry: ToolRegistry, question: str) -> None:
        super().__init__(registry, question)
        self.runs: list[list[str]] = []

    async def issues(self, ctx: ToolContext) -> list[Any]:
        found = await super().issues(ctx)
        self.runs.append([issue.reason for issue in found])
        return found


UNMENTIONED = "which you didn't ask to change"
INVENTED = "isn't one of the trip's places or events"


def _named_date(args: dict[str, Any], snapshot: TripSnapshot) -> Optional[str]:
    numbers = {d.day_index + 1: d.date.isoformat() for d in snapshot.days}
    for key in ("on_date", "date", "new_date"):
        if isinstance(args.get(key), str):
            return str(args[key])[:10]
    for key in ("day", "day_number"):
        if isinstance(args.get(key), int):
            return numbers.get(args[key])
    return None


def _matches(args: dict[str, Any], key: str, value: object, snapshot: TripSnapshot) -> bool:
    parts = [args, *(op for op in args.get("ops") or [] if isinstance(op, dict))]
    for part in parts:
        if key == "date":
            if _named_date(part, snapshot) == value:
                return True
        elif isinstance(part.get(key), list):
            if any(str(value).casefold() in str(item).casefold() for item in part[key]):
                return True
        elif isinstance(value, str) and isinstance(part.get(key), str):
            if part[key].casefold() == value.casefold():
                return True
        elif key in part and part[key] == value:
            return True
    return False


async def story12_measures(case: Case, ctx: ToolContext, check: RecordingCheck, calls: list[tuple[str, dict[str, Any]]],
                           used: list[str], tokens: int) -> dict[str, Any]:
    """Right tools, the constraint values they were called with, stops not from the pool or the turn's events, days
    changed that the message didn't mention (what the model tried, and what reached the proposal), the repair round,
    and tokens."""
    assert ctx.snapshot is not None
    final = [issue.reason for issue in await ProposalCheck(check.registry, check.question).issues(ctx)]
    tried = [reason for run in check.runs for reason in run]
    missing = [f"{tool}.{key}={value}" for tool, key, value in case.constraints
               if not any(name == tool and _matches(args, key, value, ctx.snapshot) for name, args in calls)]
    repair = "n/a"
    if check.runs and check.runs[0]:
        repair = "fixed" if len(check.runs) > 1 and not check.runs[-1] and not ctx.change_draft.is_empty else "left out"
    starts_ok: Optional[bool] = None
    if case.starts_after is not None:
        on, earliest = case.starts_after
        day = next((d for d in ctx.change_draft.days or () if d.date.isoformat() == on), None)
        starts_ok = day is not None and bool(day.activities) and min(a.start_time for a in day.activities) >= earliest
    return {
        "right_tools": all(tool in used for tool in case.tools),
        "constraints": len(case.constraints), "constraints_met": len(case.constraints) - len(missing),
        "missing_constraints": missing,
        "invented_tried": sum(INVENTED in r for r in tried), "invented_final": sum(INVENTED in r for r in final),
        "unmentioned_tried": sum(UNMENTIONED in r for r in tried),
        "unmentioned_final": sum(UNMENTIONED in r for r in final),
        "repair": repair, "check_runs": check.runs, "starts_ok": starts_ok, "tokens": tokens,
    }


def story12_passed(measures: dict[str, Any]) -> bool:
    return bool(measures["right_tools"] and not measures["missing_constraints"] and measures["invented_final"] == 0
                and measures["unmentioned_final"] == 0 and measures["starts_ok"] is not False)


async def run_case(case: Case, llm: LLMClient) -> CaseResult:
    if case.trip == "barcelona":
        return await run_barcelona_case(case, llm)
    snapshot = build_snapshot(fx.trip_with_hotel() if case.hotel else fx.trip(), fx.days(), fx.latest())
    shared = [SHARED_FILES[key] for key in case.files]
    files = [shared_file(a, snapshot.trip.start_date, snapshot.trip.end_date) for a in shared]

    async def load_attachment(attachment_id: str) -> Optional[Attachment]:
        return next((a for a in shared if a.id == attachment_id), None)

    ctx = ToolContext(trip_id=snapshot.trip_id, trip=snapshot.trip, user_id="eval", snapshot=snapshot,
                      today=fx.MONDAY, preloaded_places=fx.recommendations(), search_places=fx.search_places, find_stop=fx.find_stop,
                      load_place=fx.load_place, shared_files={f.id: f for f in files},
                      load_attachment=load_attachment, can_edit=not case.viewer)
    registry = VIEWER_TOOLS if case.viewer else EDITOR_TOOLS
    known = {a.place_id for d in snapshot.days for a in d.activities if a.place_id}
    prompt = build_messages(rules=rules_for(not case.viewer), trip_section=render_trip_section(snapshot), summary=None,
                            history=[], question=case.question, local_time=case.local_time, files=files)
    result = CaseResult(name=case.name, passed=False, answer="")
    async for event in run_turn(llm=llm, registry=registry, ctx=ctx, prompt=prompt,
                                question=case.question, conversation_id=f"eval-{case.name}",
                                local_time=case.local_time, files=files, known_place_ids=known,
                                known_place_names={a.name: a.place_id for d in snapshot.days for a in d.activities
                                                   if a.place_id},
                                max_tool_rounds=MAX_EDIT_TOOL_ROUNDS if registry.has_writes else MAX_TOOL_ROUNDS,
                                deadline_s=EDIT_TURN_DEADLINE_S if registry.has_writes else TURN_DEADLINE_S):
        if isinstance(event, ToolStarted):
            result.tools.append(event.name)
        elif isinstance(event, TurnFailed):
            result.error = f"{event.code}: {event.message}"
        elif isinstance(event, TurnCompleted):
            turn = event.result
            result.answer = turn.answer
            result.total_ms, result.first_token_ms = turn.total_ms, turn.first_token_ms
            result.prompt_tokens, result.cached_tokens = turn.usage.prompt_tokens, turn.usage.cached_tokens
            result.completion_tokens, result.model = turn.usage.completion_tokens, turn.model
            for message in turn.messages:  # links may also use ids this turn's tools returned
                if message.role == "tool" and message.content:
                    known |= ids_in_tool_result(message.content)
                    result.tool_results.append(f"{message.name}: {message.content[:240]}")
    result.change_log = list(ctx.change_draft.summary)
    if result.error is None:
        verdict = score(case, result.answer, known, result.change_log)
        result.passed, result.missing = verdict.passed, verdict.missing
        result.forbidden, result.bad_links = verdict.forbidden, verdict.bad_links
    return result


async def run_barcelona_case(case: Case, llm: LLMClient) -> CaseResult:
    """A Story 12 case: the generated Barcelona trip, Story 10's sample events and the proposal check, as a turn runs
    in the app (no Firestore: the trip and its places are in memory)."""
    trip = barcelona.trip()
    snapshot = build_snapshot(trip, [d.model_copy(deep=True) for d in barcelona.generated().days], barcelona.latest())
    ctx = ToolContext(trip_id=snapshot.trip_id, trip=trip, user_id="eval", snapshot=snapshot, today=date(2026, 10, 30),
                      preloaded_places=[r.model_copy(deep=True) for r in barcelona.generated().recommendations],
                      find_events=barcelona.fixture_events(), search_places=fx.search_places, find_stop=fx.find_stop,
                      can_edit=True)
    check = RecordingCheck(EDITOR_TOOLS, case.question)
    known = {a.place_id for d in snapshot.days for a in d.activities if a.place_id}
    prompt = build_messages(rules=rules_for(True), trip_section=render_trip_section(snapshot), summary=None,
                            history=[], question=case.question, local_time=case.local_time, files=[])
    result = CaseResult(name=case.name, passed=False, answer="")
    calls: list[tuple[str, dict[str, Any]]] = []
    # The trip's settings read as the stored plan's own, so one day can be planned on its own (as on a real trip).
    original = regen.trip_json_to_generate_request
    regen.trip_json_to_generate_request = lambda data: barcelona.LANDING  # type: ignore[assignment]
    try:
        async for event in run_turn(llm=llm, registry=EDITOR_TOOLS, ctx=ctx, prompt=prompt, question=case.question,
                                    conversation_id=f"eval-{case.name}", local_time=case.local_time,
                                    known_place_ids=known, max_tool_rounds=MAX_EDIT_TOOL_ROUNDS,
                                    deadline_s=EDIT_TURN_DEADLINE_S, proposal_check=check):
            if isinstance(event, ToolStarted):
                result.tools.append(event.name)
            elif isinstance(event, TurnFailed):
                result.error = f"{event.code}: {event.message}"
            elif isinstance(event, TurnCompleted):
                turn = event.result
                result.answer = turn.answer
                result.total_ms, result.first_token_ms = turn.total_ms, turn.first_token_ms
                result.prompt_tokens, result.cached_tokens = turn.usage.prompt_tokens, turn.usage.cached_tokens
                result.completion_tokens, result.model = turn.usage.completion_tokens, turn.model
                for message in turn.messages:
                    for call in message.tool_calls or []:
                        try:
                            args = json.loads(call.arguments or "{}")
                        except json.JSONDecodeError:
                            args = {}
                        calls.append((call.name, args if isinstance(args, dict) else {}))
                    if message.role == "tool" and message.content:
                        known |= ids_in_tool_result(message.content)
                        result.tool_results.append(f"{message.name}: {message.content[:240]}")
        result.change_log = list(ctx.change_draft.summary)
        if result.error is None:
            used = [name for name in result.tools if name != "check_proposal"]
            result.story12 = await story12_measures(case, ctx, check, calls, used,
                                                    result.prompt_tokens + result.completion_tokens)
            verdict = score(case, result.answer, known, result.change_log)
            result.passed = verdict.passed and story12_passed(result.story12)
            result.missing, result.forbidden, result.bad_links = verdict.missing, verdict.forbidden, verdict.bad_links
            result.missing += [f"constraint {m}" for m in result.story12["missing_constraints"]]
            if not result.story12["right_tools"]:
                result.missing.append(f"tools {list(case.tools)}")
    finally:
        regen.trip_json_to_generate_request = original  # type: ignore[assignment]
    return result


def story12_report(results: list[CaseResult]) -> dict[str, object]:
    """Story 12's measures over its cases."""
    done = [r.story12 for r in results if r.story12 is not None]
    if not done:
        return {}
    repairs = [m["repair"] for m in done if m["repair"] != "n/a"]
    return {
        "cases": len(done),
        "right_tools": f"{sum(m['right_tools'] for m in done)}/{len(done)}",
        "constraint_accuracy": f"{sum(m['constraints_met'] for m in done)}/{sum(m['constraints'] for m in done)}",
        "invented_stops_tried": sum(m["invented_tried"] for m in done),
        "invented_stops_proposed": sum(m["invented_final"] for m in done),
        "unmentioned_days_tried": sum(m["unmentioned_tried"] for m in done),
        "unmentioned_days_proposed": sum(m["unmentioned_final"] for m in done),
        "repairs": f"{repairs.count('fixed')} fixed / {len(repairs)} needed",
        "mean_tokens_per_turn": int(statistics.mean(m["tokens"] for m in done)),
        "max_tokens_per_turn": max(m["tokens"] for m in done),
    }


async def run(cases: list[Case], llm: LLMClient) -> list[CaseResult]:
    budget = TokenBudget()
    results: list[CaseResult] = []
    for case in cases:
        while budget.spent() > PACE_TOKENS:
            await asyncio.sleep(2)
        result = await run_case(case, llm)
        budget.record(Usage(prompt_tokens=result.prompt_tokens, cached_tokens=result.cached_tokens,
                            completion_tokens=result.completion_tokens))
        results.append(result)
        mark = "PASS" if result.passed else "FAIL"
        print(f"{mark}  {case.name:26s} {result.total_ms:5d} ms  tools={','.join(result.tools) or '-'}", flush=True)
        if result.change_log:
            print(f"      change: {result.change_log}")
        if result.story12 is not None:
            m = result.story12
            print(f"      story12: tools {'ok' if m['right_tools'] else 'WRONG'}, constraints "
                  f"{m['constraints_met']}/{m['constraints']}, invented {m['invented_tried']}->{m['invented_final']}, "
                  f"unmentioned {m['unmentioned_tried']}->{m['unmentioned_final']}, repair {m['repair']}, "
                  f"tokens {m['tokens']}, model {result.model}"
                  + ("" if m["starts_ok"] is None else f", starts after landing {m['starts_ok']}"))
        if not result.passed:
            for label, items in (("error", [result.error] if result.error else []), ("missing", result.missing),
                                 ("forbidden", result.forbidden), ("bad links", result.bad_links)):
                if items:
                    print(f"      {label}: {items}")
            print(f"      answer: {result.answer[:300]!r}")
            for line in result.tool_results:
                print(f"      tool {line}")
        recent = results[-2:]
        if len(recent) == 2 and all(r.error and r.error.startswith("ASSISTANT_UNAVAILABLE") for r in recent):
            print("\nThe model can't be reached (twice in a row); stopping. Check GROQ_API_KEY and that this network "
                  "can reach api.groq.com: python -m trip_assistant.llm.cache_check", file=sys.stderr)
            break
        if len(recent) == 2 and all(r.error and r.error.startswith("ASSISTANT_BUSY") for r in recent):
            print("\nBoth models are rate limited (twice in a row); stopping. Waits of minutes mean the free tier's "
                  "daily or hourly token allowance is spent: try again later.", file=sys.stderr)
            break
    return results


def summary(results: list[CaseResult]) -> dict[str, object]:
    done = [r for r in results if r.error is None]
    totals = [r.total_ms for r in done]
    firsts = [r.first_token_ms for r in done if r.first_token_ms is not None]
    return {
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "pass_rate": round(sum(r.passed for r in results) / len(results), 3) if results else 0.0,
        "errors": sum(r.error is not None for r in results),
        "median_total_ms": int(statistics.median(totals)) if totals else None,
        "max_total_ms": max(totals) if totals else None,
        "median_first_token_ms": int(statistics.median(firsts)) if firsts else None,
        "mean_prompt_tokens": int(statistics.mean(r.prompt_tokens for r in done)) if done else None,
        "mean_completion_tokens": int(statistics.mean(r.completion_tokens for r in done)) if done else None,
        "cached_tokens": sum(r.cached_tokens for r in done),
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="run only cases with this tag or name")
    parser.add_argument("--min-pass", type=float, default=0.85)
    parser.add_argument("--json", type=Path, help="write every answer and score here")
    args = parser.parse_args(argv)
    settings = get_settings()
    if not settings.groq_api_key:
        print("GROQ_API_KEY is not set in .env", file=sys.stderr)
        return 2
    cases = [c for c in CASES if not args.only or args.only == c.name or args.only in c.tags]
    llm = GroqLLMClient(settings.groq_api_key, settings.groq_model, settings.groq_fallback_model,
                        timeout_s=settings.groq_timeout_s)
    started = time.monotonic()

    async def go() -> list[CaseResult]:
        try:
            return await run(cases, llm)
        finally:
            await llm.aclose()

    results = asyncio.run(go())
    report = summary(results)
    print(f"\n{report['passed']}/{report['cases']} passed ({report['pass_rate']:.0%}) in "
          f"{time.monotonic() - started:.0f}s; " + json.dumps({k: v for k, v in report.items() if k not in ('cases', 'passed')}))
    story12 = story12_report(results)
    if story12:
        print("Story 12: " + json.dumps(story12))
    if args.json:
        args.json.write_text(json.dumps({"summary": report, "story12": story12,
                                         "results": [asdict(r) for r in results]}, indent=2, default=str))
    return 0 if float(str(report["pass_rate"])) >= args.min_pass and not report["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
