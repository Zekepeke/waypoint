"""One conversation turn: ask the model, run the tools it asks for, feed their results back, stream the answer.

The model gets MAX_TOOL_ROUNDS rounds of lookups; tool calls within a round run in parallel. If it asks for more,
each extra call is answered with "limit reached, answer now" instead of being run, and one more call is made.
tool_choice stays "auto" on every call: changing it between calls invalidates the provider's prompt cache. Nothing
is saved here: the turn's messages come back in TurnCompleted for the caller to store, so a failed turn leaves no
trace and the traveler can simply retry.
"""

from __future__ import annotations

import asyncio
import json
import re
import logging
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Optional, Union

from trip_assistant.agent.events import (
    AnswerReset,
    ASSISTANT_BUSY,
    ASSISTANT_ERROR,
    ASSISTANT_UNAVAILABLE,
    AnswerDelta,
    StreamEvent,
    ToolFinished,
    ToolStarted,
    TurnFailed,
)
from trip_assistant.changes.validate import CHECK_LABEL, CHECK_TOOL, LeftOut, ProposalCheck
from trip_assistant.agent.links import clean_links, ids_in_tool_result, link_names, merge_names, names_in_tool_result
from trip_assistant.conversations.models import MessageUsage, NewMessage, SharedFile, StoredToolCall
from trip_assistant.llm.client import LLMClient
from trip_assistant.llm.types import (
    ChatMessage,
    Completed,
    LLMBusy,
    LLMToolCallRejected,
    LLMUnavailable,
    TextDelta,
    ToolCall,
    ToolCallsReady,
    Usage,
)
from trip_assistant.llm.usage import log_turn
from trip_assistant.tools.registry import ToolContext, ToolRegistry, ToolResult, encode_result

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 3
# A turn that can propose an edit gets one more round: an edit tool may send its draft back to be revised.
MAX_EDIT_TOOL_ROUNDS = 5  # Story 12: a multi-step message (find events, replan, pin) needs a round more
ANSWER_MAX_TOKENS = 400
# Past this, no new model call starts; each call is also bounded by the client's own timeout. Groq sometimes takes
# 12-13 s to start answering (seen in evals, 2026-10-26), so a lookup turn needs room for one slow call.
TURN_DEADLINE_S = 25.0
# A turn that can propose an edit usually takes one or two more calls (find a replacement, propose, maybe revise).
EDIT_TURN_DEADLINE_S = 40.0
LOOKUP_LIMIT_REACHED = {"error": "Lookup limit reached for this question. Answer now from what you already have."}

# An answer that says it drafted a change, or offers to, when no edit tool ran this turn: the traveler would get no
# card to approve (seen 2026-10-30: "Here's the draft change: ..." after "yes, draft it"). The model is asked once to
# propose it for real. Only in turns that offer edit tools, and not after an edit tool ran (it may be explaining why
# a proposal failed).
# Also the wording the edit tools ask for ("I'd swap X for Y") and claims of a change made ("I've added X"), seen
# with no edit tool run in evals (2026-11-02).
_CLAIMS_CHANGE = re.compile(
    r"\b(draft(ed|ing)?|propos(ed|al|ing)|tap apply|ready to apply|to apply (it|this|the change)|"
    r"apply (it|this|the change) (when|once|if)|"
    r"I(['’]d| would|['’]ll| will) (swap|move|replace|add|drop|remove|shift|push|put|lighten|trim)|"
    r"I(['’]ve| have) (added|removed|swapped|moved|replaced|dropped|changed|shifted|put|made))\b", re.IGNORECASE)
NO_PROPOSAL_MADE = (
    "You described or offered a change to the trip, but no edit tool ran, so the traveler has nothing to approve. "
    "If they want something changed, propose it now with the right edit tool (if you listed options, the best one; "
    "name the others as alternatives) and then answer. If they didn't ask for a change, answer again without "
    "offering one.")
# The model sometimes ends a turn with no text after its lookups (seen in edit evals, 2026-10-30); asked once more,
# it answers from the results it already has.
# The provider's words when the model calls a tool on a call that offered none (Story 12).
_CALLED_A_TOOL = re.compile(r"tool choice is none|called a tool", re.IGNORECASE)
NO_ANSWER_GIVEN = "Answer the traveler now, in plain words, from what the tools returned."


def _problems(content: str) -> list[str]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return []
    problems = payload.get("problems") if isinstance(payload, dict) and payload.get("ok") is False else None
    return [str(p) for p in problems] if isinstance(problems, list) else []


