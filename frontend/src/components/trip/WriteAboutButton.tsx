"use client";

import type { TripLocation } from "@/components/planning/types";

/** Under an activity's photo on the map: write a journal entry about it (its day and place picked already). */
export default function WriteAboutButton({ place, onWrite }: { place: TripLocation; onWrite: (place: TripLocation) => void }) {
  return (
    <button type="button" className="wp-activity-photo-add" onClick={() => onWrite(place)}
      aria-label={`Write a journal entry about ${place.name}`}>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M15.5 4.5l4 4L9 19H5v-4z" />
      </svg>
      Write about it
    </button>
  );
}
