import { ApiError, apiRequest, apiUrl, authHeaders, errorFromResponse } from "@/lib/api";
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

export type AssistantMessage = {
  id: string;
  seq: number;
  role: "user" | "assistant";
  /** May contain place links: [[place:PLACE_ID|Name]] (see splitPlaceLinks). */
  content: string;
  createdAt: string;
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
