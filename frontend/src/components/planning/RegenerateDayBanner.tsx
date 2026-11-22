"use client";

import { useEffect, useState } from "react";

import DayReasons from "@/components/planning/DayReasons";
import { regenerationError, type RegenerationPreview } from "@/components/planning/RegenerateDayControl";
import { Button } from "@/components/ui";
import { ApiError, applyDayRegeneration, previewDayRegeneration } from "@/lib/api";
import { undoAssistantChange } from "@/lib/assistant";

export interface RegenerateDayBannerProps {
  tripId: string;
  preview: RegenerationPreview;
  /** A new preview of the same day (Try another, or Preview again after the trip changed). */
  onPreview: (preview: RegenerationPreview) => void;
  onCancel: () => void;
  /** Saved: the page leaves the preview, reloads the plan and offers Undo. */
  onApplied: (changeId: string) => void;
}

/** The previewed day's actions, above the day cards like an assistant change's: Apply, Try another, Cancel. */
export default function RegenerateDayBanner({ tripId, preview, onPreview, onCancel, onApplied }: RegenerateDayBannerProps) {
  const [busy, setBusy] = useState<"apply" | "again" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const { date, constraints, excludeIds, result } = preview;

  async function previewAgain(exclude: string[]) {
    setBusy("again");
    setError(null);
    try {
      const next = await previewDayRegeneration(tripId, date, constraints, exclude);
      setStale(false);
      onPreview({ ...preview, excludeIds: exclude, result: next });
    } catch (err) {
      setError(regenerationError(err));
    } finally {
      setBusy(null);
    }
  }

  async function apply() {
    setBusy("apply");
    setError(null);
    try {
      const applied = await applyDayRegeneration(tripId, date, constraints, excludeIds, result.hash);
      onApplied(applied.changeId);
    } catch (err) {
      const message = regenerationError(err);
      setError(message);
      setStale(err instanceof ApiError && err.status === 409);
      setBusy(null);
    }
  }

  // Try another: none of the places this preview (or an earlier one) offered.
  const shown = result.day.activities.map((a) => a.placeId).filter((id): id is string => Boolean(id));
  const another = Array.from(new Set([...excludeIds, ...shown]));

  return (
    // Above the day cards (z-20), like the assistant's preview: they scroll under it.
    <div className="sticky top-0 z-20 rounded-xl border border-ink bg-panel p-3 shadow-md" role="status" data-testid="regenerate-banner">
      <span className="wp-eyebrow">Previewing a new {preview.dayLabel}</span>
      <p className="wp-meta mt-1.5">
        Nothing has changed yet. <span className="text-(--color-success) font-semibold">New</span>{" "}
        and <span className="font-semibold line-through">removed</span> stops are marked; your own and pinned stops are kept.
      </p>
      <div className="mt-1.5">
        <DayReasons reasons={result.day.reasons} planDate={date} />
      </div>
      {error && (
        <p role="alert" className="wp-alert mt-2">
          {error}
        </p>
      )}
      <div className="mt-2.5 flex flex-wrap gap-2">
        {stale ? (
          <Button size="sm" onClick={() => void previewAgain(excludeIds)} loading={busy === "again"}>
            Preview again
          </Button>
        ) : (
          <Button size="sm" onClick={() => void apply()} loading={busy === "apply"} disabled={busy === "again"}>
            Apply
          </Button>
        )}
        <Button size="sm" variant="secondary" onClick={() => void previewAgain(another)} loading={busy === "again"}
          disabled={busy === "apply"}>
          Try another
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel} disabled={busy !== null}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

export interface RegenerateUndoToastProps {
  tripId: string;
  changeId: string;
  dayLabel: string;
  onDone: () => void;
  /** Undone: the page reloads the plan. */
  onUndone: () => void;
}

export const UNDO_SECONDS = 12;

/** After a regenerated day is saved: Undo, for a few seconds (the change set's own undo route). */
export function RegenerateUndoToast({ tripId, changeId, dayLabel, onDone, onUndone }: RegenerateUndoToastProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (busy || error) return;
    const timer = window.setTimeout(onDone, UNDO_SECONDS * 1000);
    return () => window.clearTimeout(timer);
  }, [busy, error, onDone]);

  async function undo() {
    setBusy(true);
    try {
      await undoAssistantChange(tripId, changeId);
      onUndone();
      onDone();
    } catch (err) {
      setError(err instanceof ApiError && err.message ? err.message : "Couldn't undo it. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div role="status" aria-live="polite"
      className="wp-toast fixed bottom-4 left-4 right-4 z-50 wp-body-sm sm:left-auto sm:right-6 sm:bottom-6 sm:max-w-md">
      <div className="flex items-center justify-between gap-3">
        <span className="min-w-0">{error ?? `${dayLabel} was regenerated.`}</span>
        <div className="flex shrink-0 gap-2">
          {!error && (
            <Button size="sm" variant="secondary" onClick={() => void undo()} loading={busy}>
              Undo
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onDone} disabled={busy} aria-label="Dismiss">
            Close
          </Button>
        </div>
      </div>
    </div>
  );
}
