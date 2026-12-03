"use client";

import type { TripLocation } from "@/components/planning/types";

/** On a place (beside "Write about it" and adding a photo): log what was spent there, its day and place picked
 * already, the way a journal entry is written about it. */
export default function LogExpenseButton({ place, onLog }: { place: TripLocation; onLog: (place: TripLocation) => void }) {
  return (
    <button type="button" className="wp-activity-photo-add" onClick={() => onLog(place)}
      aria-label={`Log an expense at ${place.name}`}>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
      </svg>
      Log expense
    </button>
  );
}
