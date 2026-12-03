import {
  ApiError,
  apiRequest,
  apiUrl,
  authHeaders,
  errorFromResponse,
  type PlanDayReason,
  type PlanSuggestion,
} from "@/lib/api";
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
  /** Where it came from: "pinned", "user" (the traveler's own) or the planner's (Story 12: kept ones are marked). */
  source?: string | null;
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

/** What a proposed change runs into (Story 10), with the exact reason and the figures behind it. */
export type AssistantConflict = {
  kind: "closed" | "overlap" | "travel" | "far" | "rain" | "budget" | "must_visit" | string;
  message: string;
  day?: number | null;
  detail?: Record<string, number | string>;
};

/** A version of a conflicted change without its conflicts (Story 10), offered on the same card with its own Apply. */
export type AssistantAlternative = {
  id: string;
  /** How it differs from the change as asked ("Louvre Museum at 11:50 on day 3 instead, when it's open"). */
  label: string;
  status: AssistantChangeStatus;
  preview: { days: AssistantDayDiff[]; fields: AssistantFieldDiff[] };
  appliedAt?: string | null;
  undoneAt?: string | null;
};

/** An event a proposal pins (Story 12). `sample`: from the development fixture, not a real listing. */
export type AssistantEventLine = { title: string; start: string; end: string; venue: string; sample: boolean };

/** One change in a proposal (Story 12): a day planned again with its settings and the planner's reasons, an event
 * pinned, or another edit or setting in words. */
export type AssistantProposalLine = {
  kind: "replan" | "event" | "edit" | "settings";
  text: string;
  onDate?: string | null;
  dayNumber?: number | null;
  pace?: string | null;
  indoorOnly?: boolean;
  reasons?: PlanDayReason[];
  event?: AssistantEventLine | null;
};

/** A change the assistant proposed (Story 9): nothing about the trip changes until the traveler applies it. */
export type AssistantChangeSet = {
  id: string;
  status: AssistantChangeStatus;
  /** The change log, one line per change. */
  summary: string[];
  /** What the change runs into (a place closed then, a tight connection); it's proposed anyway, since they asked. */
  warnings?: string[];
  /** The warnings with their kind and figures. */
  conflicts?: AssistantConflict[];
  /** Versions without the conflicts. Applying any option discards the others. */
  alternatives?: AssistantAlternative[];
  preview: { days: AssistantDayDiff[]; fields: AssistantFieldDiff[] };
  /** Applying it plans the itinerary again from new trip settings (dates, budget, pace, styles, must-visits, stops). */
  replans?: boolean;
  /** Story 12: one line per change (empty on older proposals: the summary is shown). */
  lines?: AssistantProposalLine[];
  /** Story 12: what the proposal check left out, and why. */
  leftOut?: string[];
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
  /** Files shared with a question. */
  attachments?: AssistantSharedFile[];
};

export type AssistantFileKind = "image" | "pdf" | "calendar";

/** A file shared with a question, as its chip. */
export type AssistantSharedFile = { id: string; filename: string; kind: AssistantFileKind };

/** Something in a shared file that could go on the itinerary: a booking, a ticket, an event. */
export type AssistantFileItem = {
  kind: string;
  title: string;
  date?: string | null;
  start?: string | null;
  end?: string | null;
  place?: string | null;
};

