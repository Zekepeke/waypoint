"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  renameConversation,
  streamAssistantMessage,
  type AssistantConversation,
  type AssistantMessage,
} from "@/lib/assistant";
import Composer from "./Composer";
import ConversationSwitcher from "./ConversationSwitcher";
import MessageList, { type PlaceLinkHandlers } from "./MessageList";

export type AssistantPanelProps = PlaceLinkHandlers & {
  tripId: string;
  onClose: () => void;
};

type Failure = { message: string; retryable: boolean; question: string };

function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The assistant couldn't be reached. Check your connection and try again.";
}

/** The trip's assistant: a slide-over chat that answers from the itinerary and its places' data (Story 8).
 * Mount it while it's open: each opening starts a new conversation (saved with its first question), and past
 * ones are in the switcher. */
export default function AssistantPanel({ tripId, onClose, canOpenPlace, onOpenPlace }: AssistantPanelProps) {
  const [conversations, setConversations] = useState<AssistantConversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [streamedText, setStreamedText] = useState("");
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const busy = pendingQuestion !== null || loadingConversation;

  const refreshList = useCallback(async () => {
    try {
      setConversations(await listConversations(tripId));
      setLoadError(null);
    } catch (error) {
      setLoadError(messageOf(error));
    }
  }, [tripId]);

  // The member's earlier conversations on this trip, for the switcher.
  useEffect(() => {
    let cancelled = false;
    listConversations(tripId).then(
      (list) => {
        if (!cancelled) setConversations(list);
      },
      (error: unknown) => {
        if (!cancelled) setLoadError(messageOf(error));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const selectConversation = async (id: string | null) => {
    setFailure(null);
    setActiveId(id);
    setMessages([]);
    if (id === null) return;
    setLoadingConversation(true);
    try {
      const detail = await getConversation(tripId, id);
      setMessages(detail.messages);
    } catch (error) {
      setLoadError(messageOf(error));
    } finally {
      setLoadingConversation(false);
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

  const rename = async (id: string, title: string) => {
    try {
      const updated = await renameConversation(tripId, id, title);
      setConversations((list) => list.map((c) => (c.id === id ? updated : c)));
    } catch (error) {
      setLoadError(messageOf(error));
    }
  };

  const remove = async (id: string) => {
    try {
      await deleteConversation(tripId, id);
      setConversations((list) => list.filter((c) => c.id !== id));
      void selectConversation(null);
    } catch (error) {
      setLoadError(messageOf(error));
    }
  };

  return (
    <aside
      className="fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-border bg-panel shadow-xl sm:w-[26rem]"
      role="dialog"
      aria-label="Trip assistant"
    >
      <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
        <div>
          <h2 className="font-display text-lg leading-tight">Trip assistant</h2>
          <p className="text-xs text-muted">Answers from your itinerary and its places</p>
        </div>
        <button type="button" onClick={onClose} className="wp-icon-button" aria-label="Close the assistant">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </div>

      <div className="border-b border-border px-4 py-2">
        <ConversationSwitcher
          conversations={conversations}
          activeId={activeId}
          disabled={busy}
          onSelect={(id) => void selectConversation(id)}
          onRename={(id, title) => void rename(id, title)}
          onDelete={(id) => void remove(id)}
        />
        {loadError && <p className="wp-helper--error mt-1 text-xs">{loadError}</p>}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {loadingConversation ? (
          <p className="inline-flex items-center gap-2 text-sm text-muted">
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
          />
        )}
      </div>

      <div className="border-t border-border px-4 py-3 space-y-2">
        {failure && (
          <div className="wp-alert flex items-start justify-between gap-3 text-sm" role="alert">
            <span>{failure.message}</span>
            {failure.retryable && (
              <button
                type="button"
                className="wp-button wp-button--secondary wp-button--sm shrink-0"
                onClick={() => void ask(failure.question)}
              >
                Retry
              </button>
            )}
          </div>
        )}
        <Composer
          draft={draft}
          onDraftChange={setDraft}
          onSend={() => void ask(draft.trim())}
          disabled={busy}
          focusKey={activeId ?? "new"}
        />
      </div>
    </aside>
  );
}
