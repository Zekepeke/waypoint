"use client";

import { useEffect, useRef } from "react";

import { cx } from "@/components/ui/cx";

export interface ToastProps {
  /** The text to show. Null or empty hides the toast. */
  message: string | null;
  /** Called when the toast has been up for `duration`. Without it the toast stays until `message` is cleared. */
  onClose?: () => void;
  /** Milliseconds before `onClose` is called. Defaults to 6000. */
  duration?: number;
  className?: string;
}

/**
 * A short status message pinned to the bottom of the screen (`.wp-toast`), announced politely to screen readers.
 * Show one at a time: set `message` to show it, and clear it from `onClose`.
 */
function Toast({ message, onClose, duration = 6000, className }: ToastProps) {
  // Held in a ref so a parent re-rendering with a new onClose function doesn't restart the timer.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });
  const closes = Boolean(onClose);
  useEffect(() => {
    if (!message || !closes) return;
    const timer = window.setTimeout(() => onCloseRef.current?.(), duration);
    return () => window.clearTimeout(timer);
  }, [message, closes, duration]);

  if (!message) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      className={cx("wp-toast fixed bottom-4 left-4 right-4 z-50 wp-body-sm sm:left-auto sm:right-6 sm:bottom-6", className)}
    >
      {message}
    </div>
  );
}

export default Toast;