/** A file once the backend has read it (POST .../assistant/attachments). */
export type AssistantAttachment = AssistantSharedFile & {
  size: number;
  items: AssistantFileItem[];
  pages?: number | null;
  /** Why less could be read than expected ("The PDF has no text to read"). */
  note?: string | null;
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
// Applying a settings change writes it and plans the trip again, searching any new stop or destination: that can take
// a minute or two, far past an ordinary request's limit (an itinerary edit answers in a second).
const APPLY_TIMEOUT_MS = 150_000;

export function applyAssistantChange(tripId: string, changeId: string): Promise<AssistantChangeSet> {
  return apiRequest(changeUrl(tripId, changeId, "apply"), { method: "POST", timeoutMs: APPLY_TIMEOUT_MS });
}

/** What a decision leaves the change (or alternative) it was made on. */
export const DECIDED_STATUS = { apply: "applied", discard: "discarded", undo: "undone" } as const;

/** Where change `changeId` (a card's change, or one of its alternatives) stands in a conversation as stored: the card's
 * change (with its alternatives) and that option's own status; null if no card in it has that id. Used to find out
 * whether a decision whose request was cut off reached the server anyway. */
export function changeStanding(
  messages: AssistantMessage[],
  changeId: string,
): { card: AssistantChangeSet; status: AssistantChangeStatus } | null {
  for (const message of messages) {
    const card = message.change;
    if (!card) continue;
    if (card.id === changeId) return { card, status: card.status };
    const alternative = card.alternatives?.find((a) => a.id === changeId);
    if (alternative) return { card, status: alternative.status };
  }
  return null;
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

/** An alternative on a change's card as a change of its own, for previewing it on the trip page or showing what
 * applying it moved. */
export function alternativeAsChange(change: AssistantChangeSet, alternative: AssistantAlternative): AssistantChangeSet {
  return {
    ...change,
    id: alternative.id,
    status: alternative.status,
    summary: [alternative.label],
    warnings: [],
    conflicts: [],
    alternatives: [],
    preview: alternative.preview,
    replans: false,
    appliedAt: alternative.appliedAt,
    undoneAt: alternative.undoneAt,
  };
}

/** The option on a change's card that's applied, or was and was undone: the change itself or one of its
 * alternatives (as a change). Null while nothing on the card has been applied. */
export function decidedOption(change: AssistantChangeSet): AssistantChangeSet | null {
  if (change.status === "applied" || change.status === "undone") return change;
  const alternative = change.alternatives?.find((a) => a.status === "applied" || a.status === "undone");
  return alternative ? alternativeAsChange(change, alternative) : null;
}

// ---- shared files (Story 10) ----

export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILES_PER_MESSAGE = 3;
/** What the file picker offers; the backend decides a file's real type from its content. */
export const ACCEPTED_FILES = ".pdf,.ics,.png,.jpg,.jpeg,.webp,application/pdf,text/calendar,image/png,image/jpeg,image/webp";

const FILE_TYPES: Record<AssistantFileKind, { extensions: string[]; types: string[] }> = {
  image: { extensions: ["png", "jpg", "jpeg", "webp"], types: ["image/png", "image/jpeg", "image/webp"] },
  pdf: { extensions: ["pdf"], types: ["application/pdf"] },
  calendar: { extensions: ["ics"], types: ["text/calendar"] },
};

/** The kind a file looks like from its name and type, for its chip before it's read; null when it can't be shared. */
export function fileKind(file: { name: string; type: string }): AssistantFileKind | null {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  const kinds = Object.keys(FILE_TYPES) as AssistantFileKind[];
  return kinds.find((kind) => FILE_TYPES[kind].types.includes(file.type) || FILE_TYPES[kind].extensions.includes(extension)) ?? null;
}

/** Why a file can't be shared, checked before uploading so the traveler hears at once; null when it can be. The
 * backend checks again from the file's content. */
export function fileProblem(file: { name: string; type: string; size: number }): string | null {
  if (fileKind(file) === null) return "Only images (PNG, JPEG or WebP), PDFs and .ics calendar files can be shared.";
  if (file.size > MAX_FILE_BYTES) return "That file is over 10 MB. Share a smaller one.";
  return null;
}

/** Share a file with the trip's assistant: the backend reads it now and keeps what it found, and the id goes with
 * the next question. `onProgress` gets the share of the file sent (0-1). Rejects with an ApiError for a file of the
 * wrong type (415), over 10 MB (413) or that can't be read (422). XMLHttpRequest, because fetch reports no upload
 * progress. */
export async function uploadAttachment(
  tripId: string,
  file: File,
  onProgress?: (sent: number) => void,
  signal?: AbortSignal,
): Promise<AssistantAttachment> {
  const headers = await authHeaders();
  const form = new FormData();
  form.append("file", file, file.name);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl(`/trips/${encodeURIComponent(tripId)}/assistant/attachments`));
    Object.entries(headers).forEach(([name, value]) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.(event.loaded / event.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as AssistantAttachment);
        } catch {
          reject(new ApiError(500, "UNREADABLE_FILE", "The file couldn't be read."));
        }
        return;
      }
      void errorFromResponse(new Response(xhr.responseText, { status: xhr.status })).then(reject);
    };
    xhr.onerror = () => reject(new ApiError(0, "NETWORK_ERROR", "The file couldn't be sent. Check your connection and try again."));
    xhr.onabort = () => reject(new ApiError(0, "ABORTED", "Upload cancelled."));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(form);
  });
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

/** Ask a question (with the files shared for it, by id); the answer arrives through `handlers`, ending with exactly
 * one onDone or onError. Throws an
 * ApiError when the request is refused before streaming starts (sign-in, access, validation, rate limit). */
export async function streamAssistantMessage(
  tripId: string,
  conversationId: string,
  content: string,
  handlers: AssistantStreamHandlers,
  signal?: AbortSignal,
  attachmentIds: string[] = [],
): Promise<void> {
  const res = await fetch(apiUrl(`${base(tripId)}/${encodeURIComponent(conversationId)}/messages`), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...(await authHeaders()) },
    body: JSON.stringify({ content, clientNow: localNowIso(), ...(attachmentIds.length ? { attachmentIds } : {}) }),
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
