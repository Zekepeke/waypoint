"use client";

import React, { useEffect, useRef } from "react";
import { Button, Textarea } from "@/components/ui";

export const MAX_QUESTION_CHARS = 2000;

export type ComposerProps = {
  draft: string;
  onDraftChange: (text: string) => void;
  onSend: () => void;
  /** An answer is on its way: the box stays editable, sending waits. */
  busy: boolean;
  /** Focus the box when this changes (the panel opening, another conversation, a suggestion picked). */
  focusKey: string;
};

export default function Composer({ draft, onDraftChange, onSend, busy, focusKey }: ComposerProps) {
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const canSend = !busy && draft.trim().length > 0;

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
      <Textarea
        ref={boxRef}
        aria-label="Ask about this trip"
        wrapperClassName="flex-1 min-w-0"
        className="!min-h-[3.25rem] max-h-40 resize-none"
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
      <Button type="submit" size="sm" loading={busy} disabled={!busy && !canSend}>
        Send
      </Button>
    </form>
  );
}
