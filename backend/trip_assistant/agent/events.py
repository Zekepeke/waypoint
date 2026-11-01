"""What the messages route streams to the browser, as Server-Sent Events.

  tool_start  {callId, name, label}   a lookup started ("Checking day 2")
  tool_end    {callId, name, ok}
  delta       {text}                  the next piece of the answer
  reset       {}                      drop the text streamed so far: the answer is being written again
  change_set  {change}                a change the answer proposed, for the traveler to apply or discard (just before done)
  done        {message, usage}        the saved answer; message.content is final (the UI replaces the streamed text)
  error       {code, message, retryable}

A turn ends with exactly one done or error.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar, Union


def encode_sse(event: str, data: Mapping[str, object]) -> bytes:
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n".encode()


@dataclass(frozen=True)
class ToolStarted:
    event: ClassVar[str] = "tool_start"
    call_id: str
    name: str
    label: str

    def data(self) -> dict[str, object]:
        return {"callId": self.call_id, "name": self.name, "label": self.label}


@dataclass(frozen=True)
class ToolFinished:
    event: ClassVar[str] = "tool_end"
    call_id: str
    name: str
    ok: bool

    def data(self) -> dict[str, object]:
        return {"callId": self.call_id, "name": self.name, "ok": self.ok}


@dataclass(frozen=True)
class AnswerDelta:
    event: ClassVar[str] = "delta"
    text: str

    def data(self) -> dict[str, object]:
        return {"text": self.text}


@dataclass(frozen=True)
class AnswerReset:
    event: ClassVar[str] = "reset"

    def data(self) -> dict[str, object]:
        return {}


# Error codes the browser can switch on.
ASSISTANT_BUSY = "ASSISTANT_BUSY"
ASSISTANT_UNAVAILABLE = "ASSISTANT_UNAVAILABLE"
ASSISTANT_ERROR = "ASSISTANT_ERROR"


@dataclass(frozen=True)
class TurnFailed:
    event: ClassVar[str] = "error"
    code: str
    message: str
    retryable: bool = True

    def data(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


StreamEvent = Union[ToolStarted, ToolFinished, AnswerDelta, AnswerReset, TurnFailed]


def encode_event(event: StreamEvent) -> bytes:
    return encode_sse(event.event, event.data())
