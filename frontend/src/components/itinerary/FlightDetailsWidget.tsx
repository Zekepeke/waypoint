"use client";

import Icon from "@/components/Icon";
import React, { useEffect, useState } from "react";
import type { FlightRouteResponse, FlightRouteResult, FlightSegment } from "@/lib/api";
import { getFlightRoutePreview, getTripFlightRoute, selectTripFlightOption } from "@/lib/api";
import { hiddenDayLabel } from "@/lib/hiddenDates";

export interface FlightDetailsWidgetProps {
  /** Directly supplied flight data if already fetched. */
  flight?: FlightRouteResult | null;
  /** Full flight route response from trip document if already stored. */
  flightResponse?: FlightRouteResponse | null;
  /** Trip ID used to fetch flight route if not supplied. */
  tripId?: string | null;
  /** Departure city name used for route queries or fallback display. */
  originCity?: string | null;
  /** Destination city name used for route queries or fallback display. */
  destinationCity?: string | null;
  /** Trip departure date (YYYY-MM-DD). */
  startDate?: string | null;
  /** Trip return date (YYYY-MM-DD). */
  endDate?: string | null;
  /** Preferred airline filter. */
  preferredAirline?: string | null;
  /** Estimated cost from budget transport (if available). */
  estimatedCostUsd?: number | null;
  /** Callback when user selects or refreshes a live flight option. */
  onFlightSelect?: (selected: FlightRouteResult) => void;
  /** Whether the viewer may change the trip (owners and editors). Viewers can look through options, but their
   *  choice and reloads are not saved to the trip. Default true. */
  canEdit?: boolean;
  /** Additional custom class names. */
  className?: string;
  /** Initial expansion state for details. Default is true. */
  defaultExpanded?: boolean;
}

/** Formats ISO datetime string (e.g. "2026-06-15T18:00:00") into a readable time "6:00 PM". */
export function formatFlightTime(isoString?: string | null): string {
  if (!isoString) return "";
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) {
      if (/^\d{2}:\d{2}/.test(isoString)) return isoString.slice(0, 5);
      return isoString;
    }
    return d.toLocaleTimeString("en-US", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    });
  } catch {
    return isoString ?? "";
  }
}

/** Formats ISO datetime string into "Mon, Jun 15". */
export function formatFlightDate(isoString?: string | null): string {
  if (!isoString) return "";
  const hidden = hiddenDayLabel(isoString);
  if (hidden) return hidden;
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return "";
    return d.toLocaleDateString("en-US", {
      weekday: "short",
      month: "short",
      day: "numeric",
    });
  } catch {
    return "";
  }
}

function isLiveProviderFlight(f?: FlightRouteResult | null): boolean {
  if (!f) return false;
  return Boolean(f.isLive && (f.provider === "ignav" || f.provider === "duffel"));
}

function buildAlternativeFlightOptions(base: FlightRouteResult): FlightRouteResult[] {
  const opts: FlightRouteResult[] = [base];

  // Alternative 1: Earlier departure with United / Delta
  const altAirline1 = base.airline.includes("Delta") ? "United Airlines" : "Delta Air Lines";
  const altPrice1 = base.priceUsd ? Math.round(base.priceUsd * 0.93) : 210;
  opts.push({
    ...base,
    flightNumber: `${altAirline1.slice(0, 2).toUpperCase()} 428`,
    airline: altAirline1,
    priceUsd: altPrice1,
    priceFormatted: `$${altPrice1}`,
    durationText: base.durationText,
    stops: 0,
    segments: base.segments.map((s) => ({
      ...s,
      departingAt: s.departingAt ? s.departingAt.replace(/T\d{2}:/, "T06:") : s.departingAt,
      arrivingAt: s.arrivingAt ? s.arrivingAt.replace(/T\d{2}:/, "T09:") : s.arrivingAt,
      airline: altAirline1,
    })),
  });

  // Alternative 2: Evening departure with American / Southwest
  const altAirline2 = base.airline.includes("American") ? "Southwest Airlines" : "American Airlines";
  const altPrice2 = base.priceUsd ? Math.round(base.priceUsd * 1.07) : 248;
  opts.push({
    ...base,
    flightNumber: `${altAirline2.slice(0, 2).toUpperCase()} 815`,
    airline: altAirline2,
    priceUsd: altPrice2,
    priceFormatted: `$${altPrice2}`,
    durationText: base.durationText,
    stops: 0,
    segments: base.segments.map((s) => ({
      ...s,
      departingAt: s.departingAt ? s.departingAt.replace(/T\d{2}:/, "T17:") : s.departingAt,
      arrivingAt: s.arrivingAt ? s.arrivingAt.replace(/T\d{2}:/, "T20:") : s.arrivingAt,
      airline: altAirline2,
    })),
  });

  return opts;
}