def _fallback_answer(ctx: ToolContext, edit_problems: Sequence[str]) -> Optional[str]:
    """When the model gives no answer after its tools ran, the answer the tools' own results support: the change it
    drafted, or why the edit it tried can't be made. None when they don't settle it (the turn then fails)."""
    draft = ctx.change_draft
    if not draft.is_empty:
        heads_up = " Heads up: " + " ".join(draft.warnings) if draft.warnings else ""
        return ("I've drafted this change: " + "; ".join(draft.summary)
                + "." + heads_up + " Nothing changes until you tap Apply.")
    if edit_problems:
        return "I couldn't make that change: " + for_traveler(edit_problems[0])
    return None


# Words of a problem's sentences meant for the model (which tool to call next, with what), not for the traveler.
_TOOL_TALK = re.compile(r"search_places|get_suggestions|places_near|propose_\w+|relax_day|read_shared_file|place_id|"
                        r"new_place|\bop (book|add|remove|replace|move|retime)\b|call again|Tell the traveler",
                        re.IGNORECASE)


def for_traveler(problem: str) -> str:
    """A tool's problem without the sentences that tell the model what to do next ("Search for it with
    search_places, then..."): what the traveler sees when the model gave no answer of its own (seen 2026-11-04)."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z'\"(\[])", problem.strip())
    kept = [s for s in sentences if not _TOOL_TALK.search(s)]
    return " ".join(kept or sentences[:1])


@dataclass
class TurnResult:
    messages: list[NewMessage]  # the question, any tool calls and results, then the answer (in that order)
    answer: str
    model: str
    rounds: int
    usage: Usage = field(default_factory=Usage)
    first_token_ms: Optional[int] = None
    total_ms: int = 0


@dataclass(frozen=True)
class TurnCompleted:
    result: TurnResult


AgentEvent = Union[StreamEvent, TurnCompleted]


def _stored_calls(calls: Sequence[ToolCall]) -> list[StoredToolCall]:
    return [StoredToolCall(id=call.id, name=call.name, arguments=call.arguments) for call in calls]


def _busy_message(error: LLMBusy) -> str:
    if error.retry_after_s:
        return f"The assistant is busy right now. Try again in about {int(error.retry_after_s + 0.999)} seconds."
    return "The assistant is busy right now. Try again in a minute."


async def run_turn(
    *,
    llm: LLMClient,
    registry: ToolRegistry,
    ctx: ToolContext,
    prompt: Sequence[ChatMessage],
    question: str,
    conversation_id: str,
    local_time: Optional[str] = None,
    files: Sequence[SharedFile] = (),
    known_place_ids: Optional[set[str]] = None,
    known_place_names: Optional[Mapping[str, str]] = None,
    deadline_s: float = TURN_DEADLINE_S,
    max_tool_rounds: int = MAX_TOOL_ROUNDS,
    hidden_tools: frozenset[str] = frozenset(),
    proposal_check: Optional[ProposalCheck] = None,
) -> AsyncIterator[AgentEvent]:
    """`prompt` already ends with the question (see prompts.builder); `question` is the text to save for it, and
    `files` the files shared with it.
    `known_place_ids` are the ids a place link may use besides those this turn's tools return (the itinerary's,
    and links in the replayed history); others are reduced to plain names in the saved answer."""
    known = set(known_place_ids or ())
    # Places the answer may mention by name and get linked (the itinerary's, and this turn's tool results).
    names: dict[str, Optional[str]] = {}
    merge_names(names, known_place_names or {})
    started = time.monotonic()
    usage = Usage()
    model = ""
    rounds = 0
    first_token_ms: Optional[int] = None
    tools_used: list[str] = []

    def finish(result_outcome: str) -> None:
        log_turn(
            trip_id=ctx.trip_id,
            conversation_id=conversation_id,
            model=model or "-",
            rounds=rounds,
            usage=usage,
            first_token_ms=first_token_ms,
            total_ms=int((time.monotonic() - started) * 1000),
            outcome=result_outcome,
            tools=tuple(tools_used),
        )

    messages = list(prompt)
    saved: list[NewMessage] = [NewMessage(role="user", content=question, local_time=local_time,
                                          attachments=list(files))]
    # Tools this turn can't use (read_shared_file without a shared file) aren't offered: every one is sent with
    # every call.
    tools = [spec for spec in registry.specs() if spec.name not in hidden_tools]
    answer_parts: list[str] = []
    rejected_calls = 0
    write_tools = {spec.name for spec in tools} - registry.read_only_names()
    asked_to_propose = False
    asked_to_answer = False
    edit_problems: list[str] = []  # what the last refused edit tool call said, for the fallback answer
    # Story 12: the proposal check (changes/validate.py). Its first findings are taken out and sent back once for the
    # model to fix; the proposal is checked again before the turn ends, and what's still wrong is left out.
    checks = 0
    checked: Optional[tuple[object, int]] = None  # (the draft, its steps) when last found clean or cleaned
    left_out: list[LeftOut] = []
    repaired = False  # the model was sent the first check's findings

    async def check_proposal() -> AsyncIterator[Union[StreamEvent, list[LeftOut]]]:
        nonlocal checks, checked
        checks += 1
        call_id = f"{CHECK_TOOL}-{checks}"
        yield ToolStarted(call_id, CHECK_TOOL, CHECK_LABEL)
        assert proposal_check is not None
        issues = await proposal_check.issues(ctx)
        dropped = await proposal_check.drop(ctx, issues) if issues else []
        checked = (ctx.change_draft, len(ctx.change_draft.steps))
        yield ToolFinished(call_id, CHECK_TOOL, not issues)
        yield dropped
    try:
        while True:
            if time.monotonic() - started > deadline_s:
                raise LLMUnavailable("turn deadline passed")
            answer_parts = []
            calls: tuple[ToolCall, ...] = ()
            try:
                # Out of tool rounds: the last call is sent without tools, so it can only answer (a model still
                # exploring otherwise ends the turn with no text, seen in edit evals 2026-10-30; tool_choice "none"
                # isn't enough: Groq fails the request when gpt-oss calls a tool anyway). Only that call differs
                # from the cacheable prefix.
                offered = tools if rounds < max_tool_rounds else []
                async for event in llm.stream_chat(messages, offered, max_tokens=ANSWER_MAX_TOKENS, tool_choice="auto"):
                    if isinstance(event, TextDelta):
                        if first_token_ms is None:
                            first_token_ms = int((time.monotonic() - started) * 1000)
                        answer_parts.append(event.text)
                        yield AnswerDelta(event.text)
                    elif isinstance(event, ToolCallsReady):
                        calls = event.calls
                    elif isinstance(event, Completed):
                        usage.add(event.usage)
                        model = event.model
            except (LLMToolCallRejected, LLMUnavailable) as exc:
                # Story 12: on the last call, sent without tools, the model sometimes calls one anyway and the
                # provider refuses the request ("Tool choice is none, but model called a tool", seen in evals
                # 2026-12-03). The turn ends with what its tools already drafted, answered in code.
                if not offered and (isinstance(exc, LLMToolCallRejected) or _CALLED_A_TOOL.search(str(exc))):
                    fallback = _fallback_answer(ctx, edit_problems) if rounds else None
                    if fallback is None:
                        raise
                    logger.info("Model called a tool on the last, tool-less call (trip %s); answering from the "
                                "draft", ctx.trip_id)
                    if answer_parts:
                        yield AnswerReset()
                    answer_parts = [fallback]
                    yield AnswerDelta(fallback)
                    break
                if not isinstance(exc, LLMToolCallRejected):  # (a subclass of LLMUnavailable)
                    raise
                # The provider refused a malformed tool call before we saw it; the model usually writes a valid
                # one when asked again (sampling isn't deterministic). Twice in a turn, or after text has already
                # streamed, is a real failure.
                rejected_calls += 1
                if rejected_calls > 1 or answer_parts:
                    raise
                logger.info("Provider rejected a tool call (trip %s); asking again", ctx.trip_id)
                continue
            text = "".join(answer_parts)
            if (not calls and write_tools and not asked_to_propose and ctx.change_draft.is_empty
                    and rounds < max_tool_rounds and not write_tools & set(tools_used)
                    and _CLAIMS_CHANGE.search(text)):
                asked_to_propose = True
                logger.info("Answer offered a change without proposing it (trip %s); asking for the proposal",
                            ctx.trip_id)
                messages.append(ChatMessage(role="assistant", content=text))
                messages.append(ChatMessage(role="user", content=NO_PROPOSAL_MADE))
                yield AnswerReset()
                continue
            if not calls and not text.strip() and rounds and not asked_to_answer:
                asked_to_answer = True
                logger.info("Turn ended without an answer (trip %s); asking for one", ctx.trip_id)
                messages.append(ChatMessage(role="user", content=NO_ANSWER_GIVEN))
                continue
            if (not calls and proposal_check is not None and checks == 0 and not ctx.change_draft.is_empty
                    and time.monotonic() - started < deadline_s):
                dropped: list[LeftOut] = []
                async for item in check_proposal():
                    if isinstance(item, list):
                        dropped = item
                    else:
                        yield item
                if dropped:  # one repair: the model gets the findings and one more round to propose a fix
                    left_out = dropped
                    repaired = True
                    messages.append(ChatMessage(role="assistant", content=text or None))
                    messages.append(ChatMessage(role="user", content=proposal_check.repair_prompt(dropped)))
                    max_tool_rounds = max(max_tool_rounds, rounds + 1)
                    yield AnswerReset()
                    continue
            if not calls or rounds > max_tool_rounds:  # an answer, or still asking after being told to stop
                break

            rounds += 1
            preamble = "".join(answer_parts) or None
            messages.append(ChatMessage(role="assistant", content=preamble, tool_calls=calls))
            saved.append(NewMessage(role="assistant", content=preamble, tool_calls=_stored_calls(calls)))
            if rounds > max_tool_rounds:
                results = [ToolResult(c.id, c.name, encode_result(LOOKUP_LIMIT_REACHED), ok=False) for c in calls]
            else:
                for call in calls:
                    tools_used.append(call.name)
                    yield ToolStarted(call.id, call.name, registry.label(call, ctx))
                results = list(await asyncio.gather(*(registry.dispatch(call, ctx) for call in calls)))
            for result in results:
                if result.name in write_tools:
                    edit_problems = _problems(result.content)
                known |= ids_in_tool_result(result.content)
                merge_names(names, names_in_tool_result(result.content))
                if rounds <= max_tool_rounds:
                    yield ToolFinished(result.call_id, result.name, result.ok)
                messages.append(
                    ChatMessage(role="tool", content=result.content, tool_call_id=result.call_id, name=result.name)
                )
                saved.append(
                    NewMessage(role="tool", content=result.content, tool_call_id=result.call_id, name=result.name)
                )
    except LLMBusy as exc:
        finish("busy")
        yield TurnFailed(ASSISTANT_BUSY, _busy_message(exc))
        return
    except (LLMUnavailable, LLMToolCallRejected) as exc:
        logger.warning("Assistant model unavailable (trip %s): %s", ctx.trip_id, exc)
        fallback = _fallback_answer(ctx, edit_problems) if rounds else None
        if fallback is None:
            finish("unavailable")
            yield TurnFailed(ASSISTANT_UNAVAILABLE, "The assistant isn't available right now. Please try again.")
            return
        answer_parts = [fallback]
    except Exception:
        logger.exception("Assistant turn failed (trip %s)", ctx.trip_id)
        finish("error")
        yield TurnFailed(ASSISTANT_ERROR, "Something went wrong while answering. Please try again.")
        return

    if proposal_check is not None and not ctx.change_draft.is_empty and (
            checked is None or checked[0] is not ctx.change_draft or checked[1] != len(ctx.change_draft.steps)):
        # Never saved or shown unchecked: whatever the turn added since the last check (the repair) is checked too.
        # After a repair the model proposed again, so what the first check took out was its to fix or let go: only
        # what this check takes out is reported. With no repair, both are.
        try:
            async for item in check_proposal():
                if isinstance(item, list):
                    left_out = list(item) if repaired else [*left_out, *item]
                else:
                    yield item
        except Exception:
            logger.exception("Checking the proposal failed (trip %s)", ctx.trip_id)
            finish("error")
            yield TurnFailed(ASSISTANT_ERROR, "Something went wrong while checking the proposed change. Please try "
                                              "again.")
            return
    if left_out and proposal_check is not None:
        ctx.change_draft.left_out = [f"{item.change} ({item.reason})" for item in left_out]  # the card shows them too
        note = " " + proposal_check.left_out_sentence(left_out)
        answer_parts.append(note)
        yield AnswerDelta(note)
    answer = link_names(clean_links("".join(answer_parts).strip(), known), names)
    if not answer and rounds:
        answer = link_names(_fallback_answer(ctx, edit_problems) or "", names)
    if not answer:
        finish("empty")
        yield TurnFailed(ASSISTANT_ERROR, "The assistant didn't come up with an answer. Please try again.")
        return

    total_ms = int((time.monotonic() - started) * 1000)
    saved.append(
        NewMessage(
            role="assistant",
            content=answer,
            usage=MessageUsage(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                cached_tokens=usage.cached_tokens,
                model=model,
                latency_ms=total_ms,
            ),
        )
    )
    finish("ok")
    yield TurnCompleted(
        TurnResult(
            messages=saved,
            answer=answer,
            model=model,
            rounds=rounds,
            usage=usage,
            first_token_ms=first_token_ms,
            total_ms=total_ms,
        )
    )
