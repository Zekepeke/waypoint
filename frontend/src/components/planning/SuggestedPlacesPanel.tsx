"use client";

import React, { useEffect, useState } from "react";
import PlaceImage from "@/components/PlaceImage";
import { getTripSuggestedPlaces, type SuggestedPlace, type TripSuggestedPlaces } from "@/lib/api";

export interface SuggestedPlacesPanelProps {
  tripId: string | null;
  tripType: string | null | undefined;
  /** The place picked to see on the map (its card is highlighted), and picking one; picking it again unpicks it. */
  selectedId?: string | null;
  onSelect?: (place: SuggestedPlace | null) => void;
}

function distanceLabel(place: SuggestedPlace, roadTrip: boolean): string {
  const miles = Math.round(place.distanceKm * 0.621371);
  if (roadTrip) {
    const along = place.alongKm != null ? `${Math.round(place.alongKm * 0.621371)} mi into the drive` : null;
    const off = miles <= 1 ? "on the way" : `${miles} mi off the road`;
    return along ? `${along} · ${off}` : off;
  }
  return `${miles} mi from your destination`;
}

/**
 * Cities and national parks worth adding to the trip as stops of their own (not single activities): near the main
 * destination on a destination trip, just off the road on a road trip. Asked for once per trip when the tab opens.
 */
export default function SuggestedPlacesPanel({ tripId, tripType, selectedId = null, onSelect }: SuggestedPlacesPanelProps) {
  const [loaded, setLoaded] = useState<{ tripId: string; result: TripSuggestedPlaces | null } | null>(null);
  const roadTrip = tripType === "road_trip";
  const result = loaded && loaded.tripId === tripId ? loaded.result : undefined;

  useEffect(() => {
    if (!tripId) return;
    let cancelled = false;
    getTripSuggestedPlaces(tripId)
      .then((found) => {
        if (!cancelled) setLoaded({ tripId, result: found });
      })
      .catch(() => {
        if (!cancelled) setLoaded({ tripId, result: null });
      });
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  return (
    <div className="p-4 overflow-y-auto min-h-0 space-y-3">
      <div>
        <h4 className="font-display text-sm font-bold text-ink">Cities & parks to add</h4>
        <p className="text-xs text-muted mt-0.5">
          {roadTrip
            ? "Places just off your route, worth a stop of their own."
            : "Places within reach of your destination, worth adding as another destination."}
        </p>
      </div>

      {!tripId ? (
        <p className="text-xs text-muted">Suggestions are available once the trip is saved.</p>
      ) : result === undefined ? (
        <div role="status" className="flex items-center gap-2 text-xs text-muted">
          <span className="w-3.5 h-3.5 rounded-full border-2 border-amber border-t-transparent animate-spin" />
          <span>Finding places…</span>
        </div>
      ) : result === null ? (
        <p className="text-xs text-muted">Couldn&apos;t load suggestions right now. Try again later.</p>
      ) : result.places.length === 0 ? (
        <p className="text-xs text-muted">{result.note ?? "No cities or parks worth a stop were found near this trip."}</p>
      ) : (
        <ul className="space-y-2">
          {result.places.map((place) => {
            const selected = place.placeId === selectedId;
            return (
            <li key={place.placeId}>
              <button
                type="button"
                aria-pressed={selected}
                title={selected ? "Shown on the map (click to unpin)" : "Show on the map"}
                onClick={() => onSelect?.(selected ? null : place)}
                className={`flex w-full gap-3 rounded-xl border p-2.5 text-left transition-colors cursor-pointer ${
                  selected
                    ? "border-amber bg-amber/5 ring-1 ring-amber/50"
                    : "border-border/80 bg-surface/60 hover:border-amber/60"
                }`}
              >
              <PlaceImage
                name={place.name}
                lat={place.latitude}
                lng={place.longitude}
                showCredit={false}
                className="w-16 h-14 rounded-lg border border-border/60 shrink-0 overflow-hidden bg-stone-100"
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-sm font-semibold text-ink">{place.name}</span>
                  <span className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-amber/10 text-amber-800 dark:text-amber-300">
                    {place.kind === "park" ? "Park" : "City"}
                  </span>
                </div>
                <p className="text-[11px] font-medium text-ink/80">{place.reason}</p>
                <p className="text-[11px] text-muted">{distanceLabel(place, roadTrip)}</p>
                {place.summary && <p className="mt-0.5 line-clamp-2 text-[11px] text-muted">{place.summary}</p>}
              </div>
              </button>
            </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
