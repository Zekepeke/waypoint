"use client";

import React, { useEffect, useRef } from "react";
import { Button } from "@/components/ui";

export type UndoToastProps = {
  /** What it says ("Change applied."); null hides it. */
  message: string | null;
  /** Offered while the change can still be undone; left out once it can't (the message says why). */
  onUndo?: () => void;
  undoing?: boolean;
  onClose: () => void;
  /** Milliseconds before it closes on its own. */
  duration?: number;
};

/** Right after a proposal is applied (Story 12): "Change applied." with Undo, the same undo the card offers. Sits in
 * the assistant's footer, above the question box, rather than over the map. */
export default function UndoToast({ message, onUndo, undoing = false, onClose, duration = 10_000 }: UndoToastProps) {
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });
  useEffect(() => {
    if (!message || undoing) return;
    const timer = window.setTimeout(() => onCloseRef.current(), duration);
    return () => window.clearTimeout(timer);
  }, [message, undoing, duration]);

  if (!message) return null;
  return (
    <div role="status" aria-live="polite" className="wp-toast wp-body-sm flex items-center justify-between gap-3">
      <span>{message}</span>
      <span className="flex shrink-0 items-center gap-1">
        {onUndo && (
          <Button size="sm" variant="secondary" onClick={onUndo} loading={undoing} aria-label="Undo the change just applied">
            Undo
          </Button>
        )}
        <button type="button" className="wp-icon-button" onClick={onClose} aria-label="Dismiss">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </span>
    </div>
  );
}
