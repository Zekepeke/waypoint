"use client";

import React, { useEffect, useState } from "react";
import type { FlightRouteResponse, FlightRouteResult, FlightSegment } from "@/lib/api";
import { getFlightRoutePreview, getTripFlightRoute, selectTripFlightOption } from "@/lib/api";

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
        res = await getTripFlightRoute(tripId, true);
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
    if (tripId) {
      try {
        await selectTripFlightOption(tripId, idx);
      } catch (err) {
        console.warn("Failed persisting selected flight option:", err);
      }
    }
  }

  // State 1: When searching for flights and no real flight is ready yet
  if (loading && !liveFlight) {
    return (
      <div
        className={`rounded-xl border border-teal-500/20 bg-surface/60 p-3.5 text-xs ${className}`}
        aria-label="Searching real flights"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-6 h-6 rounded-md bg-teal-500/10 text-teal-600 flex items-center justify-center shrink-0">
              <svg className="w-3.5 h-3.5 animate-spin text-teal-600" viewBox="0 0 24 24" fill="none">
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
                Searching real flights on Ignav (Tier 1) & Duffel fallback (Tier 2)…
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

    return (
      <div
        className={`rounded-xl border border-teal-500/20 bg-gradient-to-br from-teal-500/5 via-surface to-panel p-3.5 shadow-sm transition-all ${className}`}
        aria-label="Real Flight Details"
      >
        {/* Header: Airline, Flight Number, Badges, Toggle */}
        <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-6 h-6 rounded-md bg-teal-500/10 text-teal-600 flex items-center justify-center shrink-0">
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
                  <span className="px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 text-[10px] font-bold tracking-wider">
                    {liveFlight.flightNumber}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {/* Reload flight options button: icon only, no other text */}
            <button
              type="button"
              onClick={handleRefreshFlights}
              disabled={refreshing || loading}
              className="p-1 rounded text-muted hover:text-ink hover:bg-border/60 transition-colors disabled:opacity-50 cursor-pointer border border-border/80 bg-surface inline-flex items-center justify-center"
              title="Query flight providers for new live flight options"
              aria-label="Refresh flights"
            >
              <svg
                className={`w-3.5 h-3.5 ${refreshing ? "animate-spin text-teal-600" : ""}`}
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path d="M23 4v6h-6M1 20v-6h6" strokeLinecap="round" strokeLinejoin="round" />
                <path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>

            {liveFlight.provider && (
              <span className="text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-surface border border-border/70 text-muted">
                {liveFlight.provider === "ignav" ? "Ignav" : "Duffel"}
              </span>
            )}
            {liveFlight.stops === 0 ? (
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 border border-emerald-500/20">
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

        {/* Multiple Real Options Selector Tabs */}
        {options.length > 1 && (
          <div className="mt-2.5 flex items-center gap-1.5 overflow-x-auto pb-1 text-xs">
            <span className="text-[10px] uppercase font-bold tracking-wider text-muted shrink-0 mr-0.5">
              Live Offers ({options.length}):
            </span>
            {options.map((opt, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => handleSelectOption(idx, opt)}
                className={`px-2 py-1 rounded-md text-[11px] font-medium transition-colors shrink-0 cursor-pointer border ${
                  selectedOptionIdx === idx
                    ? "bg-teal-600 text-white border-teal-600 shadow-xs"
                    : "bg-surface/80 hover:bg-border/60 text-muted hover:text-ink border-border/80"
                }`}
              >
                {opt.airline} {opt.priceFormatted ? `· ${opt.priceFormatted}` : ""}
              </button>
            ))}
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
                <div className="w-1.5 h-1.5 rounded-full bg-teal-500 absolute -left-0.5" />
                <svg className="w-3.5 h-3.5 text-teal-600 transform rotate-90" viewBox="0 0 24 24" fill="currentColor">
                  <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                </svg>
                <div className="w-1.5 h-1.5 rounded-full bg-teal-500 absolute -right-0.5" />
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
          <div className="mt-2 text-[10px] text-teal-700 bg-teal-500/10 px-2.5 py-1 rounded-md border border-teal-500/20 flex items-center gap-1.5">
            <svg className="w-3 h-3 text-teal-600 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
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

            {/* Airport Full Names */}
            <div className="space-y-1 text-[11px] text-muted pt-1">
              <div className="flex items-start gap-1.5">
                <span className="font-semibold text-ink shrink-0">{liveFlight.originAirport.iata}:</span>
                <span className="truncate">{liveFlight.originAirport.name}</span>
              </div>
              <div className="flex items-start gap-1.5">
                <span className="font-semibold text-ink shrink-0">{liveFlight.destinationAirport.iata}:</span>
                <span className="truncate">{liveFlight.destinationAirport.name}</span>
              </div>
            </div>

            {/* Fare and Route Source Indicator */}
            <div className="flex items-center justify-between text-[10px] pt-1 text-muted">
              <span className="inline-flex items-center gap-1 text-teal-700 font-medium">
                <span className="w-1.5 h-1.5 rounded-full bg-teal-500 animate-pulse" />
                {liveFlight.provider === "ignav"
                  ? "Live Ignav Fare (Tier 1)"
                  : "Live Duffel Fare (Tier 2 Fallback)"}
              </span>
              {(liveFlight.priceFormatted || liveFlight.priceUsd) && (
                <span className="font-semibold text-ink">
                  Fare: {liveFlight.priceFormatted || `$${Math.round(liveFlight.priceUsd ?? 0)}`}
                </span>
              )}
            </div>
          </div>
        )}

        {/* Booking Hyperlink & Direct Action */}
        <div className="mt-3 pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <span className="block text-[10px] text-muted truncate">
              {liveFlight.airline} {liveFlight.flightNumber ? `· ${liveFlight.flightNumber}` : ""}
            </span>
          </div>
          <a
            href={bookingUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-teal-600 hover:bg-teal-700 text-white shadow-xs transition-colors shrink-0 cursor-pointer no-underline"
          >
            <span>Book this flight</span>
            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </a>
        </div>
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
          {/* Reload flight button: icon only, no other text */}
          <button
            type="button"
            onClick={handleRefreshFlights}
            disabled={refreshing || loading}
            className="p-1.5 rounded-md text-ink hover:bg-border/60 transition-colors disabled:opacity-50 cursor-pointer border border-border/80 bg-surface inline-flex items-center justify-center"
            title="Search for live flights via Ignav or Duffel"
            aria-label="Refresh flights"
          >
            <svg
              className={`w-3.5 h-3.5 ${refreshing ? "animate-spin text-teal-600" : ""}`}
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M23 4v6h-6M1 20v-6h6" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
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
            className="inline-flex items-center gap-1 font-semibold text-teal-700 hover:text-teal-800 transition-colors cursor-pointer shrink-0"
          >
            <span>Search Google Flights ↗</span>
          </a>
        )}
      </div>
    </div>
  );
}