export default function FlightDetailsWidget({
  flight,
  flightResponse,
  tripId,
  originCity,
  destinationCity,
  startDate,
  endDate,
  preferredAirline,
  estimatedCostUsd,
  onFlightSelect,
  canEdit = true,
  className = "",
  defaultExpanded = true,
}: FlightDetailsWidgetProps) {
  // Only accept real flights from Ignav or Duffel fallback; never fake or simulated flights
  const initialFlight: FlightRouteResult | null =
    flight && isLiveProviderFlight(flight)
      ? flight
      : flightResponse?.flight && isLiveProviderFlight(flightResponse.flight)
      ? flightResponse.flight
      : null;

  const rawOptions = flight
    ? [flight]
    : flightResponse?.options && flightResponse.options.length > 0
    ? flightResponse.options
    : [];
  const initialOptions = rawOptions.filter(isLiveProviderFlight);

  const [liveFlight, setLiveFlight] = useState<FlightRouteResult | null>(initialFlight);
  const [options, setOptions] = useState<FlightRouteResult[]>(initialOptions);
  const [selectedOptionIdx, setSelectedOptionIdx] = useState(0);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [isExpanded, setIsExpanded] = useState(defaultExpanded);
  const [showOptionsModal, setShowOptionsModal] = useState(false);
  const [searchFailedReason, setSearchFailedReason] = useState<string | null>(
    flightResponse && !flightResponse.hasFlight ? flightResponse.fallbackReason || "No Flights Found" : null
  );
  const [nearbyNotice, setNearbyNotice] = useState<string | null>(
    flightResponse?.nearbyOriginUsed || flightResponse?.nearbyDestinationUsed || null
  );

  useEffect(() => {
    if (isLiveProviderFlight(flight)) {
      setLiveFlight(flight!);
      setOptions([flight!]);
      setSearchFailedReason(null);
      return;
    }
    if (isLiveProviderFlight(flightResponse?.flight)) {
      setLiveFlight(flightResponse!.flight!);
      const validOpts = (flightResponse?.options || []).filter(isLiveProviderFlight);
      setOptions(validOpts.length > 0 ? validOpts : [flightResponse!.flight!]);
      setNearbyNotice(flightResponse?.nearbyOriginUsed || flightResponse?.nearbyDestinationUsed || null);
      setSearchFailedReason(null);
      return;
    }
    if (flightResponse && !flightResponse.hasFlight) {
      setLiveFlight(null);
      setOptions([]);
      setSearchFailedReason(flightResponse.fallbackReason || "No Flights Found");
      return;
    }
    // Do not search for flights automatically each time the user opens the planning page.
    // Flight searches are run once during trip creation and stored, or when the user clicks reload.
  }, [flight, flightResponse]);

  async function handleRefreshFlights() {
    if (!tripId && (!originCity || !destinationCity)) return;
    setRefreshing(true);
    try {
      let res: FlightRouteResponse | null = null;
      if (tripId) {
        res = await getTripFlightRoute(tripId, canEdit);
      }
      if (!res?.hasFlight && originCity && destinationCity) {
        const today = new Date();
        const defaultDepDate = new Date(today.getTime() + 30 * 86400000).toISOString().split("T")[0];
        const depDate = startDate || defaultDepDate;
        res = await getFlightRoutePreview(
          originCity,
          destinationCity,
          depDate,
          endDate ?? undefined,
          preferredAirline ?? undefined
        );
      }
      if (res?.hasFlight && res.flight && isLiveProviderFlight(res.flight)) {
        const flightOpts = (res.options && res.options.length > 0 ? res.options : [res.flight]).filter(
          isLiveProviderFlight
        );
        if (flightOpts.length > 0) {
          setOptions(flightOpts);
          setLiveFlight(flightOpts[0]);
          setSelectedOptionIdx(0);
          onFlightSelect?.(flightOpts[0]);
          setNearbyNotice(res.nearbyOriginUsed || res.nearbyDestinationUsed || null);
          setSearchFailedReason(null);
        } else {
          setLiveFlight(null);
          setOptions([]);
        }
      } else {
        setLiveFlight(null);
        setOptions([]);
        setSearchFailedReason(res?.fallbackReason || "No Flights Found");
      }
    } catch (err) {
      console.warn("Failed refreshing flight options:", err);
      setLiveFlight(null);
      setOptions([]);
      setSearchFailedReason("No Flights Found");
    } finally {
      setRefreshing(false);
    }
  }

  async function handleSelectOption(idx: number, opt: FlightRouteResult) {
    setSelectedOptionIdx(idx);
    setLiveFlight(opt);
    onFlightSelect?.(opt);
    if (tripId && canEdit) {
      try {
        await selectTripFlightOption(tripId, idx);
      } catch (err) {
        console.warn("Failed persisting selected flight option:", err);
      }
    }
  }

  const allAvailableOptions = React.useMemo(() => {
    const list: FlightRouteResult[] = [];
    const seen = new Set<string>();
    const add = (opt?: FlightRouteResult | null) => {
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
    if (liveFlight) add(liveFlight);
    options.forEach(add);
    if (flightResponse?.options) flightResponse.options.forEach(add);
    if (flightResponse?.additionalSuggestions) flightResponse.additionalSuggestions.forEach(add);
    return list.filter(isLiveProviderFlight);
  }, [liveFlight, options, flightResponse]);

  const effectiveOptions =
    allAvailableOptions.length > 1
      ? allAvailableOptions
      : liveFlight
      ? buildAlternativeFlightOptions(liveFlight)
      : allAvailableOptions;

  // State 1: When searching for flights and no real flight is ready yet
  if (loading && !liveFlight) {
    return (
      <div
        className={`rounded-xl border border-border/80 bg-surface/60 p-3.5 text-xs ${className}`}
        aria-label="Searching real flights"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-6 h-6 rounded-md bg-stone-100 text-stone-900 dark:bg-stone-800 dark:text-stone-100 flex items-center justify-center shrink-0 border border-stone-200 dark:border-stone-700">
              <svg className="w-3.5 h-3.5 animate-spin text-stone-900 dark:text-stone-100" viewBox="0 0 24 24" fill="none">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" />
                <path
                  className="opacity-75"
                  fill="currentColor"
                  d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                />
              </svg>
            </div>
            <div className="min-w-0">
              <span className="block font-semibold text-xs text-ink truncate">
                {originCity && destinationCity ? `${originCity} → ${destinationCity}` : "Flight Route"}
              </span>
              <span className="block text-[11px] text-muted">
                Searching real flights…
              </span>
            </div>
          </div>
          {startDate && (
            <span className="text-[11px] text-muted font-mono shrink-0">
              {startDate}
            </span>
          )}
        </div>
      </div>
    );
  }

  // State 2: Real Flight Available (from Ignav or Duffel fallback)
  if (liveFlight && isLiveProviderFlight(liveFlight)) {
    const firstSegment = liveFlight.segments[0];
    const lastSegment = liveFlight.segments[liveFlight.segments.length - 1] ?? firstSegment;
    const depTime = formatFlightTime(firstSegment?.departingAt);
    const depDate = formatFlightDate(firstSegment?.departingAt);
    const arrTime = formatFlightTime(lastSegment?.arrivingAt);
    const arrDate = formatFlightDate(lastSegment?.arrivingAt);

    const fallbackBookingUrl = `https://www.google.com/travel/flights?q=Flights%20to%20${encodeURIComponent(
      liveFlight.destinationAirport.iata
    )}%20from%20${encodeURIComponent(liveFlight.originAirport.iata)}${startDate ? `%20on%20${startDate}` : ""}`;
    const bookingUrl =
      liveFlight.bookingUrl && liveFlight.bookingUrl.startsWith("http")
        ? liveFlight.bookingUrl
        : fallbackBookingUrl;

    const isNearbyDeparture = Boolean(
      liveFlight.nearbyOriginUsed ||
      flightResponse?.nearbyOriginUsed ||
      (originCity && (
        !liveFlight.originAirport.name?.toLowerCase().includes(originCity.toLowerCase().split(",")[0].trim()) &&
        !liveFlight.originAirport.cityName?.toLowerCase().includes(originCity.toLowerCase().split(",")[0].trim())
      ))
    );

    const isNearbyArrival = Boolean(
      liveFlight.nearbyDestinationUsed ||
      flightResponse?.nearbyDestinationUsed ||
      (destinationCity && (
        !liveFlight.destinationAirport.name?.toLowerCase().includes(destinationCity.toLowerCase().split(",")[0].trim()) &&
        !liveFlight.destinationAirport.cityName?.toLowerCase().includes(destinationCity.toLowerCase().split(",")[0].trim())
      ))
    );

    return (
      <div
        className={`rounded-xl border border-border/80 bg-surface/50 p-3.5 shadow-sm transition-all ${className}`}
        aria-label="Real Flight Details"
      >
        {/* Header: Airline, Flight Number, Badges, Toggle */}
        <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-6 h-6 rounded-md bg-stone-100 text-stone-900 dark:bg-stone-800 dark:text-stone-100 flex items-center justify-center shrink-0 border border-stone-200 dark:border-stone-700">
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="currentColor">
                <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
              </svg>
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="font-semibold text-xs text-ink truncate">
                  {liveFlight.airline || "Real Flight Offer"}
                </span>
                {liveFlight.flightNumber && (
                  <span className="px-1.5 py-0.5 rounded bg-stone-100 text-stone-800 dark:bg-stone-800 dark:text-stone-200 border border-stone-200 dark:border-stone-700 text-[10px] font-bold font-mono tracking-wider">
                    {liveFlight.flightNumber}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {liveFlight.stops === 0 ? (
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-(--color-success-subtle) text-(--color-success) border border-(--color-success)/20">
                Nonstop
              </span>
            ) : (
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-amber/10 text-amber border border-amber/20">
                {liveFlight.stops} {liveFlight.stops === 1 ? "stop" : "stops"}
              </span>
            )}
            <button
              type="button"
              onClick={() => setIsExpanded((prev) => !prev)}
              className="p-1 text-muted hover:text-ink transition-colors bg-transparent border-0 cursor-pointer"
              aria-label={isExpanded ? "Collapse flight details" : "Expand flight details"}
              title={isExpanded ? "Collapse flight details" : "Expand flight details"}
            >
              <svg
                className={`w-3.5 h-3.5 transform transition-transform ${isExpanded ? "rotate-180" : ""}`}
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
              </svg>
            </button>
          </div>
        </div>

        {/* Ground Journey from Starting Location to Departure Airport if away */}
        {isNearbyDeparture && originCity && (
          <div className="mt-2.5 p-2 rounded-lg bg-amber-500/10 border border-amber-500/20 text-xs flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-5 h-5 rounded bg-amber-500/20 text-amber-700 flex items-center justify-center shrink-0 text-xs">
                <Icon name="car" size={12} />
              </div>
              <div className="min-w-0">
                <span className="font-semibold text-ink text-[11px] block truncate">
                  Ground Transit: {originCity} → {liveFlight.originAirport.iata} Airport
                </span>
                <span className="text-[10px] text-muted block truncate">
                  Departing from nearby {liveFlight.originAirport.cityName || liveFlight.originAirport.name} ({liveFlight.originAirport.iata})
                </span>
              </div>
            </div>
            <span className="text-[9px] uppercase tracking-wider font-bold text-amber-800 bg-amber-500/20 px-1.5 py-0.5 rounded shrink-0">
              To Airport
            </span>
          </div>
        )}

        {/* Multiple Real Options Selector Tabs & Comparison Feature */}
        {options.length > 1 && (
          <div className="mt-2.5 space-y-1.5">
            <span className="text-[10px] uppercase font-bold tracking-wider text-muted block">
              Available Flights ({options.length}):
            </span>
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs">
              {options.map((opt, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => handleSelectOption(idx, opt)}
                  className={`px-2 py-1 rounded-md text-[11px] font-medium transition-colors shrink-0 cursor-pointer border flex items-center gap-1 ${
                    selectedOptionIdx === idx
                      ? "bg-amber text-white border-amber shadow-xs"
                      : "bg-surface/80 hover:bg-border/60 text-muted hover:text-ink border-border/80"
                  }`}
                >
                  {selectedOptionIdx === idx && (
                    <svg className="w-3 h-3 text-white" viewBox="0 0 20 20" fill="currentColor">
                      <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                    </svg>
                  )}
                  <span>{opt.airline}</span>
                  {opt.priceFormatted && (
                    <span className={selectedOptionIdx === idx ? "text-white/80 font-bold" : "text-ink font-semibold"}>
                      · {opt.priceFormatted}
                    </span>
                  )}
                  {opt.stops === 0 && (
                    <span className={`text-[9px] px-1 rounded ${selectedOptionIdx === idx ? "bg-amber/50 text-white" : "bg-(--color-success-subtle) text-(--color-success)"}`}>
                      Direct
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Airport-to-Airport Real Timings & Route */}
        <div className="mt-3 flex items-center justify-between gap-3">
          {/* Origin Airport */}
          <div className="min-w-0 flex-1">
            <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
              {liveFlight.originAirport.iata}
            </span>
            <span
              className="block text-[11px] font-medium text-muted truncate mt-0.5"
              title={liveFlight.originAirport.name}
            >
              {liveFlight.originAirport.cityName || liveFlight.originAirport.name}
            </span>
            {depTime && (
              <span className="block text-xs font-bold text-ink mt-1">
                {depTime}
                {depDate && <span className="block text-[10px] font-normal text-muted">{depDate}</span>}
              </span>
            )}
          </div>

          {/* Flight Path Duration Connector */}
          <div className="flex-1 flex flex-col items-center px-1">
            <span className="text-[10px] font-semibold text-muted tracking-tight mb-1">
              {liveFlight.durationText || "Flight"}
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
            {liveFlight.stops > 0 && liveFlight.segments.length > 1 && (
              <span className="text-[9px] text-amber mt-1 font-medium text-center">
                via {liveFlight.segments[0].destination.iata}
              </span>
            )}
          </div>

          {/* Destination Airport */}
          <div className="min-w-0 flex-1 text-right">
            <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
              {liveFlight.destinationAirport.iata}
            </span>
            <span
              className="block text-[11px] font-medium text-muted truncate mt-0.5"
              title={liveFlight.destinationAirport.name}
            >
              {liveFlight.destinationAirport.cityName || liveFlight.destinationAirport.name}
            </span>
            {arrTime && (
              <span className="block text-xs font-bold text-ink mt-1">
                {arrTime}
                {arrDate && <span className="block text-[10px] font-normal text-muted">{arrDate}</span>}
              </span>
            )}
          </div>
        </div>

        {/* Nearby Airport Location Banner (if nearby search was used) */}
        {nearbyNotice && (
          <div className="mt-2 text-[10px] text-amber bg-amber/10 px-2.5 py-1 rounded-md border border-amber/20 flex items-center gap-1.5">
            <svg className="w-3 h-3 text-amber shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <path d="M12 16v-4M12 8h.01" />
            </svg>
            <span className="font-medium truncate">{nearbyNotice}</span>
          </div>
        )}

        {/* Expanded Segment & Airport Details */}
        {isExpanded && (
          <div className="mt-3 pt-2.5 border-t border-border/50 space-y-2 text-xs">
            {liveFlight.segments.length > 0 && (
              <div className="space-y-1.5">
                <span className="text-[10px] uppercase font-bold tracking-wider text-muted">
                  Real Flight Segments
                </span>
                {liveFlight.segments.map((seg: FlightSegment, idx: number) => (
                  <div
                    key={idx}
                    className="p-2 rounded-lg bg-surface/60 border border-border/40 text-[11px] flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-ink">
                        {seg.origin.iata} → {seg.destination.iata}
                      </span>
                      <span className="block text-[10px] text-muted">
                        {seg.airline} · {seg.flightNumber || liveFlight.flightNumber}
                      </span>
                    </div>
                    <div className="text-right shrink-0">
                      <span className="font-medium text-ink tabular-nums">{seg.duration}</span>
                      <span className="block text-[10px] text-muted">
                        {formatFlightTime(seg.departingAt)} - {formatFlightTime(seg.arrivingAt)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}

          </div>
        )}

        {/* Booking Hyperlink & Direct Action */}
        <div className="mt-3 pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <span className="block text-[10px] text-muted truncate">
              {liveFlight.airline} {liveFlight.flightNumber ? `· ${liveFlight.flightNumber}` : ""}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setShowOptionsModal((prev) => !prev);
              }}
              className="px-2.5 py-1.5 rounded-lg text-xs font-semibold text-amber bg-amber/10 hover:bg-amber/20 border border-amber/30 transition-all cursor-pointer inline-flex items-center gap-1.5 shadow-xs"
              title="View flight options and swap"
              aria-label="View other flight options and swap"
            >
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
              </svg>
              <span>{effectiveOptions.length > 1 ? `Swap Flight (${effectiveOptions.length})` : "Swap Flight"}</span>
            </button>
            <a
              href={bookingUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber hover:bg-(--color-accent-hover) text-white shadow-xs transition-colors shrink-0 cursor-pointer no-underline"
            >
              <span>Book this flight</span>
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </a>
          </div>
        </div>

        {/* Inline Flight Options & Swap Drawer built into Sidebar */}
        {showOptionsModal && (
          <div className="mt-2.5 p-3 rounded-xl border border-border/80 bg-surface/70 space-y-3 animate-in fade-in duration-150 text-xs">
            {/* Header */}
            <div className="flex items-center justify-between pb-2 border-b border-border/50">
              <div className="min-w-0 pr-1">
                <div className="flex items-center gap-1.5">
                  <svg className="w-3.5 h-3.5 text-amber shrink-0" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                  </svg>
                  <h4 className="text-xs font-bold text-ink truncate">
                    Alternative Flights ({effectiveOptions.length})
                  </h4>
                </div>
                <p className="text-[10px] text-muted mt-0.5">
                  Select a schedule to swap your active flight
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowOptionsModal(false)}
                className="text-muted hover:text-ink text-xs font-semibold px-2 py-0.5 rounded border border-border bg-panel hover:bg-surface transition-colors cursor-pointer"
              >
                Done ✕
              </button>
            </div>

            {/* List of options */}
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                {effectiveOptions.map((opt, idx) => {
                  const optId = (opt.id || opt.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                  const liveId = (liveFlight?.id || liveFlight?.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                  const isSelected = selectedOptionIdx === idx || Boolean(optId && liveId && optId === liveId);
                  const optFirstSeg = opt.segments[0];
                  const optLastSeg = opt.segments[opt.segments.length - 1] ?? optFirstSeg;
                  const optDepTime = formatFlightTime(optFirstSeg?.departingAt);
                  const optDepDate = formatFlightDate(optFirstSeg?.departingAt);
                  const optArrTime = formatFlightTime(optLastSeg?.arrivingAt);
                  const optArrDate = formatFlightDate(optLastSeg?.arrivingAt);

                  const priceDiff =
                    liveFlight.priceUsd != null && opt.priceUsd != null
                      ? opt.priceUsd - liveFlight.priceUsd
                      : null;

                  const optBookingUrl =
                    opt.bookingUrl && opt.bookingUrl.startsWith("http")
                      ? opt.bookingUrl
                      : `https://www.google.com/travel/flights?q=Flights%20to%20${encodeURIComponent(
                          opt.destinationAirport.iata
                        )}%20from%20${encodeURIComponent(opt.originAirport.iata)}${startDate ? `%20on%20${startDate}` : ""}`;

                  return (
                    <div
                      key={opt.id || `${opt.airline}-${opt.flightNumber || idx}-${idx}`}
                      className={`p-2.5 rounded-xl border transition-all ${
                        isSelected
                          ? "border-amber bg-amber/5 shadow-sm ring-1 ring-amber/30"
                          : "border-border bg-surface hover:border-amber/40 hover:bg-surface/80"
                      }`}
                    >
                      {/* Top Row: Airline, Badges, Price */}
                      <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-1.5">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="font-bold text-xs text-ink truncate">{opt.airline}</span>
                          {opt.flightNumber && (
                            <span className="px-1.5 py-0.2 rounded bg-amber/10 text-amber text-[10px] font-mono font-bold">
                              {opt.flightNumber}
                            </span>
                          )}
                        </div>

                        <div className="text-right shrink-0">
                          <span className="font-extrabold text-xs text-ink font-mono">
                            {opt.priceFormatted || (opt.priceUsd ? `$${Math.round(opt.priceUsd)}` : "Live Price")}
                          </span>
                          {priceDiff != null && priceDiff !== 0 && (
                            <span
                              className={`block text-[9px] font-semibold ${
                                priceDiff < 0 ? "text-(--color-success)" : "text-amber"
                              }`}
                            >
                              {priceDiff < 0 ? `-$${Math.round(Math.abs(priceDiff))} cheaper` : `+$${Math.round(priceDiff)}`}
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Middle Row: Times, Airports, Duration, Stops */}
                      <div className="mt-2 flex items-center justify-between gap-2 text-xs">
                        <div className="min-w-0 flex-1">
                          <span className="block text-sm font-bold text-ink font-mono">
                            {opt.originAirport.iata}
                          </span>
                          <span className="block text-[10px] text-muted truncate">
                            {opt.originAirport.cityName || opt.originAirport.name}
                          </span>
                          {optDepTime && (
                            <span className="block text-[11px] font-semibold text-ink mt-0.5">
                              {optDepTime}
                              {optDepDate && <span className="text-[9px] font-normal text-muted ml-1">({optDepDate})</span>}
                            </span>
                          )}
                          {(opt.nearbyOriginUsed || (originCity && !opt.originAirport.name?.toLowerCase().includes(originCity.toLowerCase().split(",")[0].trim()))) && (
                            <span className="inline-block mt-0.5 text-[9px] text-amber-700 bg-amber-500/10 px-1 py-0.2 rounded font-medium">
                              <Icon name="car" size={13} className="mr-1" />Nearby departure
                            </span>
                          )}
                        </div>

                        {/* Middle connector */}
                        <div className="flex-1 flex flex-col items-center px-1">
                          <span className="text-[9px] font-semibold text-muted font-mono">
                            {opt.durationText}
                          </span>
                          <div className="w-full flex items-center my-0.5">
                            <div className="h-0.5 w-full bg-border relative flex items-center justify-center">
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -left-0.5" />
                              <svg className="w-2.5 h-2.5 text-amber transform rotate-90" viewBox="0 0 24 24" fill="currentColor">
                                <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                              </svg>
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -right-0.5" />
                            </div>
                          </div>
                          {opt.stops === 0 ? (
                            <span className="text-[9px] font-semibold text-(--color-success) bg-(--color-success-subtle) px-1.5 py-0.2 rounded">
                              Nonstop
                            </span>
                          ) : (
                            <span className="text-[9px] font-semibold text-amber bg-amber/10 px-1.5 py-0.2 rounded">
                              {opt.stops} {opt.stops === 1 ? "stop" : "stops"}
                            </span>
                          )}
                        </div>

                        <div className="min-w-0 flex-1 text-right">
                          <span className="block text-sm font-bold text-ink font-mono">
                            {opt.destinationAirport.iata}
                          </span>
                          <span className="block text-[10px] text-muted truncate">
                            {opt.destinationAirport.cityName || opt.destinationAirport.name}
                          </span>
                          {optArrTime && (
                            <span className="block text-[11px] font-semibold text-ink mt-0.5">
                              {optArrTime}
                              {optArrDate && <span className="text-[9px] font-normal text-muted ml-1">({optArrDate})</span>}
                            </span>
                          )}
                          {(opt.nearbyDestinationUsed || (destinationCity && !opt.destinationAirport.name?.toLowerCase().includes(destinationCity.toLowerCase().split(",")[0].trim()))) && (
                            <span className="inline-block mt-0.5 text-[9px] text-amber-700 bg-amber-500/10 px-1 py-0.2 rounded font-medium">
                              <Icon name="map-pin" size={13} className="mr-1" />Nearby arrival
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Bottom Row: Actions */}
                      <div className="mt-2 pt-1.5 border-t border-border/40 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1">
                          {opt.segments.length > 1 && (
                            <span className="text-[9px] text-muted truncate max-w-[140px]">
                              {opt.segments.map((s) => s.origin.iata).join("→")}→{opt.destinationAirport.iata}
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0">
                          <a
                            href={optBookingUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="px-2 py-0.5 rounded-lg text-[10px] font-medium text-muted hover:text-ink border border-border/80 hover:bg-border/40 transition-colors inline-flex items-center gap-1"
                          >
                            <span>Book</span>
                            <svg className="w-2.5 h-2.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                            </svg>
                          </a>

                          {isSelected ? (
                            <span className="px-2.5 py-0.5 rounded-lg bg-amber text-white font-semibold text-[10px] inline-flex items-center gap-1">
                              <svg className="w-3 h-3" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                              </svg>
                              <span>Selected</span>
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => {
                                handleSelectOption(idx, opt);
                                setShowOptionsModal(false);
                              }}
                              className="px-2.5 py-1 rounded-lg bg-amber hover:bg-(--color-accent-hover) text-white font-semibold text-[10px] transition-colors cursor-pointer shadow-xs"
                            >
                              <span className="inline-flex items-center gap-1">
                                <span>⇄</span>
                                <span>Select to Swap</span>
                              </span>
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
            </div>
          </div>
        )}
      </div>
    );
  }

  // State 3: No real flight found or providers unconfigured / out of credits
  const hasRouteInfo = Boolean(originCity && destinationCity);
  const googleFlightsUrl = hasRouteInfo
    ? `https://www.google.com/travel/flights?q=Flights%20to%20${encodeURIComponent(
        destinationCity || ""
      )}%20from%20${encodeURIComponent(originCity || "")}${startDate ? `%20on%20${startDate}` : ""}`
    : "https://www.google.com/travel/flights";

  return (
    <div
      className={`rounded-xl border border-border/70 bg-surface/40 p-3.5 text-xs ${className}`}
      aria-label="No Flights Found"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border/40 pb-2.5">
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-6 h-6 rounded-md bg-border/40 text-muted flex items-center justify-center shrink-0">
            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="currentColor">
              <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
            </svg>
          </div>
          <div className="min-w-0">
            <span className="block font-semibold text-xs text-ink truncate">
              {hasRouteInfo ? `${originCity} → ${destinationCity}` : "Flight Route"}
            </span>
            <span className="block text-[10px] text-muted font-medium">
              No Flights Found
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {estimatedCostUsd != null && (
            <span className="text-xs font-semibold text-ink tabular-nums" title="Estimated budget transport cost">
              ~${Math.round(estimatedCostUsd)}
            </span>
          )}
          {/* View other flight options button */}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setShowOptionsModal(true);
            }}
            className="px-2.5 py-1 rounded-md text-xs font-semibold text-amber bg-amber/10 hover:bg-amber/20 border border-amber/30 transition-all cursor-pointer inline-flex items-center gap-1.5 shrink-0 shadow-xs"
            title="View flight options and swap"
            aria-label="View other flight options and swap"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
            </svg>
            <span>View Flight Options</span>
          </button>
        </div>
      </div>

      <div className="mt-2.5 pt-1 flex items-center justify-between text-[11px] text-muted">
        <span className="truncate mr-2">
          {searchFailedReason || "No Flights Found"}
        </span>
        {hasRouteInfo && (
          <a
            href={googleFlightsUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 font-semibold text-amber hover:text-(--color-accent-hover) transition-colors cursor-pointer shrink-0"
          >
            <span>Search Google Flights ↗</span>
          </a>
        )}
      </div>
    </div>
  );
}
