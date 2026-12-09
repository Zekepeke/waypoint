"use client";

import React, { useState } from "react";

import { getFlightBookingLink, type FlightRouteResult } from "@/lib/api";

const BOOK_CLASS =
  "inline-flex max-w-[12rem] items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber hover:bg-(--color-accent-hover) text-white shadow-xs transition-colors cursor-pointer no-underline disabled:cursor-wait disabled:opacity-80";

export const FALLBACK_NOTE = "Opening Google Flights";
export const PARTIAL_NOTE = "Books outbound flight only";

/** A Google Flights search from the flight's first airport to its last, on its day when known. */
export function googleFlightsUrl(flight: FlightRouteResult, startDate?: string | null): string {
  const day = flight.segments?.[0]?.departingAt?.slice(0, 10) || startDate;
  const q = `Flights to ${flight.destinationAirport.iata} from ${flight.originAirport.iata}${day ? ` on ${day}` : ""}`;
  return `https://www.google.com/travel/flights?q=${encodeURIComponent(q)}`;
}

/** What the blank tab says while the link is looked up (it opens on the tap, before the answer is back). */
function showWaiting(win: Window): void {
  try {
    win.document.title = "Opening booking…";
    win.document.body.style.cssText = "font: 15px system-ui, sans-serif; color: #555; padding: 24px;";
    win.document.body.textContent = "Finding where to book this flight…";
  } catch {
    // Nothing to show: the tab still goes to the link.
  }
}

function ExternalIcon() {
  return (
    <svg className="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * Book for one of a trip's flights. Tapping it asks the backend for a direct airline (or agency) link and opens it;
 * when none is found it opens a Google Flights search for the route and says so. The new tab is opened in the tap
 * itself and pointed at the link once it's back: Safari on iOS blocks a tab opened after an await.
 *
 * Without a trip (or for a flight Waypoint estimated) there is nothing to look up: it's a plain Google Flights link.
 */
export default function BookFlightButton({
  tripId,
  flight,
  startDate,
}: {
  tripId?: string | null;
  flight: FlightRouteResult;
  startDate?: string | null;
}) {
  const [loading, setLoading] = useState(false);
  const [provider, setProvider] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const searchUrl = googleFlightsUrl(flight, startDate);

  if (!tripId || !flight.id || flight.estimated) {
    return (
      <a href={searchUrl} target="_blank" rel="noopener noreferrer" className={BOOK_CLASS}>
        <span>Book</span>
        <ExternalIcon />
      </a>
    );
  }

  const book = async () => {
    if (loading || !flight.id) return;
    // Opened now, in the tap; without "noopener", which would leave no handle to send it on with.
    const win = window.open("about:blank", "_blank");
    if (win) {
      win.opener = null; // the booking site gets no handle back to Waypoint
      showWaiting(win);
    }
    const go = (url: string) => {
      if (win && !win.closed) win.location.href = url;
      else window.location.assign(url); // the tab was blocked or closed: go there from here instead
    };
    setLoading(true);
    setNote(null);
    try {
      const link = await getFlightBookingLink(tripId, flight.id);
      go(link.url);
      setProvider(link.fallback ? null : link.provider ?? null);
      setNote(link.fallback ? FALLBACK_NOTE : link.partial ? PARTIAL_NOTE : null);
    } catch {
      go(searchUrl); // never leave the tab blank
      setNote(FALLBACK_NOTE);
    } finally {
      setLoading(false);
    }
  };

  const label = loading ? "Opening…" : provider ? `Book on ${provider}` : "Book";
  return (
    <span className="inline-flex flex-col items-end gap-0.5">
      <button
        type="button"
        onClick={() => void book()}
        disabled={loading}
        aria-busy={loading}
        title={provider ? `Book on ${provider}` : "Book this flight"}
        className={BOOK_CLASS}
      >
        {loading && (
          <span
            className="w-3 h-3 shrink-0 rounded-full border-2 border-white/40 border-t-white animate-spin"
            aria-hidden="true"
          />
        )}
        <span className="truncate">{label}</span>
        {!loading && <ExternalIcon />}
      </button>
      {note && (
        <span role="status" className="text-[10px] font-medium text-muted">
          {note}
        </span>
      )}
    </span>
  );
}
