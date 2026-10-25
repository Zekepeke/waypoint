"use client";

import React, { useEffect, useRef } from "react";
import { splitPlaceLinks, type AssistantMessage } from "@/lib/assistant";
import { splitBold } from "@/lib/assistantFormat";

export type PlaceLinkHandlers = {
  /** Whether a place id is on the trip page (an itinerary card or a suggestion) and can be opened. */
  canOpenPlace: (placeId: string) => boolean;
  onOpenPlace: (placeId: string) => void;
};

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
            className="font-semibold text-amber underline decoration-amber/40 underline-offset-2 hover:decoration-amber cursor-pointer bg-transparent border-0 p-0"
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
};

export default function MessageList({
  messages,
  pendingQuestion,
  streamedText,
  toolStatus,
  canOpenPlace,
  onOpenPlace,
}: MessageListProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const links = { canOpenPlace, onOpenPlace };

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length, pendingQuestion, streamedText, toolStatus]);

  if (messages.length === 0 && pendingQuestion === null) {
    return (
      <div className="px-1 py-6 text-sm text-muted space-y-2">
        <p>Ask about this trip, for example:</p>
        <ul className="list-disc pl-5 space-y-1">
          <li>What&apos;s my first stop on day 2, and when?</li>
          <li>What&apos;s open near where I&apos;ll be on day 1 at 7pm?</li>
          <li>What&apos;s the weather on day 3?</li>
        </ul>
        <p className="text-xs">Answers come from your itinerary and its places&apos; data.</p>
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
            {streamedText ? (
              <AnswerText text={streamedText} links={links} />
            ) : (
              <span className="inline-flex items-center gap-2 text-muted">
                <span className="wp-spinner" aria-hidden="true" />
                {toolStatus ?? "Thinking"}…
              </span>
            )}
            {streamedText && toolStatus && <span className="block mt-1 text-xs text-muted">{toolStatus}…</span>}
          </div>
        </>
      )}
      <div ref={endRef} />
    </div>
  );
}
