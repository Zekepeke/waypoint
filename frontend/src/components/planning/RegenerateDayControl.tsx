"use client";

import { useState } from "react";

import { Button, Modal } from "@/components/ui";
import type { DayGroupedLocations } from "@/components/planning/types";
import {
  ApiError,
  isStaleRegeneration,
  previewDayRegeneration,
  type DayConstraints,
  type RegeneratedDay,
} from "@/lib/api";

/** A regenerated day being previewed on the trip page, and what it was asked for (Try another and Apply reuse it). */
export type RegenerationPreview = {
  date: string;
  dayNumber: number;
  dayLabel: string;
  constraints: DayConstraints;
  excludeIds: string[];
  result: RegeneratedDay;
};

/** One of the day's own planner stops, offered to avoid. */
export type AvoidableStop = { placeId: string; name: string };

export const STALE_MESSAGE = "This trip changed. Preview again.";
export const FAILED_MESSAGE = "Couldn't plan this day again. Please try again.";

/** The message for a failed preview or apply: the trip moved on, the backend's own reason, or a generic one. */
export function regenerationError(err: unknown): string {
  if (isStaleRegeneration(err)) return STALE_MESSAGE;
  return err instanceof ApiError && err.message ? err.message : FAILED_MESSAGE;
}

export interface RegenerateDayControlProps {
  tripId: string;
  /** The day as the trip page groups it: its date, number, title and stops. */
  day: DayGroupedLocations;
  onPreview: (preview: RegenerationPreview) => void;
}

/** The day's own planner stops (not meals, must-visits, pinned items or the traveler's own), which can be avoided. */
export function avoidableStops(day: DayGroupedLocations): AvoidableStop[] {
  return day.locations
    .filter((l) => l.placeId && !l.isMeal && !l.mustVisit && (l.source ?? "planner") === "planner")
    .map((l) => ({ placeId: l.placeId as string, name: l.name }));
}

/** "Regenerate this day": choose a pace, indoor only and stops to avoid, then preview the new day on the trip page. */
export default function RegenerateDayControl({ tripId, day, onPreview }: RegenerateDayControlProps) {
  const date = day.planDate ?? "";
  const { dayNumber, dayTitle: dayLabel } = day;
  const stops = avoidableStops(day);
  const [open, setOpen] = useState(false);
  const [pace, setPace] = useState<DayConstraints["pace"]>("default");
  const [indoorOnly, setIndoorOnly] = useState(false);
  const [avoid, setAvoid] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    setOpen(false);
    setError(null);
  }

  async function preview() {
    const constraints: DayConstraints = { pace, indoorOnly, avoid: { placeIds: avoid, categories: [] } };
    setBusy(true);
    setError(null);
    try {
      const result = await previewDayRegeneration(tripId, date, constraints);
      onPreview({ date, dayNumber, dayLabel, constraints, excludeIds: [], result });
      setOpen(false);
    } catch (err) {
      setError(regenerationError(err));
    } finally {
      setBusy(false);
    }
  }

  if (!date) return null; // a day not from a plan (no date to plan again)

  const toggle = (placeId: string) =>
    setAvoid((now) => (now.includes(placeId) ? now.filter((id) => id !== placeId) : [...now, placeId]));

  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        aria-label={`Regenerate ${dayLabel}`}
        onClick={(event) => {
          event.stopPropagation();
          setOpen(true);
        }}
        onKeyDown={(event) => event.stopPropagation()}
      >
        Regenerate this day
      </Button>
      {open && (
        // The dialog is portalled out of the day header, but React still bubbles its clicks and keys to it (which
        // focuses the day on a click, Enter or Space): stopped here.
        <span className="contents" onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
        <Modal
          open
          onClose={close}
          busy={busy}
          title="Regenerate this day"
          description={dayLabel}
          footer={
            <>
              <Button variant="secondary" onClick={close} disabled={busy}>
                Cancel
              </Button>
              <Button onClick={() => void preview()} loading={busy}>
                Preview
              </Button>
            </>
          }
        >
          <div className="flex flex-col gap-5">
            <p className="wp-helper">
              Your own stops and pinned items stay at their times, and so do must-visits. Other days don&apos;t change.
            </p>
            <div className="flex flex-col gap-2">
              <span className="wp-label" id="regen-pace">
                Pace
              </span>
              <div className="wp-segmented self-start" role="group" aria-labelledby="regen-pace">
                {(["default", "relaxed"] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    className="wp-segment"
                    aria-pressed={pace === value}
                    onClick={() => setPace(value)}
                  >
                    {value === "default" ? "Default" : "Relaxed"}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-between gap-4">
              <div className="min-w-0">
                <span className="wp-label" id="regen-indoor">
                  Indoor only
                </span>
                <p className="wp-helper mt-1">No parks, beaches, viewpoints or other outdoor stops.</p>
              </div>
              <button
                type="button"
                role="switch"
                className="wp-switch"
                aria-checked={indoorOnly}
                aria-labelledby="regen-indoor"
                onClick={() => setIndoorOnly((now) => !now)}
              />
            </div>
            {stops.length > 0 && (
              <div className="flex flex-col gap-2">
                <span className="wp-label" id="regen-avoid">
                  Avoid
                </span>
                <p className="wp-helper">Leave these out of the new day.</p>
                <div className="flex flex-wrap gap-2" role="group" aria-labelledby="regen-avoid">
                  {stops.map((stop) => (
                    <button
                      key={stop.placeId}
                      type="button"
                      className="wp-chip"
                      aria-pressed={avoid.includes(stop.placeId)}
                      onClick={() => toggle(stop.placeId)}
                    >
                      {stop.name}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {error && (
              <p role="alert" className="wp-alert">
                {error}
              </p>
            )}
          </div>
        </Modal>
        </span>
      )}
    </>
  );
}
