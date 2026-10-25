"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui";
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

/** The trip's assistant: a chat card that answers from the itinerary and its places' data (Story 8). It fills
 * the container it's given (the trip page floats it over the map). Mount it while it's open: each opening starts a
 * new conversation (saved with its first question), and past ones are in the switcher. */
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
  const [suggestionPicks, setSuggestionPicks] = useState(0); // refocuses the box after a suggestion fills it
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
      // A dialog over the page (the delete confirmation) closes on its own Escape; the assistant stays open.
      if (event.key === "Escape" && !document.querySelector(".wp-modal-overlay")) onClose();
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
          activeId={activeId}
          disabled={busy}
          onSelect={(id) => void selectConversation(id)}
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
              setDraft(question);
              setSuggestionPicks((n) => n + 1);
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
          focusKey={`${activeId ?? "new"}-${suggestionPicks}`}
        />
      </div>
    </section>
  );
}
