"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState } from "react";

import PlaceImage from "@/components/PlaceImage";
import { formatUsd } from "@/components/itinerary/BudgetTracker";
import type { TripLocation } from "@/components/planning/types";
import type { TripPlanResponse, TripResponse, TripRouteResult } from "@/lib/api";
import { getNormalizedCoords } from "@/lib/mapCache";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";

function clock(time?: string | null): string {
  const [h, m] = (time ?? "").split(":").map(Number);
  if (!Number.isFinite(h)) return "";
  return `${((h + 11) % 12) + 1}:${String(m || 0).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

// The planner's map (Mapbox GL), loaded only when the full map is opened.
const TripMap = dynamic(() => import("@/components/TripMap"), {
  ssr: false,
  loading: () => <div className="h-full w-full bg-(--color-surface-muted)" aria-hidden="true" />,
});

export interface FullTripMapProps {
  trip: TripResponse;
  plan: TripPlanResponse;
  route?: TripRouteResult | null;
  onClose: () => void;
}

/**
 * The trip preview's map, full screen: every place on the trip as the planner draws it (numbered pins, a road trip's
 * route), to pan and zoom around, one day at a time or all of them. Picking a pin says what it is. Closes on Escape,
 * the close button, or the Back to the trip button.
 */
export default function FullTripMap({ trip, plan, route, onClose }: FullTripMapProps) {
  const [day, setDay] = useState<number | null>(null);
  const [picked, setPicked] = useState<TripLocation | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  const { locations, days } = useMemo(() => adaptPlanToTripLocations(plan, trip), [plan, trip]);
  const dayNumbers = useMemo(
    () => days.map((d) => d.dayNumber).filter((n) => locations.some((l) => l.dayNumber === n)),
    [days, locations],
  );
  const shown = picked && (day == null || picked.dayNumber === day) ? picked : null;

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden"; // the page behind doesn't scroll under the map
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  return (
    <div className="tp-fullmap" role="dialog" aria-modal="true" aria-label={`Map of ${trip.name}`}>
      <div className="tp-fullmap-bar">
        <div className="min-w-0">
          <p className="tp-fullmap-eyebrow">The whole trip</p>
          <h2 className="tp-fullmap-title">{trip.name}</h2>
        </div>
        {dayNumbers.length > 1 && (
          <div className="tp-fullmap-days" role="group" aria-label="Show a day">
            <button type="button" className="wp-chip" aria-pressed={day == null} onClick={() => setDay(null)}>
              All days
            </button>
            {dayNumbers.map((n) => (
              <button key={n} type="button" className="wp-chip" aria-pressed={day === n} onClick={() => setDay(n)}>
                Day {n}
              </button>
            ))}
          </div>
        )}
        <button ref={closeRef} type="button" className="tp-fullmap-close" onClick={onClose} aria-label="Close the map">
          <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </div>

      <div className="tp-fullmap-canvas">
        <TripMap
          locations={locations}
          selectedLocation={shown}
          onSelectLocation={(l) => setPicked((p) => (p?.id === l.id ? null : l))}
          selectedDay={day}
          tripId={trip.id}
          tripType={trip.tripType}
          routePoints={route?.points ?? null}
          routeDistance={route?.distanceText}
          routeDuration={route?.durationText}
          startCityName={trip.startingCity}
          destinationCityName={trip.primaryDestination}
        />
        {shown && (
          // The picked place, simply: its photo, name, when, what it is and what it costs, and a line about it.
          <div className="tp-fullmap-card" role="status">
            <PlaceImage
              key={shown.id}
              name={shown.name}
              lat={getNormalizedCoords(shown)?.lat}
              lng={getNormalizedCoords(shown)?.lng}
              imageUrl={shown.imageUrl}
              stored={shown}
              priority
              className="tp-fullmap-photo"
            />
            <div className="min-w-0 flex-1">
              <p className="tp-fullmap-eyebrow">
                Day {shown.dayNumber}
                {shown.startTime ? ` · ${clock(shown.startTime)}` : ""}
                {shown.endTime ? ` – ${clock(shown.endTime)}` : ""}
              </p>
              <p className="tp-stop-name mt-1">{shown.name}</p>
              <p className="tp-fullmap-facts">
                {shown.category && <span className="capitalize">{shown.category.replace(/_/g, " ")}</span>}
                {shown.estimatedCostUsd != null && (
                  <span className="tp-fullmap-price">
                    {shown.estimatedCostUsd > 0 ? `${formatUsd(shown.estimatedCostUsd)} per person` : "Free"}
                  </span>
                )}
              </p>
              {(shown.summary || shown.about || shown.description) && (
                <p className="wp-body-sm tp-muted tp-clamp mt-1">{shown.summary || shown.about || shown.description}</p>
              )}
              {shown.address && <p className="tp-muted text-[11px] mt-1 truncate">{shown.address}</p>}
            </div>
            <button type="button" className="tp-fullmap-close" onClick={() => setPicked(null)} aria-label="Close">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M4 4l8 8M12 4l-8 8" />
              </svg>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
