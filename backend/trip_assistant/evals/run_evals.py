"""Grounding evals: ask the real model the questions in cases.py about the fixed Paris trip and score the answers.

    cd backend && source .venv/bin/activate
    python -m trip_assistant.evals.run_evals            # all cases (~16 turns, ~60-80K tokens, a few minutes)
    python -m trip_assistant.evals.run_evals --only hours --json /tmp/evals.json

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

from app.config import get_settings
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
from trip_assistant.context.snapshot import build_snapshot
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


async def run_case(case: Case, llm: LLMClient) -> CaseResult:
    snapshot = build_snapshot(fx.trip_with_hotel() if case.hotel else fx.trip(), fx.days(), fx.latest())
    shared = [SHARED_FILES[key] for key in case.files]
    files = [shared_file(a, snapshot.trip.start_date, snapshot.trip.end_date) for a in shared]

    async def load_attachment(attachment_id: str) -> Optional[Attachment]:
        return next((a for a in shared if a.id == attachment_id), None)

    ctx = ToolContext(trip_id=snapshot.trip_id, trip=snapshot.trip, user_id="eval", snapshot=snapshot,
                      today=fx.MONDAY, preloaded_places=fx.recommendations(), search_places=fx.search_places, find_stop=fx.find_stop,
                      load_place=fx.load_place, shared_files={f.id: f for f in files},
                      load_attachment=load_attachment)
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
    if args.json:
        args.json.write_text(json.dumps({"summary": report, "results": [asdict(r) for r in results]}, indent=2))
    return 0 if float(str(report["pass_rate"])) >= args.min_pass and not report["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
