import { ApiError, apiRequest, apiUrl, authHeaders, errorFromResponse, type PlanSuggestion } from "@/lib/api";
import { localNowIso, parseFrames, type Frame } from "@/lib/assistantFormat";

export { splitPlaceLinks, type AnswerPart } from "@/lib/assistantFormat";

/** The trip assistant (backend/trip_assistant): conversations saved per trip, private to the member who started
 * them, and answers streamed as Server-Sent Events. EventSource can't send the Bearer token, so the stream is read
 * with fetch. */

export type AssistantConversation = {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  /** Every stored message, tool calls and results included. */
  messageCount: number;
  /** The traveler's questions. */
  questionCount: number;
};

export type AssistantVisitChange = "added" | "removed" | "moved" | "retimed";

/** One visit in a proposed change's before/after view. */
export type AssistantVisit = {
  placeId?: string | null;
  name: string;
  category: string;
  start: string;
  end: string;
  isMeal: boolean;
  mustVisit: boolean;
  imageUrl?: string | null;
  location?: { lat: number; lng: number } | null;
  /** How it differs from the plan as it is (none: unchanged). */
  change?: AssistantVisitChange | null;
};

export type AssistantDayDiff = {
  date: string;
  dayNumber: number;
  stopName: string;
  before: AssistantVisit[];
  after: AssistantVisit[];
};

export type AssistantFieldDiff = { field: string; label: string; before: string; after: string };

/** "applying": a settings change is being written and the itinerary planned again. */
export type AssistantChangeStatus = "pending" | "applying" | "applied" | "discarded" | "undone";

/** A change the assistant proposed (Story 9): nothing about the trip changes until the traveler applies it. */
export type AssistantChangeSet = {
  id: string;
  status: AssistantChangeStatus;
  /** The change log, one line per change. */
  summary: string[];
  /** What the change runs into (a place closed then, a tight connection); it's proposed anyway, since they asked. */
  warnings?: string[];
  preview: { days: AssistantDayDiff[]; fields: AssistantFieldDiff[] };
  /** Applying it plans the itinerary again from new trip settings (dates, budget, pace, styles, must-visits, stops). */
  replans?: boolean;
  createdAt: string;
  appliedAt?: string | null;
  discardedAt?: string | null;
  undoneAt?: string | null;
};

export type AssistantMessage = {
  id: string;
  seq: number;
  role: "user" | "assistant";
  /** May contain place links: [[place:PLACE_ID|Name]] (see splitPlaceLinks). */
  content: string;
  createdAt: string;
  /** The change this answer proposed, if it proposed one. */
  change?: AssistantChangeSet | null;
};

export type AssistantUsage = {
  promptTokens: number;
  cachedTokens: number;
  completionTokens: number;
  model: string;
  latencyMs: number;
};

export type AssistantToolEvent = { callId: string; name: string; label?: string; ok?: boolean };

export type AssistantStreamError = {
  /** ASSISTANT_BUSY (rate limited), ASSISTANT_UNAVAILABLE (provider down) or ASSISTANT_ERROR. */
  code: string;
  message: string;
  retryable: boolean;
};

export type AssistantStreamHandlers = {
  onDelta: (text: string) => void;
  onToolStart: (tool: AssistantToolEvent) => void;
  onToolEnd: (tool: AssistantToolEvent) => void;
  onDone: (message: AssistantMessage, usage: AssistantUsage) => void;
  onError: (error: AssistantStreamError) => void;
  /** A change the answer proposed, just before onDone (which carries it too, on the message). */
  onChangeSet?: (change: AssistantChangeSet) => void;
  /** Drop the answer streamed so far: it's being written again. */
  onReset?: () => void;
};

const base = (tripId: string) => `/trips/${encodeURIComponent(tripId)}/assistant/conversations`;

export function listConversations(tripId: string): Promise<AssistantConversation[]> {
  return apiRequest(base(tripId));
}

export function createConversation(tripId: string, title = ""): Promise<AssistantConversation> {
  return apiRequest(base(tripId), { method: "POST", body: JSON.stringify({ title }) });
}

export function getConversation(
  tripId: string,
  conversationId: string,
): Promise<{ conversation: AssistantConversation; messages: AssistantMessage[] }> {
  return apiRequest(`${base(tripId)}/${encodeURIComponent(conversationId)}`);
}

