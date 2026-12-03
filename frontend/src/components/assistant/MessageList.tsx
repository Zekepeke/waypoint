"use client";

import React, { useEffect, useRef } from "react";
import {
  splitPlaceLinks,
  type AssistantChangeSet,
  type AssistantMessage,
  type AssistantSharedFile,
} from "@/lib/assistant";
import { splitBold } from "@/lib/assistantFormat";
import AssistantSteps, { type AssistantStep } from "./AssistantSteps";
import ChangeSetCard, { type ChangeAction } from "./ChangeSetCard";
import FileChip from "./FileChip";

export type PlaceLinkHandlers = {
  /** Whether a place id is on the trip page (an itinerary card or a suggestion) and can be opened. */
  canOpenPlace: (placeId: string) => boolean;
  onOpenPlace: (placeId: string) => void;
};

/** Questions offered on an empty conversation; picking one fills the question box. */
export const SUGGESTED_QUESTIONS = [
  "What's my first stop on day 1, and when?",
  "What's open near where I'll be on day 1 at 7pm?",
  "What's the weather on day 2?",
  "What should I add or swap on this trip?",
];

function AnswerText({ text, links }: { text: string; links: PlaceLinkHandlers }) {
  return (
    <>
      {splitPlaceLinks(text).map((part, i) =>
        part.kind === "text" ? (
          <React.Fragment key={i}>
            {splitBold(part.text).map((run, j) =>
              run.bold ? <strong key={j}>{run.text}</strong> : <React.Fragment key={j}>{run.text}</React.Fragment>,
            )}
          </React.Fragment>
        ) : links.canOpenPlace(part.placeId) ? (
          <button
            key={i}
            type="button"
            onClick={() => links.onOpenPlace(part.placeId)}
            className="cursor-pointer border-0 bg-transparent p-0 font-semibold text-(--color-accent) underline decoration-1 underline-offset-2 hover:text-(--color-accent-hover)"
            title="Show on the trip page"
          >
            {part.name}
          </button>
        ) : (
          <span key={i} className="font-semibold">
            {part.name}
          </span>
        ),
      )}
    </>
  );
}

/** What the chat does with a change an answer proposed (Story 9). */
export type ChangeHandlers = {
  canDecide: boolean;
  /** The action in flight, per change id. */
  deciding: Record<string, ChangeAction>;
  /** The last error, per change id (e.g. the trip changed since it was proposed). */
  errors: Record<string, string>;
  onApply: (change: AssistantChangeSet) => void;
  onDiscard: (change: AssistantChangeSet) => void;
  onUndo: (change: AssistantChangeSet) => void;
  /** The change shown on the trip page now, if any, and how to show or hide one there. */
  previewingId?: string | null;
  onPreview?: (change: AssistantChangeSet) => void;
  /** Story 12: proposals the trip moved past (409 CHANGE_STALE), the one being asked again, and how to ask again. */
  stale?: Record<string, true>;
  reproposingId?: string | null;
  onRepropose?: (change: AssistantChangeSet) => void;
};

export type MessageListProps = PlaceLinkHandlers & {
  messages: AssistantMessage[];
  /** The question being answered right now (and the files shared with it), and the answer so far. */
  pendingQuestion: string | null;
  pendingFiles?: AssistantSharedFile[];
  streamedText: string;
  /** What the assistant is looking up ("Checking day 2"), while a lookup runs. */
  toolStatus: string | null;
  /** Story 12: the steps of the answer being written (the checklist), and each finished answer's, by message id. */
  liveSteps?: AssistantStep[];
  stepsByMessage?: Record<string, AssistantStep[]>;
  onPickSuggestion: (question: string) => void;
  changes?: ChangeHandlers;
};

