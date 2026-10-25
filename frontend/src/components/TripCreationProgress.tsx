"use client";

import { useEffect, useState } from "react";

export type CreationStage = "checking" | "creating" | "planning" | "opening";

// Where each stage starts on the bar and how far it can creep toward the next while waiting (percent), and how long
// it usually takes (ms): planning is most of it (searching places takes ~4 s).
const STAGES: Record<CreationStage, { from: number; to: number; expectedMs: number; label: string }> = {
  checking: { from: 3, to: 12, expectedMs: 800, label: "Checking your stops…" },
  creating: { from: 12, to: 20, expectedMs: 500, label: "Saving your trip…" },
  planning: { from: 20, to: 94, expectedMs: 5500, label: "Finding places and building your itinerary…" },
  opening: { from: 100, to: 100, expectedMs: 0, label: "Opening your itinerary…" },
};

/**
 * A slim progress bar for creating a trip, shown under the form while it's saved and its plan generated. The bar
 * fills by stage, easing toward the next one while it waits (it never stalls, never runs past the stage).
 */
export default function TripCreationProgress({ stage }: { stage: CreationStage }) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const started = performance.now();
    const timer = window.setInterval(() => setElapsed(performance.now() - started), 100);
    return () => window.clearInterval(timer);
  }, [stage]);

  const { from, to, expectedMs, label } = STAGES[stage];
  // Eases out: most of the stage's share by its usual duration, the rest approached slowly after.
  const share = expectedMs > 0 ? 1 - Math.exp(-elapsed / (expectedMs / 2)) : 1;
  const percent = Math.min(to, from + (to - from) * share);

  return (
    <div className="mt-4" role="status" aria-live="polite">
      <div className="flex items-center justify-between text-xs font-medium text-(color:--color-text-secondary) mb-1.5">
        <span>{label}</span>
        <span className="font-mono text-(color:--color-accent)">{Math.round(percent)}%</span>
      </div>
      <div
        className="h-1.5 w-full rounded-full bg-(color:--color-surface-muted) overflow-hidden"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        aria-label="Creating your trip"
      >
        <div
          className="h-full rounded-full bg-(color:--color-accent) transition-[width] duration-200 ease-out"
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}
