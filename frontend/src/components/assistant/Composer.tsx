"use client";

import React, { useEffect, useRef } from "react";

export const MAX_QUESTION_CHARS = 2000;

export type ComposerProps = {
  draft: string;
  onDraftChange: (text: string) => void;
  onSend: () => void;
  disabled: boolean;
  /** Focus the box when this changes (the panel opening, a new conversation). */
  focusKey: string;
};

export default function Composer({ draft, onDraftChange, onSend, disabled, focusKey }: ComposerProps) {
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const canSend = !disabled && draft.trim().length > 0;

  useEffect(() => {
    boxRef.current?.focus();
  }, [focusKey]);

  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (canSend) onSend();
      }}
    >
      <label className="sr-only" htmlFor="assistant-question">
        Ask about this trip
      </label>
      <textarea
        id="assistant-question"
        ref={boxRef}
        className="wp-textarea flex-1 resize-none text-sm min-h-[2.75rem] max-h-40"
        rows={2}
        maxLength={MAX_QUESTION_CHARS}
        placeholder="Ask about this trip…"
        value={draft}
        onChange={(event) => onDraftChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            if (canSend) onSend();
          }
        }}
      />
      <button type="submit" className="wp-button wp-button--primary wp-button--sm" disabled={!canSend}>
        Send
      </button>
    </form>
  );
}
