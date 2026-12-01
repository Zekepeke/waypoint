"use client";

import { useEffect, type ReactNode } from "react";
import dynamic from "next/dynamic";
import type { TripLocation, TripMapRenderProps, SwapSuggestion } from "./types";
import type { HotelOption, MemberLocation, SideTripFlights, TripRouteResult } from "@/lib/api";
import type { MapDiff } from "@/components/TripMap";
import type { FlightLegView } from "@/lib/flightLegs";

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
  /** A road trip's route is still on its way from the server: the map waits for it, covered, instead of guessing. */
  routePending?: boolean;
  /** A suggested city or park picked from the Locations tab, pinned and zoomed to on the map. */
  focusPlace?: { id: string; name: string; lat: number; lng: number } | null;
  /** With a suggested place picked: the button that adds it to the trip (top left of the map). */
  tripType?: string | null;
  startCityName?: string | null;
  destinationCityName?: string | null;
  preferredAirline?: string | null;
  startDate?: string | null;
  endDate?: string | null;
  /** The flights to a destination trip's additional destinations, one per leg (their paths on the map). */
  sideTripFlights?: SideTripFlights | null;
  /** False while the picked day's hotels are still being looked up (its route waits for them). */
  dayDataReady?: boolean;
  /** A destination trip's flights, city to city, and the one picked in the day bar (its path alone is highlighted). */
  flightLegs?: FlightLegView[];
  activeFlightLeg?: number | null;
  saveStatus?: string | null;
  onFlushSave?: () => Promise<void> | void;
  isLoading?: boolean;
  /** The viewer's live position while they share their location. */
  selfPosition?: { lat: number; lng: number; accuracy: number } | null;
  /** Other members' last shared positions. */
  memberLocations?: MemberLocation[];
  renderMap?: (props: TripMapRenderProps) => ReactNode;
  children?: ReactNode;
  previewLocation?: (TripLocation | SwapSuggestion) | null;
  onDismissPreview?: () => void;
  hotel?: HotelOption | null;
  onSelectHotel?: (hotel: HotelOption) => void;
  /** The picked driving day's stretch of the route, km from the trip's start (see TripMap). */
  dayRouteSpan?: { fromKm: number; toKm: number; totalKm: number } | null;
  /** Hotel options for the night the picked day ends in, one pin each besides the chosen hotel. */
  dayHotelOptions?: HotelOption[];
  /** The hotel the night before the picked day, where its route starts from. */
  dayStartHotel?: HotelOption | null;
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
  routePending,
  focusPlace,
  tripType,
  startCityName,
  destinationCityName,
  preferredAirline,
  startDate,
  endDate,
  sideTripFlights,
  dayDataReady,
  flightLegs,
  activeFlightLeg,
  saveStatus,
  onFlushSave,
  isLoading = false,
  selfPosition,
  memberLocations,
  renderMap,
  children,
  previewLocation,
  onDismissPreview,
  hotel,
  onSelectHotel,
  dayRouteSpan,
  dayHotelOptions,
  dayStartHotel,
  diffs,
}: PlanningMapAreaProps) {
  useEffect(() => {
    void loadTripMap();
  }, []);

  return (
    <section
      className="@container order-1 lg:order-2 flex-1 min-h-0 relative bg-surface overflow-hidden"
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
      ) : locations.length === 0 && !startCityName && !destinationCityName && isLoading ? (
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
        <>
          <TripMap
            locations={locations}
            selectedLocation={selectedLocation}
            previewLocation={previewLocation}
            onDismissPreview={onDismissPreview}
            onSelectLocation={onSelectLocation}
            selectedDay={selectedDay}
            tripId={tripId ?? undefined}
            routePoints={routeData?.points}
            routePending={routePending}
            focusPlace={focusPlace}
            routeDistance={routeData?.distanceText}
            routeDuration={routeData?.durationText}
            tripType={tripType ?? undefined}
            startCityName={startCityName ?? undefined}
            destinationCityName={destinationCityName ?? undefined}
            preferredAirline={preferredAirline ?? undefined}
            startDate={startDate ?? undefined}
            endDate={endDate ?? undefined}
            sideTripFlights={sideTripFlights}
            dayDataReady={dayDataReady}
            flightLegs={flightLegs}
            activeFlightLeg={activeFlightLeg}
            selfPosition={selfPosition}
            memberLocations={memberLocations}
            hotel={hotel}
            dayRouteSpan={dayRouteSpan}
            dayHotelOptions={dayHotelOptions}
            dayStartHotel={dayStartHotel}
            onSelectHotel={onSelectHotel}
            diffs={diffs}
          />
          {isLoading && (
            <div className="absolute top-4 left-1/2 -translate-x-1/2 z-20 pointer-events-none animate-in fade-in duration-150">
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-panel/90 backdrop-blur-md border border-border shadow-md text-xs font-semibold text-ink">
                <div className="w-3.5 h-3.5 rounded-full border-2 border-amber border-t-transparent animate-spin" />
                <span>Updating plan…</span>
              </div>
            </div>
          )}
        </>
      )}

      {children}
    </section>
  );
}
