"use client";

import React, { useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { Button } from "@/components/ui";
import { API_CONNECTION_CODE, ApiError } from "@/lib/api";
import {
  DECIDED_STATUS,
  MAX_FILES_PER_MESSAGE,
  applyAssistantChange,
  changeStanding,
  createConversation,
  decidedOption,
  deleteConversation,
  discardAssistantChange,
  fileKind,
  fileProblem,
  renameConversation,
  undoAssistantChange,
  streamAssistantMessage,
  uploadAttachment,
  type AssistantChangeSet,
  type AssistantConversation,
  type AssistantMessage,
  type AssistantSharedFile,
} from "@/lib/assistant";
import {
  cachedConversation,
  cachedConversations,
  forgetConversation,
  loadConversation,
  loadConversations,
  prefetchConversation,
  storeConversations,
} from "@/lib/assistantCache";
import { stepFinished, stepStarted, type AssistantStep } from "./AssistantSteps";
import Composer, { type PendingFile } from "./Composer";
import ConversationSwitcher from "./ConversationSwitcher";
import type { ChangeAction } from "./ChangeSetCard";
import MessageList, { type PlaceLinkHandlers } from "./MessageList";
import UndoToast from "./UndoToast";

export type AssistantPanelProps = PlaceLinkHandlers & {
  tripId: string;
  onClose: () => void;
  /** Whether this member may apply the assistant's proposed changes (owners and editors). */
  canEdit?: boolean;
  /** Runs before a change is applied or undone, e.g. to save hand edits still waiting (a change made against an
   * older plan is then refused rather than overwriting them). */
  beforeApply?: () => Promise<void>;
  /** A change was applied or undone: the trip page reloads the plan and shows what changed. */
  onTripChanged?: (change: AssistantChangeSet) => void;
  /** The change the trip page is previewing, and how to start or stop previewing one (null). */
  previewingId?: string | null;
  onPreviewChange?: (change: AssistantChangeSet | null) => void;
  /** Lets the trip page's preview banner apply or discard the change it shows, the same way the card does. */
  ref?: React.Ref<AssistantPanelHandle>;
  /** Whether the chat is shown large (the trip page sizes it), and switching that. Without onToggleExpanded there's
   * no expand button. */
  expanded?: boolean;
  onToggleExpanded?: () => void;
};

export type AssistantPanelHandle = {
  decide: (change: AssistantChangeSet, action: ChangeAction) => Promise<void>;
};

type Failure = { message: string; retryable: boolean; question: string };

// How often, and how many times, a decision cut off mid-request is looked up again (about two minutes in all).
const RECHECK_MS = 3_000;
const RECHECKS = 40;

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  const next = { ...record };
  delete next[key];
  return next;
}

let fileCounter = 0;

function sharedFiles(files: PendingFile[]): AssistantSharedFile[] {
  return files.flatMap((f) => (f.attachment ? [{ id: f.attachment.id, filename: f.attachment.filename, kind: f.attachment.kind }] : []));
}

function hasFiles(event: React.DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes("Files");
}

/** The trip changed after the change was proposed (apply) or applied (undo). */
const CHANGE_STALE = "CHANGE_STALE";
const UNDO_STALE = "The trip changed since, so Undo isn't available.";

function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The assistant couldn't be reached. Check your connection and try again.";
}

/** The trip's assistant: a chat card that answers from the itinerary and its places' data (Story 8) and drafts
 * changes for the traveler to apply or discard (Story 9). It fills the container it's given (the trip page floats it
 * over the map). Mount it while it's open: each opening starts a new conversation (saved with its first question),
 * and past ones are in the switcher. */
