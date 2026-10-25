"use client";

import React, { useEffect, useRef } from "react";
import { splitPlaceLinks, type AssistantMessage } from "@/lib/assistant";
import { splitBold } from "@/lib/assistantFormat";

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
  "How much is this trip estimated to cost?",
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

export type MessageListProps = PlaceLinkHandlers & {
  messages: AssistantMessage[];
  /** The question being answered right now, and the answer so far. */
  pendingQuestion: string | null;
  streamedText: string;
  /** What the assistant is looking up ("Checking day 2"), while a lookup runs. */
  toolStatus: string | null;
  onPickSuggestion: (question: string) => void;
};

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
  streamedText,
  toolStatus,
  canOpenPlace,
  onOpenPlace,
  onPickSuggestion,
}: MessageListProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const links = { canOpenPlace, onOpenPlace };

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length, pendingQuestion, streamedText, toolStatus]);

  if (messages.length === 0 && pendingQuestion === null) {
    return (
      <div className="space-y-4 py-2">
        <div>
          <span className="wp-eyebrow">Try asking</span>
          <p className="wp-meta mt-1">Pick one to start, or type your own question.</p>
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
        <div
          key={message.id}
          className={`wp-bubble whitespace-pre-wrap leading-relaxed ${message.role === "user" ? "wp-bubble--user" : ""}`}
        >
          {message.role === "assistant" ? <AnswerText text={message.content} links={links} /> : message.content}
        </div>
      ))}
      {pendingQuestion !== null && (
        <>
          <div className="wp-bubble wp-bubble--user whitespace-pre-wrap leading-relaxed">{pendingQuestion}</div>
          <div className="wp-bubble whitespace-pre-wrap leading-relaxed">
            {streamedText ? <AnswerText text={streamedText} links={links} /> : <Status text={toolStatus ?? "Thinking"} />}
            {streamedText && toolStatus && (
              <span className="mt-2 block">
                <Status text={toolStatus} />
              </span>
            )}
          </div>
        </>
      )}
      <div ref={endRef} />
    </div>
  );
}
