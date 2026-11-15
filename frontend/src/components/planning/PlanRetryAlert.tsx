"use client";

import { Button } from "@/components/ui";
import { PLAN_GENERATION_FAILED_MESSAGE } from "@/lib/api";

export interface PlanRetryAlertProps {
  /** What went wrong; generation failing is the default. */
  message?: string;
  /** Generate the plan again. */
  onRetry: () => void;
  /** A retry is running: the button shows its spinner and can't be pressed again. */
  retrying: boolean;
  onDismiss: () => void;
}

/**
 * Shown when the trip needs a new plan it doesn't have: generating it failed on the backend's side (502
 * plan_generation_failed, nothing saved, so the plan on screen is the one the trip still has), or the saved plan's
 * days don't match the trip's dates. "Try again" asks for a new one.
 */
export default function PlanRetryAlert({
  message = PLAN_GENERATION_FAILED_MESSAGE,
  onRetry,
  retrying,
  onDismiss,
}: PlanRetryAlertProps) {
  return (
    <div role="alert" className="wp-alert flex flex-wrap items-center gap-x-3 gap-y-2">
      <svg
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        className="shrink-0"
        aria-hidden="true"
      >
        <circle cx="8" cy="8" r="6.5" />
        <path d="M8 4.5v4M8 11h.01" />
      </svg>
      <span className="min-w-0 flex-1 leading-snug">{message}</span>
      <div className="flex items-center gap-1">
        <Button size="sm" variant="secondary" loading={retrying} onClick={onRetry}>
          Try again
        </Button>
        <button type="button" className="wp-icon-button" onClick={onDismiss} aria-label="Dismiss" disabled={retrying}>
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </div>
    </div>
  );
}