export default function AssistantPanel({
  tripId,
  onClose,
  canOpenPlace,
  onOpenPlace,
  canEdit = false,
  beforeApply,
  onTripChanged,
  previewingId = null,
  onPreviewChange,
  ref,
  expanded = false,
  onToggleExpanded,
}: AssistantPanelProps) {
  // Usually already loaded: the trip page prefetches them (lib/assistantCache).
  const [conversations, setConversations] = useState<AssistantConversation[]>(() => cachedConversations(tripId) ?? []);
  const [listLoading, setListLoading] = useState(() => cachedConversations(tripId) === undefined);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [streamedText, setStreamedText] = useState("");
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [deciding, setDeciding] = useState<Record<string, ChangeAction>>({});
  const [changeErrors, setChangeErrors] = useState<Record<string, string>>({});
  // Story 12: the steps of the answer being written (the checklist), and each finished answer's, by message id.
  const [steps, setSteps] = useState<AssistantStep[]>([]);
  const stepsRef = useRef<AssistantStep[]>([]);
  const [stepsByMessage, setStepsByMessage] = useState<Record<string, AssistantStep[]>>({});
  // Proposals the trip moved past (409 CHANGE_STALE on Apply), the one being asked again, and the undo toast.
  const [stale, setStale] = useState<Record<string, true>>({});
  const [reproposingId, setReproposingId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ change: AssistantChangeSet | null; message: string } | null>(null);
  // Files for the next question (Story 10): each sent and read as soon as it's picked, so Send only waits for those.
  const [files, setFiles] = useState<PendingFile[]>([]);
  const [pendingFiles, setPendingFiles] = useState<AssistantSharedFile[]>([]);
  const [dragging, setDragging] = useState(false);
  const uploadsRef = useRef<Map<string, AbortController>>(new Map());
  const abortRef = useRef<AbortController | null>(null);
  const selectionRef = useRef(0); // the latest selection, so a slower earlier load can't replace it
  const busy = pendingQuestion !== null || loadingConversation;

  const updateList = (change: (list: AssistantConversation[]) => AssistantConversation[]) =>
    setConversations((list) => {
      const next = change(list);
      storeConversations(tripId, next);
      return next;
    });

  const refreshList = useCallback(async () => {
    try {
      setConversations(await loadConversations(tripId, { fresh: true }));
      setLoadError(null);
    } catch (error) {
      setLoadError(messageOf(error));
    }
  }, [tripId]);

  // The member's earlier conversations on this trip, for the switcher: shown from the cache at once, refreshed here.
  useEffect(() => {
    let cancelled = false;
    loadConversations(tripId).then(
      (list) => {
        if (cancelled) return;
        setConversations(list);
        setListLoading(false);
      },
      (error: unknown) => {
        if (cancelled) return;
        setListLoading(false);
        // A failed refresh of a list already shown isn't worth an error; a list that never came is.
        if (cachedConversations(tripId) === undefined) setLoadError(messageOf(error));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  useEffect(() => {
    const uploads = uploadsRef.current;
    return () => {
      abortRef.current?.abort();
      uploads.forEach((controller) => controller.abort());
    };
  }, []);

  const updateFile = (key: string, change: Partial<PendingFile>) =>
    setFiles((list) => list.map((f) => (f.key === key ? { ...f, ...change } : f)));

  /** Pick files for the next question: each is checked here first (a clear error at once), then sent and read. Their
   * chips are added before any upload starts, so the first progress report has a chip to land on. */
  const addFiles = (picked: File[]) => {
    let room = MAX_FILES_PER_MESSAGE - files.filter((f) => !f.error).length;
    const added: PendingFile[] = [];
    const toSend: { key: string; file: File }[] = [];
    for (const file of picked) {
      const key = `file-${++fileCounter}`;
      const base = { key, filename: file.name, kind: fileKind(file), progress: 0 };
      const problem = room <= 0 ? `Up to ${MAX_FILES_PER_MESSAGE} files can go with one message.` : fileProblem(file);
      if (problem) {
        added.push({ ...base, error: problem });
        continue;
      }
      room -= 1;
      added.push(base);
      toSend.push({ key, file });
    }
    setFiles((list) => [...list, ...added]);
    for (const { key, file } of toSend) {
      const controller = new AbortController();
      uploadsRef.current.set(key, controller);
      uploadAttachment(tripId, file, (sent) => updateFile(key, { progress: sent }), controller.signal)
        .then((attachment) => updateFile(key, { attachment, progress: 1, kind: attachment.kind }))
        .catch((error: unknown) => {
          if (!controller.signal.aborted) updateFile(key, { error: messageOf(error) });
        })
        .finally(() => uploadsRef.current.delete(key));
    }
  };

  const removeFile = (key: string) => {
    uploadsRef.current.get(key)?.abort();
    setFiles((list) => list.filter((f) => f.key !== key));
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // A dialog over the page (the delete confirmation) closes on its own Escape; the assistant stays open. A large
      // chat goes back to its usual size first.
      if (event.key !== "Escape" || document.querySelector(".wp-modal-overlay")) return;
      if (expanded && onToggleExpanded) onToggleExpanded();
      else onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, expanded, onToggleExpanded]);

  const selectConversation = async (id: string | null) => {
    const selection = ++selectionRef.current;
    setFailure(null);
    setActiveId(id);
    if (id === null) {
      setMessages([]);
      setLoadingConversation(false);
      return;
    }
    // A conversation opened before (or prefetched from the switcher) shows at once; otherwise wait for it.
    const cached = cachedConversation(tripId, id);
    setMessages(cached?.messages ?? []);
    setLoadingConversation(!cached);
    try {
      const detail = await loadConversation(tripId, id);
      if (selectionRef.current === selection) setMessages(detail.messages);
    } catch (error) {
      if (selectionRef.current === selection && !cached) setLoadError(messageOf(error));
    } finally {
      if (selectionRef.current === selection) setLoadingConversation(false);
    }
  };

  const updateSteps = (change: (list: AssistantStep[]) => AssistantStep[]) => {
    stepsRef.current = change(stepsRef.current);
    setSteps(stepsRef.current);
  };

  const ask = async (question: string) => {
    const shared = sharedFiles(files);
    setFailure(null);
    setDraft("");
    setPendingFiles(shared);
    setPendingQuestion(question);
    setStreamedText("");
    setToolStatus(null);
    updateSteps(() => []);
    const controller = new AbortController();
    abortRef.current = controller;
    let conversationId = activeId;
    const fail = (message: string, retryable: boolean) => {
      // The question goes back in the box, so Retry (or an edit) needs no retyping.
      setFailure({ message, retryable, question });
      setDraft(question); // the files stay picked too
      setPendingQuestion(null);
      setPendingFiles([]);
      setStreamedText("");
      setToolStatus(null);
      updateSteps(() => []);
    };
    try {
      if (conversationId === null) {
        const created = await createConversation(tripId);
        conversationId = created.id;
        setActiveId(created.id);
      }
      await streamAssistantMessage(
        tripId,
        conversationId,
        question,
        {
          onDelta: (text) => setStreamedText((so_far) => so_far + text),
          onReset: () => setStreamedText(""),
          onToolStart: (tool) => {
            setToolStatus(tool.label ?? "Looking that up");
            updateSteps((list) => stepStarted(list, tool));
          },
          onToolEnd: (tool) => {
            setToolStatus(null);
            updateSteps((list) => stepFinished(list, tool));
          },
          onDone: (answer) => {
            const asked: AssistantMessage = {
              id: `asked-${answer.id}`,
              seq: answer.seq - 1,
              role: "user",
              content: question,
              createdAt: answer.createdAt,
              attachments: shared,
            };
            setMessages((previous) => [...previous, asked, answer]);
            const finished = stepsRef.current;
            if (finished.length > 0) setStepsByMessage((all) => ({ ...all, [answer.id]: finished }));
            updateSteps(() => []);
            forgetConversation(tripId, conversationId ?? "");
            const sent = new Set(shared.map((f) => f.id));
            setFiles((list) => list.filter((f) => !(f.attachment && sent.has(f.attachment.id))));
            setPendingFiles([]);
            setPendingQuestion(null);
            setStreamedText("");
            setToolStatus(null);
            void refreshList();
          },
          onError: (error) => fail(error.message, error.retryable),
        },
        controller.signal,
        shared.map((f) => f.id),
      );
    } catch (error) {
      if (controller.signal.aborted) return;
      fail(messageOf(error), !(error instanceof ApiError) || error.status === 429 || error.status >= 500);
    }
  };

  /** Apply, discard or undo a proposed change or one of its alternatives (by its own id), then show the card's new
   * state: every decision returns the card's change with its alternatives as they now stand. */
  /** A decision whose request was cut off (timed out, or the connection dropped) may still have been made: applying a
   * settings change plans the trip again, which can outlast the request. Reads the stored conversation until the
   * change has settled, and returns its card if the decision went through, null if it didn't (or can't be told). */
  const decidedAnyway = async (changeId: string, action: ChangeAction): Promise<AssistantChangeSet | null> => {
    if (!activeId) return null;
    for (let attempt = 0; attempt < RECHECKS; attempt++) {
      forgetConversation(tripId, activeId);
      let standing: ReturnType<typeof changeStanding> = null;
      try {
        standing = changeStanding((await loadConversation(tripId, activeId)).messages, changeId);
      } catch {
        return null;
      }
      if (standing?.status === DECIDED_STATUS[action]) return standing.card;
      if (standing?.status !== "applying") return null; // still pending (never got there) or decided otherwise
      await new Promise((resolve) => setTimeout(resolve, RECHECK_MS));
    }
    return null;
  };

  /** Apply, discard or undo a proposed change or one of its alternatives (by its own id), then show the card's new
   * state: every decision returns the card's change with its alternatives as they now stand. */
  const decide = async (change: AssistantChangeSet, action: ChangeAction) => {
    setDeciding((now) => ({ ...now, [change.id]: action }));
    setChangeErrors((now) => without(now, change.id));
    try {
      if (action !== "discard") await beforeApply?.();
      const send = { apply: applyAssistantChange, discard: discardAssistantChange, undo: undoAssistantChange }[action];
      let updated: AssistantChangeSet;
      try {
        updated = await send(tripId, change.id);
      } catch (error) {
        const cutOff = error instanceof ApiError && error.code === API_CONNECTION_CODE;
        const recovered = cutOff ? await decidedAnyway(change.id, action) : null;
        if (!recovered) throw error;
        updated = recovered;
      }
      setMessages((list) => list.map((m) => (m.change?.id === updated.id ? { ...m, change: updated } : m)));
      if (activeId) forgetConversation(tripId, activeId);
      if (previewingId === change.id) onPreviewChange?.(null);
      if (action !== "discard") onTripChanged?.(decidedOption(updated) ?? updated);
      if (action === "apply") setToast({ change, message: "Change applied." });
      if (action === "undo") setToast({ change: null, message: "Change undone." });
    } catch (error) {
      const staleNow = error instanceof ApiError && error.code === CHANGE_STALE;
      if (staleNow && action === "apply") {
        // Story 12: the card says the trip changed and offers to ask again; no raw error under it.
        setStale((now) => ({ ...now, [change.id]: true }));
        return;
      }
      if (staleNow && action === "undo") {
        setChangeErrors((now) => ({ ...now, [change.id]: UNDO_STALE }));
        setToast({ change: null, message: UNDO_STALE });
        return;
      }
      setChangeErrors((now) => ({ ...now, [change.id]: messageOf(error) }));
    } finally {
      setDeciding((now) => without(now, change.id));
    }
  };

  useImperativeHandle(ref, () => ({ decide }));

  /** Story 12: ask again, against the trip as it is now, the question that led to a proposal the trip moved past.
   * The old proposal is discarded first, so only the new one can be applied. */
  const repropose = async (change: AssistantChangeSet) => {
    const at = messages.findIndex((m) => m.change?.id === change.id);
    const question = [...messages.slice(0, at)].reverse().find((m) => m.role === "user")?.content;
    if (at < 0 || !question || busy) return;
    setReproposingId(change.id);
    try {
      await decide(change, "discard");
      setStale((now) => without(now, change.id));
      await ask(question);
    } finally {
      setReproposingId(null);
    }
  };

  const rename = async (id: string, title: string) => {
    try {
      const updated = await renameConversation(tripId, id, title);
      updateList((list) => list.map((c) => (c.id === id ? updated : c)));
    } catch (error) {
      setLoadError(messageOf(error));
    }
  };

  const remove = async (id: string) => {
    try {
      await deleteConversation(tripId, id);
      forgetConversation(tripId, id);
      updateList((list) => list.filter((c) => c.id !== id));
      if (id === activeId) void selectConversation(null);
    } catch (error) {
      setLoadError(messageOf(error));
    }
  };

  return (
    <section
      className="relative flex h-full min-h-0 w-full flex-col"
      aria-labelledby="assistant-title"
      onDragOver={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault(); // lets the files be dropped here
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        setDragging(false);
        addFiles(Array.from(event.dataTransfer.files));
      }}
    >
      {dragging && (
        <div
          className="pointer-events-none absolute inset-2 z-10 flex items-center justify-center rounded-xl border-2 border-dashed border-(--color-accent) bg-(--color-accent-subtle)/90 text-sm font-semibold text-(--color-accent)"
          aria-hidden="true"
        >
          Drop a booking, ticket, screenshot or calendar file
        </div>
      )}
      <div className="flex items-start justify-between gap-3 border-b border-border bg-surface/50 px-4 pt-3.5 pb-3">
        <div className="min-w-0">
          <span className="wp-eyebrow">Trip assistant</span>
          <h2 id="assistant-title" className="mt-0.5 font-display text-base font-semibold leading-tight text-ink">
            Ask about this trip
          </h2>
          <p className="wp-meta mt-0.5">Answers come from your itinerary and its places.</p>
        </div>
        <div className="-mr-1.5 -mt-1 flex shrink-0 items-center gap-0.5">
          {onToggleExpanded && (
            <button
              type="button"
              onClick={onToggleExpanded}
              className="wp-icon-button"
              data-sheet-hide // the phone sheet is already full screen
              aria-label={expanded ? "Make the assistant smaller" : "Make the assistant larger"}
              aria-pressed={expanded}
              title={expanded ? "Smaller" : "Larger"}
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
                {expanded ? (
                  <path d="M6.5 2.5v4h-4M9.5 13.5v-4h4M6.5 6.5 2 2M9.5 9.5 14 14" />
                ) : (
                  <path d="M10 2.5h3.5V6M6 13.5H2.5V10M13.5 2.5 9 7M2.5 13.5 7 9" />
                )}
              </svg>
            </button>
          )}
          <button type="button" onClick={onClose} className="wp-icon-button" aria-label="Minimize the assistant" title="Minimize">
            <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        </div>
      </div>

      <div className="border-b border-border px-4 py-2.5">
        <ConversationSwitcher
          conversations={conversations}
          listLoading={listLoading}
          activeId={activeId}
          disabled={busy}
          onSelect={(id) => void selectConversation(id)}
          onPreview={(id) => prefetchConversation(tripId, id)}
          onRename={(id, title) => void rename(id, title)}
          onDelete={(id) => void remove(id)}
        />
        {loadError && <p className="wp-helper wp-helper--error mt-2">{loadError}</p>}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {loadingConversation ? (
          <p className="wp-meta inline-flex items-center gap-2">
            <span className="wp-spinner" aria-hidden="true" /> Loading conversation…
          </p>
        ) : (
          <MessageList
            messages={messages}
            pendingQuestion={pendingQuestion}
            pendingFiles={pendingFiles}
            streamedText={streamedText}
            toolStatus={toolStatus}
            liveSteps={steps}
            stepsByMessage={stepsByMessage}
            canOpenPlace={canOpenPlace}
            onOpenPlace={onOpenPlace}
            onPickSuggestion={(question) => {
              if (!busy) void ask(question); // asked at once: no paste-then-Send
            }}
            changes={{
              canDecide: canEdit,
              deciding,
              errors: changeErrors,
              onApply: (change) => void decide(change, "apply"),
              onDiscard: (change) => void decide(change, "discard"),
              onUndo: (change) => void decide(change, "undo"),
              previewingId,
              onPreview: onPreviewChange && ((change) => onPreviewChange(previewingId === change.id ? null : change)),
              stale,
              reproposingId,
              onRepropose: (change) => void repropose(change),
            }}
          />
        )}
      </div>

      <div className="space-y-3 border-t border-border bg-surface/50 px-4 py-3">
        <UndoToast
          message={toast?.message ?? null}
          onUndo={toast?.change && canEdit ? () => {
            const applied = toast.change;
            setToast(null);
            if (applied) void decide(applied, "undo");
          } : undefined}
          onClose={() => setToast(null)}
        />
        {failure && (
          <div className="wp-alert flex items-start justify-between gap-3" role="alert">
            <span>{failure.message}</span>
            {failure.retryable && (
              <Button variant="secondary" size="sm" className="shrink-0" onClick={() => void ask(failure.question)}>
                Retry
              </Button>
            )}
          </div>
        )}
        <Composer
          draft={draft}
          onDraftChange={setDraft}
          onSend={() => void ask(draft.trim())}
          busy={busy}
          focusKey={activeId ?? "new"}
          files={files}
          onAddFiles={addFiles}
          onRemoveFile={removeFile}
        />
      </div>
    </section>
  );
}
