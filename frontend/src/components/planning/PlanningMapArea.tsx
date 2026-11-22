"use client";

import React, { useEffect, useRef, useState, type ReactNode } from "react";
import dynamic from "next/dynamic";
import type { TripLocation, TripMapRenderProps, SwapSuggestion } from "./types";
import type { FlightRouteResponse, FlightRouteResult, HotelOption, MemberLocation, SideTripFlights, TripRouteResult } from "@/lib/api";
import { formatFlightTime } from "@/components/itinerary/FlightDetailsWidget";
import type { MapDiff } from "@/components/TripMap";
import type { FlightLegView } from "@/lib/flightLegs";
import type { BookedFlightRow } from "@/lib/bookings";
import { hiddenDayLabel } from "@/lib/hiddenDates";

// The map (and mapbox-gl, the page's largest library) loads in its own bundle: the itinerary shows without waiting
// for it, and its download starts as soon as this area mounts, alongside the trip's data.
const loadTripMap = () => import("@/components/TripMap");
const TripMap = dynamic(loadTripMap, {
  ssr: false,
  loading: () => <div className="w-full h-full bg-surface" aria-hidden="true" />,
});

export interface PlanningMapAreaProps {
  /** Leave out the flight widget: a community trip opened from Browse Trips. */
  hideFlights?: boolean;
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
  selectedFlight?: FlightRouteResult | null;
  flightResponse?: FlightRouteResponse | null;
  /** The trip's flight's confirmation number, when it's one the traveler booked (members only). */
  bookedFlightConfirmation?: string | null;
  /** Every flight the traveler imported (lib/bookings.bookedFlights), listed on the flight card whatever day it's on. */
  bookedFlights?: readonly BookedFlightRow[];
  /** Remove an imported booking by its pinned item's id (owners and editors); unset hides the buttons. */
  onRemoveBooking?: (itemId: string, title: string) => void;
  /** The flights to a destination trip's additional destinations, one per leg; listed under the main flight. */
  sideTripFlights?: SideTripFlights | null;
  /** False while the picked day's hotels are still being looked up (its route waits for them). */
  dayDataReady?: boolean;
  /** A destination trip's flights, city to city, and the one picked in the day bar (its path alone is highlighted). */
  flightLegs?: FlightLegView[];
  activeFlightLeg?: number | null;
  onFlightSelect?: (selected: FlightRouteResult) => void;
  /** The flight picked for an additional-destination leg (by leg index) instead of the one found, and picking one.
   * Given, the page holds them (its cost tracker counts them); else they're kept here for this visit. */
  sideLegPicks?: Record<number, FlightRouteResult>;
  onSideLegPick?: (legIndex: number, flight: FlightRouteResult) => void;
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
  isFlightOpen?: boolean;
  onToggleFlight?: () => void;
  onCloseFlight?: () => void;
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

/**
 * When the traveler prefers airlines and the flight shown isn't on one: another option is (swap to it), or none found
 * is (this is the best there is, and the others can still be looked at). From each flight's own `preferred` mark, so
 * it follows a swap made on this page.
 */
export function PreferredAirlineNotice({
  flight,
  options,
  onSwap,
}: {
  flight: FlightRouteResult;
  options: readonly FlightRouteResult[];
  onSwap?: () => void;
}) {
  if (flight.preferred == null || flight.preferred) return null;
  const better = options.find((o) => o.preferred);
  return (
    <div
      role="status"
      className="mb-2.5 flex items-start justify-between gap-2 rounded-lg border border-border bg-surface px-2.5 py-2 text-[11px] text-ink"
    >
      <span>
        {better
          ? `${flight.airline} isn't one of your preferred airlines. A ${better.airline} flight is available.`
          : `No flights on your preferred airlines were found for this route, so this is on ${flight.airline}.`}
      </span>
      {onSwap && (
        <button
          type="button"
          onClick={onSwap}
          className="shrink-0 rounded-md border border-border bg-panel px-2 py-0.5 font-semibold text-ink hover:bg-surface cursor-pointer"
        >
          {better ? "Swap" : "See options"}
        </button>
      )}
    </div>
  );
}

function FlightSummary({
  flight,
  startDate,
  onSwap,
  options = [],
  confirmationNumber,
  onRemove,
}: {
  flight: FlightRouteResult;
  startDate?: string | null;
  onSwap?: () => void;
  /** The other flights the traveler could swap to, for the preferred-airline notice. */
  options?: readonly FlightRouteResult[];
  /** A booked flight's confirmation number, for its members. */
  confirmationNumber?: string | null;
  /** Remove a booked flight (owners and editors); unset otherwise. */
  onRemove?: () => void;
}) {
  // A flight the traveler booked (an imported confirmation): nothing to swap to or book, and no fare read.
  const booked = flight.provider === "booking";
  const firstSeg = flight.segments?.[0];
  const lastSeg = flight.segments?.[flight.segments.length - 1] ?? firstSeg;
  const depTimeText = formatFlightTime(firstSeg?.departingAt);
  const arrTimeText = formatFlightTime(lastSeg?.arrivingAt);
  const bookingUrl =
    flight.bookingUrl && flight.bookingUrl.startsWith("http")
      ? flight.bookingUrl
      : `https://www.google.com/travel/flights?q=Flights%20to%20${encodeURIComponent(
          flight.destinationAirport.iata
        )}%20from%20${encodeURIComponent(flight.originAirport.iata)}${startDate ? `%20on%20${startDate}` : ""}`;
  return (
    <>
                      {!booked && <PreferredAirlineNotice flight={flight} options={options} onSwap={onSwap} />}
                      {/* Airport-to-Airport Basic Timings & Route */}
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0 flex-1">
                          <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
                            {flight.originAirport.iata}
                          </span>
                          <span className="block text-[11px] font-medium text-muted truncate mt-0.5">
                            {flight.originAirport.cityName || flight.originAirport.name}
                          </span>
                          {depTimeText && (
                            <span className="block text-xs font-bold text-ink mt-1">
                              {depTimeText}
                            </span>
                          )}
                        </div>

                        <div className="flex-1 flex flex-col items-center px-1">
                          <span className="text-[10px] font-semibold text-muted tracking-tight mb-1">
                            {flight.durationText || "Flight"}
                          </span>
                          <div className="w-full flex items-center">
                            <div className="h-0.5 w-full bg-border relative flex items-center justify-center">
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -left-0.5" />
                              <svg className="w-3.5 h-3.5 text-amber transform rotate-90" viewBox="0 0 24 24" fill="currentColor">
                                <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                              </svg>
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -right-0.5" />
                            </div>
                          </div>
                          {flight.stops === 0 ? (
                            <span className="text-[9px] font-semibold text-(--color-success) bg-(--color-success-subtle) px-1.5 py-0.2 rounded mt-1 border border-(--color-success)/20">
                              Nonstop
                            </span>
                          ) : (
                            <span className="text-[9px] font-semibold text-amber bg-amber/10 px-1.5 py-0.2 rounded mt-1 border border-amber/20">
                              {flight.stops} {flight.stops === 1 ? "stop" : "stops"}
                            </span>
                          )}
                        </div>

                        <div className="min-w-0 flex-1 text-right">
                          <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
                            {flight.destinationAirport.iata}
                          </span>
                          <span className="block text-[11px] font-medium text-muted truncate mt-0.5">
                            {flight.destinationAirport.cityName || flight.destinationAirport.name}
                          </span>
                          {arrTimeText && (
                            <span className="block text-xs font-bold text-ink mt-1">
                              {arrTimeText}
                            </span>
                          )}
                        </div>
                      </div>

                      {booked ? (
                        <div className="pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
                          <span className="wp-tag wp-tag--solid">Booked</span>
                          {confirmationNumber && (
                            <span className="text-[11px] text-muted">
                              Confirmation{" "}
                              <span className="font-mono font-bold text-ink select-all">{confirmationNumber}</span>
                            </span>
                          )}
                          {onRemove && <RemoveBookingButton label={`${flight.airline} ${flight.flightNumber}`.trim()} onClick={onRemove} />}
                        </div>
                      ) : (
                      /* Bottom row: Price, Swap, and Book */
                      <div className="pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
                        <div>
                          <span className="text-sm font-extrabold text-ink font-mono">
                            {flight.priceFormatted || (flight.priceUsd ? `$${Math.round(flight.priceUsd)}` : "Live Price")}
                          </span>
                          <span className="block text-[9px] text-muted">per traveler</span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {onSwap && (
                          <button
                            type="button"
                            onClick={onSwap}
                            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold text-black bg-amber/10 hover:bg-amber/20 border border-amber/30 dark:bg-amber/15 dark:border-amber/40 transition-all cursor-pointer inline-flex items-center gap-1 shadow-xs"
                            title="Show available flights to swap"
                          >
                            <svg className="w-3.5 h-3.5 text-black" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
                            </svg>
                            <span className="text-black">Swap Flight</span>
                          </button>
                          )}

                          <a
                            href={bookingUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber hover:bg-(--color-accent-hover) text-white shadow-xs transition-colors cursor-pointer no-underline"
                          >
                            <span>Book</span>
                            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
                            </svg>
                          </a>
                        </div>
                      </div>
                      )}
    </>
  );
}

/** Takes an imported flight off the trip (its stop with it; what it made way for comes back). */
function RemoveBookingButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="px-2 py-1 rounded-md text-[11px] font-semibold text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer"
      aria-label={`Remove booking ${label}`}
      title="Remove this booking"
    >
      Remove
    </button>
  );
}

