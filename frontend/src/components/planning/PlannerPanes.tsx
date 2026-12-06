"use client";

import { useState, type ReactNode } from "react";

export type PlannerPane = "itinerary" | "map";

export interface PlannerPanesProps {
  /** The itinerary sidebar. */
  itinerary: ReactNode;
  /** The map and what floats over it. */
  map: ReactNode;
  /** The pane shown first below lg. */
  initialPane?: PlannerPane;
}

const PANES: { id: PlannerPane; label: string }[] = [
  { id: "itinerary", label: "Itinerary" },
  { id: "map", label: "Map" },
];

/**
 * The trip planner's workspace. From lg (64rem) the itinerary and the map sit side by side, laid out by the panes
 * themselves. Below it they'd each get half the height, too little for either, so an Itinerary / Map toggle shows
 * one at a time at full height. Both stay mounted, so the map keeps its place and the list its scroll. (The other pane
 * is hidden by CSS, not the `hidden` attribute, which Tailwind forces off at every width.)
 */
export default function PlannerPanes({ itinerary, map, initialPane = "itinerary" }: PlannerPanesProps) {
  const [pane, setPane] = useState<PlannerPane>(initialPane);
  return (
    <main className="wp-planner">
      <div className="wp-planner-toggle">
        <div className="wp-segmented" role="group" aria-label="Show">
          {PANES.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              className="wp-segment"
              aria-pressed={pane === id}
              aria-controls={`planner-pane-${id}`}
              onClick={() => setPane(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {PANES.map(({ id }) => (
        <div key={id} id={`planner-pane-${id}`} className="wp-planner-pane" data-shown={pane === id || undefined}>
          {id === "itinerary" ? itinerary : map}
        </div>
      ))}
    </main>
  );
}
