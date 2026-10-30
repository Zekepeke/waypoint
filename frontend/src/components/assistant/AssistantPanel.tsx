"use client";

import React, { useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { Button } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  applyAssistantChange,
  createConversation,
  deleteConversation,
  discardAssistantChange,
  renameConversation,
  undoAssistantChange,
  streamAssistantMessage,
  type AssistantChangeSet,
  type AssistantConversation,
  type AssistantMessage,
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
import Composer from "./Composer";
import ConversationSwitcher from "./ConversationSwitcher";
import type { ChangeAction } from "./ChangeSetCard";
import MessageList, { type PlaceLinkHandlers } from "./MessageList";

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
};

export type AssistantPanelHandle = {
  decide: (change: AssistantChangeSet, action: ChangeAction) => Promise<void>;
};

type Failure = { message: string; retryable: boolean; question: string };

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  const next = { ...record };
  delete next[key];
  return next;
}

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

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // A dialog over the page (the delete confirmation) closes on its own Escape; the assistant stays open.
      if (event.key === "Escape" && !document.querySelector(".wp-modal-overlay")) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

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

  const ask = async (question: string) => {
    setFailure(null);
    setDraft("");
    setPendingQuestion(question);
    setStreamedText("");
    setToolStatus(null);
    const controller = new AbortController();
    abortRef.current = controller;
    let conversationId = activeId;
    const fail = (message: string, retryable: boolean) => {
      // The question goes back in the box, so Retry (or an edit) needs no retyping.
      setFailure({ message, retryable, question });
      setDraft(question);
      setPendingQuestion(null);
      setStreamedText("");
      setToolStatus(null);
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
          onToolStart: (tool) => setToolStatus(tool.label ?? "Looking that up"),
          onToolEnd: () => setToolStatus(null),
          onDone: (answer) => {
            const asked: AssistantMessage = {
              id: `asked-${answer.id}`,
              seq: answer.seq - 1,
              role: "user",
              content: question,
              createdAt: answer.createdAt,
            };
            setMessages((previous) => [...previous, asked, answer]);
            forgetConversation(tripId, conversationId ?? "");
            setPendingQuestion(null);
            setStreamedText("");
            setToolStatus(null);
            void refreshList();
          },
          onError: (error) => fail(error.message, error.retryable),
        },
        controller.signal,
      );
    } catch (error) {
      if (controller.signal.aborted) return;
      fail(messageOf(error), !(error instanceof ApiError) || error.status === 429 || error.status >= 500);
    }
  };

  /** Apply, discard or undo a proposed change, then show its new status on its card (and in the cache). */
  const decide = async (change: AssistantChangeSet, action: ChangeAction) => {
    setDeciding((now) => ({ ...now, [change.id]: action }));
    setChangeErrors((now) => without(now, change.id));
    try {
      if (action !== "discard") await beforeApply?.();
      const send = { apply: applyAssistantChange, discard: discardAssistantChange, undo: undoAssistantChange }[action];
      const updated = await send(tripId, change.id);
      setMessages((list) => list.map((m) => (m.change?.id === updated.id ? { ...m, change: updated } : m)));
      if (activeId) forgetConversation(tripId, activeId);
      if (previewingId === change.id) onPreviewChange?.(null);
      if (action !== "discard") onTripChanged?.(updated);
    } catch (error) {
      setChangeErrors((now) => ({ ...now, [change.id]: messageOf(error) }));
    } finally {
      setDeciding((now) => without(now, change.id));
    }
  };

  useImperativeHandle(ref, () => ({ decide }));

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
      className="flex h-full min-h-0 w-full flex-col"
      aria-labelledby="assistant-title"
    >
      <div className="flex items-start justify-between gap-3 border-b border-border bg-surface/50 px-4 pt-3.5 pb-3">
        <div className="min-w-0">
          <span className="wp-eyebrow">Trip assistant</span>
          <h2 id="assistant-title" className="mt-0.5 font-display text-base font-semibold leading-tight text-ink">
            Ask about this trip
          </h2>
          <p className="wp-meta mt-0.5">Answers come from your itinerary and its places.</p>
        </div>
        <button type="button" onClick={onClose} className="wp-icon-button -mr-1.5 -mt-1 shrink-0" aria-label="Minimize the assistant" title="Minimize">
          <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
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
            streamedText={streamedText}
            toolStatus={toolStatus}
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
            }}
          />
        )}
      </div>

      <div className="space-y-3 border-t border-border bg-surface/50 px-4 py-3">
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
        />
      </div>
    </section>
  );
}
