"use client";

import React, { useEffect, useState } from "react";
import type { FlightRouteResult, FlightSegment } from "@/lib/api";
import { getFlightRoutePreview, getTripFlightRoute } from "@/lib/api";

export interface FlightDetailsWidgetProps {
  /** Directly supplied flight data if already fetched. */
  flight?: FlightRouteResult | null;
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

export default function FlightDetailsWidget({
  flight,
  tripId,
  originCity,
  destinationCity,
  startDate,
  endDate,
  preferredAirline,
  estimatedCostUsd,
  className = "",
  defaultExpanded = true,
}: FlightDetailsWidgetProps) {
  const [liveFlight, setLiveFlight] = useState<FlightRouteResult | null>(flight ?? null);
  const [loading, setLoading] = useState(false);
  const [isExpanded, setIsExpanded] = useState(defaultExpanded);
  const [fetchAttempted, setFetchAttempted] = useState(false);

  useEffect(() => {
    if (flight) {
      setLiveFlight(flight);
      return;
    }

    let isMounted = true;
    async function fetchFlight() {
      if (!tripId && (!originCity || !destinationCity)) return;
      setLoading(true);
      try {
        let res = null;
        if (tripId) {
          res = await getTripFlightRoute(tripId);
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
        if (isMounted) {
          if (res?.hasFlight && res.flight) {
            setLiveFlight(res.flight);
          }
          setFetchAttempted(true);
        }
      } catch {
        if (isMounted) {
          setFetchAttempted(true);
        }
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    void fetchFlight();
    return () => {
      isMounted = false;
    };
  }, [flight, tripId, originCity, destinationCity, startDate, endDate, preferredAirline]);

  // Loading state
  if (loading && !liveFlight) {
    return (
      <div className={`rounded-lg border border-border bg-panel/70 p-3 text-xs ${className}`}>
        <div className="flex items-center gap-2 text-muted">
          <svg className="w-4 h-4 animate-spin text-amber" viewBox="0 0 24 24" fill="none">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" />
            <path
              className="opacity-75"
              fill="currentColor"
              d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
            />
          </svg>
          <span>Finding live flight route…</span>
        </div>
      </div>
    );
  }

  // 1. Live Flight Route Display
  if (liveFlight) {
    const firstSegment = liveFlight.segments[0];
    const lastSegment = liveFlight.segments[liveFlight.segments.length - 1] ?? firstSegment;
    const depTime = formatFlightTime(firstSegment?.departingAt);
    const depDate = formatFlightDate(firstSegment?.departingAt);
    const arrTime = formatFlightTime(lastSegment?.arrivingAt);
    const arrDate = formatFlightDate(lastSegment?.arrivingAt);

    return (
      <div
        className={`rounded-xl border border-teal-500/20 bg-gradient-to-br from-teal-500/5 via-surface to-panel p-3.5 shadow-sm transition-all ${className}`}
        aria-label="Flight Details"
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
                  {liveFlight.airline || "Flight"}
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

        {/* Airport-to-Airport Visual & Timings */}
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

        {/* Expanded Segment & Airport Details */}
        {isExpanded && (
          <div className="mt-3 pt-2.5 border-t border-border/50 space-y-2 text-xs">
            {liveFlight.segments.length > 1 && (
              <div className="space-y-1.5">
                <span className="text-[10px] uppercase font-bold tracking-wider text-muted">
                  Flight Segments
                </span>
                {liveFlight.segments.map((seg, idx) => (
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

            {/* Fare and Duffel Live Source Indicator */}
            <div className="flex items-center justify-between text-[10px] pt-1 text-muted">
              <span className="inline-flex items-center gap-1 text-teal-700 font-medium">
                <span className="w-1.5 h-1.5 rounded-full bg-teal-500 animate-pulse" />
                Live Duffel Route
              </span>
              {(liveFlight.priceFormatted || liveFlight.priceUsd) && (
                <span className="font-semibold text-ink">
                  Fare: {liveFlight.priceFormatted || `$${Math.round(liveFlight.priceUsd ?? 0)}`}
                </span>
              )}
            </div>
          </div>
        )}
      </div>
    );
  }

  // 2. Fallback Route Display (when Duffel is offline or route cannot be looked up)
  const hasRouteInfo = originCity && destinationCity;
  if (!hasRouteInfo && !estimatedCostUsd) {
    return null;
  }

  return (
    <div
      className={`rounded-xl border border-border/80 bg-surface/40 p-3 text-xs ${className}`}
      aria-label="Flight Route Estimate"
    >
      <div className="flex items-center justify-between gap-2">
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
            <span className="block text-[10px] text-muted">Estimated flight path</span>
          </div>
        </div>

        {estimatedCostUsd != null && (
          <span className="text-xs font-semibold text-ink tabular-nums">
            ~${Math.round(estimatedCostUsd)}
          </span>
        )}
      </div>

      {fetchAttempted && (
        <p className="mt-2 text-[10px] text-muted leading-snug border-t border-border/40 pt-1.5">
          Live airport flight schedules unavailable for this pair; estimated great-circle route is shown on the map.
        </p>
      )}
    </div>
  );
}