export function renameConversation(tripId: string, conversationId: string, title: string): Promise<AssistantConversation> {
  return apiRequest(`${base(tripId)}/${encodeURIComponent(conversationId)}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

const changeUrl = (tripId: string, changeId: string, action: string) =>
  `/trips/${encodeURIComponent(tripId)}/assistant/changes/${encodeURIComponent(changeId)}/${action}`;

/** Apply a proposed change to the trip. Refused with 409 when the trip changed since it was proposed
 * (CHANGE_STALE) or it was already decided (CHANGE_ALREADY_DECIDED). */
export function applyAssistantChange(tripId: string, changeId: string): Promise<AssistantChangeSet> {
  return apiRequest(changeUrl(tripId, changeId, "apply"), { method: "POST" });
}

/** Drop a proposed change; the trip is untouched. */
export function discardAssistantChange(tripId: string, changeId: string): Promise<AssistantChangeSet> {
  return apiRequest(changeUrl(tripId, changeId, "discard"), { method: "POST" });
}

/** Put back what applying a change replaced. Refused with 409 when the trip changed since it was applied
 * (CHANGE_STALE: a newer edit would be thrown away) or it isn't applied (CHANGE_ALREADY_DECIDED). */
export function undoAssistantChange(tripId: string, changeId: string): Promise<AssistantChangeSet> {
  return apiRequest(changeUrl(tripId, changeId, "undo"), { method: "POST" });
}

/** One of the trip's places, for the card a place link opens when the trip page doesn't show that place. */
export function getAssistantPlace(tripId: string, placeId: string): Promise<PlanSuggestion> {
  return apiRequest(`/trips/${encodeURIComponent(tripId)}/assistant/places/${encodeURIComponent(placeId)}`);
}

/** The stops a change moved on the itinerary, for the trip page to highlight: the ones it added, moved or retimed
 * once applied, or the ones it had removed or moved once undone. */
export function changedPlaceIds(change: AssistantChangeSet): string[] {
  const side = change.status === "undone" ? "before" : "after";
  const ids = change.preview.days.flatMap((day) =>
    day[side].filter((visit) => visit.change && visit.placeId).map((visit) => visit.placeId as string),
  );
  return [...new Set(ids)];
}

export function deleteConversation(tripId: string, conversationId: string): Promise<void> {
  return apiRequest(`${base(tripId)}/${encodeURIComponent(conversationId)}`, { method: "DELETE" });
}

/** Ask a question; the answer arrives through `handlers`, ending with exactly one onDone or onError. Throws an
 * ApiError when the request is refused before streaming starts (sign-in, access, validation, rate limit). */
export async function streamAssistantMessage(
  tripId: string,
  conversationId: string,
  content: string,
  handlers: AssistantStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(apiUrl(`${base(tripId)}/${encodeURIComponent(conversationId)}/messages`), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...(await authHeaders()) },
    body: JSON.stringify({ content, clientNow: localNowIso() }),
    signal,
  });
  if (!res.ok) throw await errorFromResponse(res);
  if (!res.body) throw new ApiError(500, "ASSISTANT_ERROR", "The answer couldn't be read.");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  const dispatch = (frame: Frame) => {
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(frame.data) as Record<string, unknown>;
    } catch {
      return;
    }
    switch (frame.event) {
      case "delta":
        handlers.onDelta(String(data.text ?? ""));
        break;
      case "tool_start":
        handlers.onToolStart(data as AssistantToolEvent);
        break;
      case "tool_end":
        handlers.onToolEnd(data as AssistantToolEvent);
        break;
      case "reset":
        handlers.onReset?.();
        break;
      case "change_set":
        handlers.onChangeSet?.(data.change as AssistantChangeSet);
        break;
      case "done":
        finished = true;
        handlers.onDone(data.message as AssistantMessage, data.usage as AssistantUsage);
        break;
      case "error":
        finished = true;
        handlers.onError(data as unknown as AssistantStreamError);
        break;
    }
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { frames, rest } = parseFrames(buffer);
    buffer = rest;
    frames.forEach(dispatch);
  }
  buffer += decoder.decode();
  parseFrames(`${buffer}\n\n`).frames.forEach(dispatch);
  if (!finished) {
    handlers.onError({
      code: "ASSISTANT_UNAVAILABLE",
      message: "The connection closed before the answer finished. Please try again.",
      retryable: true,
    });
  }
}