/** A question's bubble: its text, and the files shared with it as chips (a question can be only files). */
function Question({ text, files = [] }: { text: string; files?: AssistantSharedFile[] }) {
  return (
    <div className="wp-bubble wp-bubble--user whitespace-pre-wrap leading-relaxed">
      {files.length > 0 && (
        <span className={`flex flex-wrap gap-1.5 ${text ? "mb-1.5" : ""}`} aria-label="Shared files">
          {files.map((file) => (
            <FileChip key={file.id} filename={file.filename} kind={file.kind} />
          ))}
        </span>
      )}
      {text}
    </div>
  );
}

function Status({ text }: { text: string }) {
  return (
    <span className="wp-meta inline-flex items-center gap-2">
      <span className="wp-spinner" aria-hidden="true" />
      {text}…
    </span>
  );
}

export default function MessageList({
  messages,
  pendingQuestion,
  pendingFiles = [],
  streamedText,
  toolStatus,
  liveSteps = [],
  stepsByMessage = {},
  canOpenPlace,
  onOpenPlace,
  onPickSuggestion,
  changes,
}: MessageListProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const links = { canOpenPlace, onOpenPlace };

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length, pendingQuestion, streamedText, toolStatus, liveSteps.length]);

  if (messages.length === 0 && pendingQuestion === null) {
    return (
      <div className="space-y-4 py-2">
        <div>
          <span className="wp-eyebrow">Try asking</span>
          <p className="wp-meta mt-1">Tap one to ask it, or type your own question.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((question) => (
            <button key={question} type="button" className="wp-chip text-left leading-snug" onClick={() => onPickSuggestion(question)}>
              {question}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="wp-chat" aria-live="polite">
      {messages.map((message) => (
        <React.Fragment key={message.id}>
          {message.role === "user" ? (
            <Question text={message.content} files={message.attachments} />
          ) : (
            <div className="wp-bubble whitespace-pre-wrap leading-relaxed">
              <AnswerText text={message.content} links={links} />
              {(stepsByMessage[message.id] ?? []).length > 0 && (
                <AssistantSteps steps={stepsByMessage[message.id]} className="mt-2 border-t border-border pt-2" />
              )}
            </div>
          )}
          {message.change && changes && (
            <ChangeSetCard
              change={message.change}
              deciding={changes.deciding[message.change.id] ?? null}
              error={changes.errors[message.change.id] ?? null}
              canDecide={changes.canDecide}
              onApply={() => message.change && changes.onApply(message.change)}
              onDiscard={() => message.change && changes.onDiscard(message.change)}
              onUndo={() => message.change && changes.onUndo(message.change)}
              previewing={changes.previewingId === message.change.id}
              onPreview={changes.onPreview && (() => message.change && changes.onPreview?.(message.change))}
              onApplyAlternative={changes.onApply}
              onUndoAlternative={changes.onUndo}
              onPreviewAlternative={changes.onPreview}
              decidingOptions={Object.fromEntries((message.change.alternatives ?? [])
                .filter((a) => changes.deciding[a.id]).map((a) => [a.id, changes.deciding[a.id]]))}
              optionErrors={changes.errors}
              previewingId={changes.previewingId ?? null}
              stale={Boolean(changes.stale?.[message.change.id])}
              onRepropose={changes.onRepropose && (() => message.change && changes.onRepropose?.(message.change))}
              reproposing={changes.reproposingId === message.change.id}
            />
          )}
        </React.Fragment>
      ))}
      {pendingQuestion !== null && (
        <>
          <Question text={pendingQuestion} files={pendingFiles} />
          <div className="wp-bubble whitespace-pre-wrap leading-relaxed">
            {liveSteps.length > 0 ? (
              <>
                {streamedText && <AnswerText text={streamedText} links={links} />}
                <AssistantSteps steps={liveSteps} className={streamedText ? "mt-2 border-t border-border pt-2" : undefined} />
              </>
            ) : (
              <>
                {streamedText ? <AnswerText text={streamedText} links={links} /> : <Status text={toolStatus ?? "Thinking"} />}
                {streamedText && toolStatus && (
                  <span className="mt-2 block">
                    <Status text={toolStatus} />
                  </span>
                )}
              </>
            )}
          </div>
        </>
      )}
      <div ref={endRef} />
    </div>
  );
}
