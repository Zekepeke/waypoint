"use client";

import React, { useEffect, type ReactNode } from "react";
import dynamic from "next/dynamic";
import type { TripLocation, TripMapRenderProps, SwapSuggestion } from "./types";
import type { MemberLocation, TripRouteResult } from "@/lib/api";
import type { MapDiff } from "@/components/TripMap";

// The map (and mapbox-gl, the page's largest library) loads in its own bundle: the itinerary shows without waiting
// for it, and its download starts as soon as this area mounts, alongside the trip's data.
const loadTripMap = () => import("@/components/TripMap");
const TripMap = dynamic(loadTripMap, {
  ssr: false,
  loading: () => <div className="w-full h-full bg-surface" aria-hidden="true" />,
});

export interface PlanningMapAreaProps {
  locations: TripLocation[];
  selectedLocation: TripLocation | null;
  onSelectLocation: (location: TripLocation) => void;
  selectedDay?: number | null;
  tripId?: string | null;
  routeData?: TripRouteResult | null;
  tripType?: string | null;
  startCityName?: string | null;
  destinationCityName?: string | null;
  preferredAirline?: string | null;
  startDate?: string | null;
  endDate?: string | null;
  isLoading?: boolean;
  /** The viewer's live position while they share their location. */
  selfPosition?: { lat: number; lng: number; accuracy: number } | null;
  /** Other members' last shared positions. */
  memberLocations?: MemberLocation[];
  renderMap?: (props: TripMapRenderProps) => ReactNode;
  children?: ReactNode;
  previewLocation?: (TripLocation | SwapSuggestion) | null;
  onDismissPreview?: () => void;
  /** Previewing an assistant change: how each stop differs, by location id (see TripMap). */
  diffs?: Record<string, MapDiff> | null;
}

export default function PlanningMapArea({
  locations,
  selectedLocation,
  onSelectLocation,
  selectedDay,
  tripId,
  routeData,
  tripType,
  startCityName,
  destinationCityName,
  preferredAirline,
  startDate,
  endDate,
  isLoading = false,
  selfPosition,
  memberLocations,
  renderMap,
  children,
  previewLocation,
  onDismissPreview,
  diffs,
}: PlanningMapAreaProps) {
  useEffect(() => {
    void loadTripMap();
  }, []);

  return (
    <section
      className="order-1 lg:order-2 flex-1 min-h-0 relative bg-surface overflow-hidden"
      aria-label="Trip route map"
    >
      {renderMap ? (
        renderMap({
          locations,
          selectedLocation,
          onSelectLocation,
          selectedDay,
          previewLocation,
          onDismissPreview,
        })
      ) : isLoading ? (
        <div className="w-full h-full flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none">
          <div className="w-8 h-8 rounded-full border-2 border-amber border-t-transparent animate-spin mb-3 shadow-xs" />
          <p className="text-sm font-semibold text-ink">Loading trip itinerary & route...</p>
          <p className="text-xs text-muted mt-1 max-w-xs">
            Preparing locations and calculating routes before initializing the map.
          </p>
        </div>
      ) : locations.length === 0 && !startCityName && !destinationCityName ? (
        <div className="w-full h-full flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none">
          <div className="w-12 h-12 rounded-full bg-border/40 flex items-center justify-center mb-3 text-muted">
            <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={1.5}
                d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7"
              />
            </svg>
          </div>
          <p className="text-sm font-semibold text-ink">No map data available</p>
          <p className="text-xs text-muted mt-1 max-w-xs">
            Add stops to your itinerary to view route points and attractions on the map.
          </p>
        </div>
      ) : (
        <TripMap
          locations={locations}
          selectedLocation={selectedLocation}
          previewLocation={previewLocation}
          onDismissPreview={onDismissPreview}
          onSelectLocation={onSelectLocation}
          selectedDay={selectedDay}
          tripId={tripId ?? undefined}
          routePoints={routeData?.points}
          routeDistance={routeData?.distanceText}
          routeDuration={routeData?.durationText}
          tripType={tripType ?? undefined}
          startCityName={startCityName ?? undefined}
          destinationCityName={destinationCityName ?? undefined}
          preferredAirline={preferredAirline ?? undefined}
          startDate={startDate ?? undefined}
          endDate={endDate ?? undefined}
          selfPosition={selfPosition}
          memberLocations={memberLocations}
          diffs={diffs}
        />
      )}

      {children}
    </section>
  );
}

