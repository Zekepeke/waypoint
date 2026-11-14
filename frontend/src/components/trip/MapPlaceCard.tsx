"use client";

import type { ReactNode } from "react";

import PlaceImage from "@/components/PlaceImage";
import { formatUsd } from "@/components/itinerary/BudgetTracker";
import type { TripLocation } from "@/components/planning/types";
import { getNormalizedCoords } from "@/lib/mapCache";

function clock(time?: string | null): string {
  const [h, m] = (time ?? "").split(":").map(Number);
  if (!Number.isFinite(h)) return "";
  return `${((h + 11) % 12) + 1}:${String(m || 0).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

/**
 * A map pin's place, simply, over the map (the trip preview's full map and a finished trip's map): its photo, day and
 * time, name, what it is and what it costs, a line about it, its address, and anything the page adds (`actions`; and
 * `photoAction`, under the photo).
 */
export default function MapPlaceCard({ place, onClose, actions, photoAction }: {
  place: TripLocation;
  onClose: () => void;
  actions?: ReactNode;
  /** Under the place's photo (a finished trip: add a photo of it to the album). */
  photoAction?: ReactNode;
}) {
  const photo = (
    <PlaceImage
      key={place.id}
      name={place.name}
      lat={getNormalizedCoords(place)?.lat}
      lng={getNormalizedCoords(place)?.lng}
      imageUrl={place.imageUrl}
      stored={place}
      priority
      className="tp-fullmap-photo"
    />
  );
  return (
    <div className="tp-fullmap-card" role="status">
      {photoAction ? <div className="tp-fullmap-photo-column">{photo}{photoAction}</div> : photo}
      <div className="min-w-0 flex-1">
        <p className="tp-fullmap-eyebrow">
          {place.dayNumber != null ? `Day ${place.dayNumber}` : ""}
          {place.startTime ? ` · ${clock(place.startTime)}` : ""}
          {place.endTime ? ` – ${clock(place.endTime)}` : ""}
        </p>
        <p className="tp-stop-name mt-1">{place.name}</p>
        <p className="tp-fullmap-facts">
          {place.category && <span className="capitalize">{place.category.replace(/_/g, " ")}</span>}
          {place.estimatedCostUsd != null && (
            <span className="tp-fullmap-price">
              {place.estimatedCostUsd > 0 ? `${formatUsd(place.estimatedCostUsd)} per person` : "Free"}
            </span>
          )}
        </p>
        {(place.summary || place.about || place.description) && (
          <p className="wp-body-sm tp-muted tp-clamp mt-1">{place.summary || place.about || place.description}</p>
        )}
        {place.address && <p className="tp-muted text-[11px] mt-1 truncate">{place.address}</p>}
        {actions && <div className="mt-2">{actions}</div>}
      </div>
      <button type="button" className="tp-fullmap-close" onClick={onClose} aria-label="Close">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
    </div>
  );
}
