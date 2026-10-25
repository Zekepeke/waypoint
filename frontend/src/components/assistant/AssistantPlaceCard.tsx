"use client";

import type { ReactNode } from "react";
import PlaceFacts from "@/components/PlaceFacts";
import PlaceImage from "@/components/PlaceImage";
import { CostBadge } from "@/components/itinerary/BudgetTracker";
import type { SwapSuggestion, TripLocation } from "@/components/planning";
import { getNormalizedCoords } from "@/lib/mapCache";

export type AssistantPlaceCardProps = {
  place: TripLocation | SwapSuggestion;
  /** For a stop in the plan, when it is ("Day 2 · 10:00 – 11:30"); null for a place the planner suggested. */
  when: string | null;
  /** What the traveler can do with it from here (add it, show it in the itinerary). */
  actions?: ReactNode;
  onClose: () => void;
};

/** A place the assistant linked to, up close beside the chat: its photo, what it is, and its hours and contacts. */
export default function AssistantPlaceCard({ place, when, actions, onClose }: AssistantPlaceCardProps) {
  const coords = getNormalizedCoords(place);
  const about = place.summary || place.description;
  return (
    <section className="flex h-full min-h-0 w-full flex-col" aria-label={`About ${place.name}`}>
      <div className="relative shrink-0">
        <PlaceImage
          key={place.id}
          name={place.name}
          lat={coords?.lat}
          lng={coords?.lng}
          imageUrl={place.imageUrl}
          stored={place}
          priority
          className="h-40 w-full"
        />
        <button
          type="button"
          onClick={onClose}
          className="wp-icon-button absolute top-2 right-2 !bg-panel/95 shadow-sm"
          aria-label={`Close ${place.name}`}
          title="Close"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
            strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M18 6L6 18M6 6l12 12" />
          </svg>
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        <div>
          <p className="wp-eyebrow">{when ? "In your plan" : "Not in your plan yet"}</p>
          <h3 className="mt-1 font-display text-base font-bold leading-tight text-ink">{place.name}</h3>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]">
            {when && <span className="font-semibold text-ink">{when}</span>}
            {place.category && (
              <span className="rounded border border-border/40 bg-surface px-2 py-0.5 font-medium capitalize text-muted">
                {place.category.replace(/_/g, " ")}
              </span>
            )}
            <CostBadge visit={place} />
            {place.rating != null && (
              <span className="font-semibold text-amber">
                ★ {place.rating.toFixed(1)}
                {place.userRatingsTotal ? ` (${place.userRatingsTotal.toLocaleString()})` : ""}
              </span>
            )}
          </div>
          {about && <p className="mt-2 text-xs leading-relaxed text-muted">{about}</p>}
        </div>

        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}

        <div className="border-t border-border pt-3">
          <PlaceFacts
            reasons={place.reasons}
            score={place.score}
            isMeal={place.isMeal}
            about={place.about}
            address={place.address || place.formattedAddress}
            openingHours={place.openingHours}
            hoursSource={place.hoursSource}
            phone={place.phone}
            website={place.website}
            wikipediaUrl={place.wikipediaUrl}
          />
        </div>
      </div>
    </section>
  );
}