function sameFlight(a: FlightRouteResult, b: FlightRouteResult): boolean {
  if (a.id && b.id) return a.id === b.id;
  return a.airline === b.airline && a.flightNumber === b.flightNumber && a.priceUsd === b.priceUsd;
}

function legDate(iso: string): string {
  const hidden = hiddenDayLabel(iso);
  if (hidden) return hidden;
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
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
  selectedFlight,
  flightResponse,
  bookedFlightConfirmation,
  bookedFlights = [],
  onRemoveBooking,
  sideTripFlights,
  sideLegPicks,
  onSideLegPick,
  dayDataReady,
  flightLegs,
  activeFlightLeg,
  onFlightSelect,
  saveStatus,
  onFlushSave,
  isLoading = false,
  selfPosition,
  memberLocations,
  renderMap,
  children,
  previewLocation,
  onDismissPreview,
  isFlightOpen: controlledFlightOpen,
  onToggleFlight,
  onCloseFlight,
  hotel,
  onSelectHotel,
  dayRouteSpan,
  dayHotelOptions,
  dayStartHotel,
  diffs,
  hideFlights = false,
}: PlanningMapAreaProps) {
  useEffect(() => {
    void loadTripMap();
  }, []);

  const showsFlightButton = !hideFlights && Boolean(
    selectedFlight || flightResponse?.flight || flightResponse?.hasFlight || (sideTripFlights?.legs.length ?? 0) > 0 ||
    tripType === "destination" || (startCityName && destinationCityName)
  );
  useEffect(() => {
    const section = sectionRef.current;
    const button = triggerRef.current;
    if (!section) return;
    if (!button) {
      section.style.removeProperty("--flight-widget-w");
      return;
    }
    const update = () => section.style.setProperty("--flight-widget-w", `${button.offsetWidth}px`);
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(button);
    return () => observer.disconnect();
  }, [showsFlightButton, selectedFlight, flightResponse, sideTripFlights, startCityName, destinationCityName]);

  const [internalFlightOpen, setInternalFlightOpen] = useState(false);
  const [isSwappingFlight, setIsSwappingFlight] = useState(false);
  // The flight picked for an additional-destination leg (by leg index) instead of the one found, and the leg whose
  // options are showing. The page saves it with the trip (onSideLegPick); without one, it is kept for this visit.
  const [ownLegPicks, setOwnLegPicks] = useState<Record<number, FlightRouteResult>>({});
  const legPicks = sideLegPicks ?? ownLegPicks;
  const pickLeg = (legIndex: number, flight: FlightRouteResult) => {
    if (onSideLegPick) onSideLegPick(legIndex, flight);
    else setOwnLegPicks((prev) => ({ ...prev, [legIndex]: flight }));
  };
  const [swappingLeg, setSwappingLeg] = useState<number | null>(null);

  // The flight button's width varies with its label and price; the map's route badge sits to its right (--flight-widget-w).
  const sectionRef = useRef<HTMLElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  const flightOpen = controlledFlightOpen !== undefined ? controlledFlightOpen : internalFlightOpen;
  const toggleFlight = () => {
    if (onToggleFlight) {
      onToggleFlight();
    } else {
      setInternalFlightOpen((prev) => !prev);
    }
  };
  const closeFlight = () => {
    setIsSwappingFlight(false);
    if (onCloseFlight) {
      onCloseFlight();
    } else {
      setInternalFlightOpen(false);
    }
  };

  const activeFlight: FlightRouteResult | null =
    selectedFlight ?? flightResponse?.flight ?? null;

  const flightOptions: FlightRouteResult[] = React.useMemo(() => {
    const list: FlightRouteResult[] = [];
    const seen = new Set<string>();
    const addOption = (opt?: FlightRouteResult | null) => {
      if (!opt) return;
      const orig = opt.originAirport?.iata || "";
      const dest = opt.destinationAirport?.iata || "";
      const num = (opt.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
      const routeKey = orig && dest && num ? `${orig}_${dest}_${num}` : num;
      const flightId = (opt.id || routeKey).trim().toUpperCase();
      const key = flightId || `${opt.airline}::${opt.flightNumber}`;
      if (!seen.has(key)) {
        seen.add(key);
        list.push(opt);
      }
    };
    if (activeFlight) {
      addOption(activeFlight);
    }
    if (flightResponse?.options && flightResponse.options.length > 0) {
      flightResponse.options.forEach(addOption);
    }
    if (flightResponse?.additionalSuggestions && flightResponse.additionalSuggestions.length > 0) {
      flightResponse.additionalSuggestions.forEach(addOption);
    }
    return list;
  }, [flightResponse, activeFlight]);

  const sideLegs = sideTripFlights?.legs ?? [];

  // Imported flights other than the trip's own (that one is the card's main flight): a way back, one mid-trip.
  const otherBookedFlights = bookedFlights.filter((f) => !f.isTripFlight);
  const tripBookedFlight = bookedFlights.find((f) => f.isTripFlight);

  const showFlightSection = !hideFlights && Boolean(
    activeFlight ||
    bookedFlights.length > 0 ||
    sideLegs.length > 0 ||
    flightResponse?.hasFlight ||
    tripType === "destination" ||
    (startCityName && destinationCityName)
  );


  const flightTriggerLabel = activeFlight
    ? `${activeFlight.originAirport.iata} → ${activeFlight.destinationAirport.iata}`
    : startCityName && destinationCityName
    ? `${startCityName.split(",")[0]} → ${destinationCityName.split(",")[0]}`
    : "Flight";

  return (
    <section
      ref={sectionRef}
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
            selectedFlight={selectedFlight}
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

      {/* Top Left of Map: Flight Widget Trigger & Pop-Down Card */}
      {showFlightSection && (
        <div
          className="absolute top-4 left-4 z-30 flex flex-col items-start gap-2 pointer-events-none [&>*]:pointer-events-auto"
        >
          {showFlightSection && (
          <>
          {/* Top Left Trigger Button */}
          <button
            ref={triggerRef}
            type="button"
            onClick={toggleFlight}
            className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold shadow-md backdrop-blur-md transition-all cursor-pointer ${
              flightOpen
                ? "border-amber bg-amber text-white shadow-amber/25 ring-2 ring-amber/20"
                : "border-border/80 bg-panel/95 text-ink hover:border-amber/70 hover:bg-panel"
            }`}
            aria-label={flightOpen ? "Close flight details" : "Open flight details"}
            title="View flight details on map"
          >
            <svg className="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="currentColor">
              <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
            </svg>
            <span>{flightTriggerLabel}</span>
            {activeFlight?.provider === "booking" && (
              <span className={flightOpen ? "text-white font-bold" : "text-ink font-bold"}>· Booked</span>
            )}
            {activeFlight?.priceFormatted && (
              <span className={flightOpen ? "text-white font-bold" : "text-ink font-bold"}>
                · {activeFlight.priceFormatted}
              </span>
            )}
            <svg
              className={`w-3.5 h-3.5 transform transition-transform ${flightOpen ? "rotate-180" : ""}`}
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
            >
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
            </svg>
          </button>

          {/* Opened Flight Card */}
          {flightOpen && (
            <div className="w-[90vw] sm:w-[420px] max-w-[calc(100vw-2rem)] bg-panel/95 backdrop-blur-md border border-amber/30 rounded-2xl shadow-xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
              {/* Header */}
              <div className="p-3 border-b border-border/60 bg-surface/50 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  {isSwappingFlight ? (
                    <button
                      type="button"
                      onClick={() => setIsSwappingFlight(false)}
                      className="inline-flex items-center gap-1 px-2 py-1 -ml-1 rounded-md text-xs font-semibold text-black hover:bg-amber/10 transition-colors cursor-pointer"
                      title="Back to selected flight"
                    >
                      <svg className="w-3.5 h-3.5 text-black" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                      </svg>
                      <span className="text-black font-semibold">Back</span>
                    </button>
                  ) : (
                    <div className="w-6 h-6 rounded-md bg-amber/10 flex items-center justify-center shrink-0 border border-amber/20">
                      <svg className="w-3.5 h-3.5 text-black" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                      </svg>
                    </div>
                  )}
                  <span className="font-bold text-xs text-black truncate">
                    {isSwappingFlight ? "Select Flight" : (activeFlight?.airline || "Flight Details")}
                  </span>
                  {!isSwappingFlight && activeFlight?.flightNumber && (
                    <span className="px-1.5 py-0.5 rounded bg-amber/10 text-black border border-amber/20 text-[10px] font-bold font-mono">
                      {activeFlight.flightNumber}
                    </span>
                  )}
                </div>

                {/* Corner controls: Close button */}
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={closeFlight}
                    className="p-1.5 rounded-lg text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer"
                    title="Close flight card"
                    aria-label="Close flight card"
                  >
                    <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <line x1="18" y1="6" x2="6" y2="18" />
                      <line x1="6" y1="6" x2="18" y2="18" />
                    </svg>
                  </button>
                </div>
              </div>

              {/* Body: Flight Options List (when swapping) or Selected Flight Summary (default) */}
              {isSwappingFlight ? (
                <div className="p-3 max-h-[360px] overflow-y-auto space-y-2 text-xs">
                  {flightOptions.length > 0 ? (
                    flightOptions.map((opt, idx) => {
                      const optId = (opt.id || opt.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                      const activeId = (activeFlight?.id || activeFlight?.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                      const isSelected = Boolean(activeFlight && (
                        (optId && activeId && optId === activeId) ||
                        (opt.flightNumber && opt.flightNumber === activeFlight.flightNumber && opt.airline === activeFlight.airline) ||
                        (opt.priceUsd === activeFlight.priceUsd && opt.airline === activeFlight.airline && opt.durationText === activeFlight.durationText)
                      ));
                      const optFirstSeg = opt.segments?.[0];
                      const optLastSeg = opt.segments?.[opt.segments.length - 1] ?? optFirstSeg;
                      const optDepTime = formatFlightTime(optFirstSeg?.departingAt);
                      const optArrTime = formatFlightTime(optLastSeg?.arrivingAt);
                      const stopsText = opt.stops === 0 ? "Nonstop" : `${opt.stops} stop${opt.stops > 1 ? "s" : ""}`;

                      return (
                        <div
                          key={opt.id || `${opt.airline}-${opt.flightNumber || idx}-${idx}`}
                          onClick={() => {
                            onFlightSelect?.(opt);
                            setIsSwappingFlight(false);
                          }}
                          className={`p-3 rounded-xl border transition-all cursor-pointer flex items-center justify-between gap-3 ${
                            isSelected
                              ? "border-amber bg-amber/5 ring-1 ring-amber/50"
                              : "border-border/80 bg-surface/80 hover:border-amber/60 hover:bg-surface"
                          }`}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="font-bold text-ink truncate">{opt.airline}</span>
                              {opt.flightNumber && (
                                <span className="px-1.5 py-0.5 rounded bg-amber/10 text-black border border-amber/20 text-[10px] font-mono font-bold">
                                  {opt.flightNumber}
                                </span>
                              )}
                              {isSelected && (
                                <span className="px-1.5 py-0.5 rounded bg-amber/20 text-amber-800 dark:text-amber-300 font-bold text-[10px]">
                                  Selected
                                </span>
                              )}
                              {opt.preferred && (
                                <span className="px-1.5 py-0.5 rounded bg-(--color-success-subtle) text-(--color-success) border border-(--color-success)/20 font-bold text-[10px]">
                                  Preferred airline
                                </span>
                              )}
                            </div>
                            <div className="flex items-center flex-wrap gap-x-2 gap-y-0.5 text-[11px] text-muted mt-1">
                              <span className="font-mono font-medium text-ink">
                                {opt.originAirport.iata} → {opt.destinationAirport.iata}
                              </span>
                              {optDepTime && optArrTime && (
                                <>
                                  <span>·</span>
                                  <span>{optDepTime} - {optArrTime}</span>
                                </>
                              )}
                              <span>·</span>
                              <span>{opt.durationText}</span>
                              <span>·</span>
                              <span>{stopsText}</span>
                            </div>
                          </div>

                          <div className="text-right shrink-0">
                            <span className="block font-extrabold text-ink font-mono text-sm">
                              {opt.priceFormatted || (opt.priceUsd ? `$${Math.round(opt.priceUsd)}` : "Live Price")}
                            </span>
                            <button
                              type="button"
                              className={`mt-1 px-2.5 py-1 rounded-md text-[11px] font-semibold transition-all ${
                                isSelected
                                  ? "bg-amber text-white shadow-xs"
                                  : "bg-surface border border-border text-ink hover:border-amber hover:text-amber"
                              }`}
                            >
                              {isSelected ? "Current" : "Select"}
                            </button>
                          </div>
                        </div>
                      );
                    })
                  ) : (
                    <div className="py-6 text-center text-muted">
                      <p className="text-xs">No additional flights available for this route.</p>
                    </div>
                  )}
                </div>
              ) : (
                <div className="p-3.5 space-y-3 text-xs">
                  {activeFlight ? (
                    <FlightSummary
                      flight={activeFlight}
                      startDate={startDate}
                      onSwap={() => setIsSwappingFlight(true)}
                      options={flightOptions}
                      confirmationNumber={bookedFlightConfirmation}
                      onRemove={
                        onRemoveBooking && tripBookedFlight && activeFlight.id === `booking-${tripBookedFlight.id}`
                          ? () => onRemoveBooking(tripBookedFlight.id, tripBookedFlight.title)
                          : undefined
                      }
                    />
                  ) : (
                    <div className="py-2 text-center text-muted">
                      <p className="text-xs">No live flight selected for this route.</p>
                      <button
                        type="button"
                        onClick={() => setIsSwappingFlight(true)}
                        className="mt-2 px-3 py-1 text-xs font-semibold text-black bg-amber/10 hover:bg-amber/20 rounded-lg border border-amber/30 cursor-pointer inline-flex items-center gap-1"
                      >
                        <span className="text-black">Search flight options</span>
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* The traveler's own flights that aren't the main one above */}
              {!isSwappingFlight && otherBookedFlights.length > 0 && (
                <div className="px-3.5 pb-3.5 text-xs" aria-label="Your booked flights">
                  <p className="mb-1.5 border-t border-border/50 pt-2.5 text-[10px] font-semibold uppercase tracking-wide text-muted">
                    Your booked flights
                  </p>
                  <ul className="space-y-1.5">
                    {otherBookedFlights.map((f) => (
                      <li key={f.id} className="rounded-lg border border-border/70 bg-surface/70 px-2.5 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-bold text-ink">{f.route}</span>
                          <span className="wp-tag wp-tag--solid">Booked</span>
                        </div>
                        <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] text-muted">
                          <span>{f.date}</span>
                          <span>·</span>
                          <span>{f.times}</span>
                          {f.flight && (
                            <>
                              <span>·</span>
                              <span>{f.flight}</span>
                            </>
                          )}
                        </div>
                        {(f.confirmationNumber || onRemoveBooking) && (
                          <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-muted">
                            <span>
                              {f.confirmationNumber && (
                                <>
                                  Confirmation{" "}
                                  <span className="font-mono font-bold text-ink select-all">{f.confirmationNumber}</span>
                                </>
                              )}
                            </span>
                            {onRemoveBooking && (
                              <RemoveBookingButton label={f.flight ?? f.route} onClick={() => onRemoveBooking(f.id, f.title)} />
                            )}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Every other leg of the trip: the flights to the additional destinations */}
              {!isSwappingFlight && sideLegs.length > 0 && (
                <div className="px-3.5 pb-3.5 text-xs" aria-label="Flights for each leg of the trip">
                  <p className="mb-1.5 border-t border-border/50 pt-2.5 text-[10px] font-semibold uppercase tracking-wide text-muted">
                    {sideTripFlights?.mode === "road" ? "Additional destinations by road" : "Additional destination flights"}
                  </p>
                  {sideTripFlights?.mode === "road" && sideTripFlights.note && (
                    <p className="mb-2 rounded-md bg-amber/10 px-2 py-1.5 font-medium text-amber-800 dark:text-amber-300">
                      {sideTripFlights.note}
                    </p>
                  )}
                  <ul className="space-y-3">
                    {sideLegs.map((leg) => (
                      <li key={leg.index} className="rounded-xl border border-border/60 bg-surface/50 p-3">
                        <p className="mb-2 flex items-center justify-between gap-2 text-[11px] font-semibold text-muted">
                          <span className="truncate">
                            {leg.origin.split(",")[0]} → {leg.destination.split(",")[0]}
                          </span>
                          <span className="shrink-0 font-normal">
                            {leg.kind === "round_trip" ? "Round trip" : "One way"} · {legDate(leg.departDate)}
                            {leg.kind === "round_trip" && leg.returnDate ? ` – ${legDate(leg.returnDate)}` : ""}
                          </span>
                        </p>
                        {(() => {
                          const shown = legPicks[leg.index] ?? leg.flight ?? null;
                          const options = leg.options ?? [];
                          if (swappingLeg === leg.index) {
                            return (
                              <div className="space-y-2">
                                <button
                                  type="button"
                                  onClick={() => setSwappingLeg(null)}
                                  className="text-[11px] font-semibold text-ink underline cursor-pointer"
                                >
                                  Back
                                </button>
                                {options.length > 0 ? (
                                  options.map((opt, idx) => {
                                    const selected = shown ? sameFlight(opt, shown) : false;
                                    const stopsText = opt.stops === 0 ? "Nonstop" : `${opt.stops} stop${opt.stops > 1 ? "s" : ""}`;
                                    return (
                                      <button
                                        type="button"
                                        key={opt.id || `${opt.airline}-${opt.flightNumber}-${idx}`}
                                        onClick={() => {
                                          pickLeg(leg.index, opt);
                                          setSwappingLeg(null);
                                        }}
                                        className={`flex w-full items-center justify-between gap-3 rounded-lg border p-2 text-left cursor-pointer ${
                                          selected ? "border-amber bg-amber/5" : "border-border/80 bg-surface/80 hover:border-amber/60"
                                        }`}
                                      >
                                        <span className="min-w-0">
                                          <span className="block truncate font-bold text-ink">
                                            {opt.airline}{opt.flightNumber ? ` ${opt.flightNumber}` : ""}
                                            {selected ? " · Selected" : ""}
                                            {opt.preferred ? " · Preferred airline" : ""}
                                          </span>
                                          <span className="block text-[11px] text-muted">
                                            {opt.originAirport.iata} → {opt.destinationAirport.iata} · {opt.durationText} · {stopsText}
                                          </span>
                                        </span>
                                        <span className="shrink-0 font-mono font-extrabold text-ink">
                                          {opt.priceFormatted || (opt.priceUsd ? `$${Math.round(opt.priceUsd)}` : "Live Price")}
                                        </span>
                                      </button>
                                    );
                                  })
                                ) : (
                                  <p className="text-muted">No other flights available for this leg.</p>
                                )}
                              </div>
                            );
                          }
                          if (!shown) return <p className="font-medium text-amber-800 dark:text-amber-300">No flight found</p>;
                          return (
                            <>
                              <p className="mb-2 text-xs font-bold text-ink">
                                {shown.airline}
                                {shown.flightNumber ? ` ${shown.flightNumber}` : ""}
                              </p>
                              <FlightSummary
                                flight={shown}
                                startDate={leg.departDate}
                                onSwap={options.length > 1 ? () => setSwappingLeg(leg.index) : undefined}
                                options={options}
                              />
                            </>
                          );
                        })()}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          </>
          )}
        </div>
      )}

      {children}
    </section>
  );
}
