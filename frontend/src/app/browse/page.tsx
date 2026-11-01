"use client";

import { useEffect, useState } from "react";

import { Button, Card, Input } from "@/components/ui";
import { listBrowseTrips, type BrowseTrip } from "@/lib/api";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { routes } from "@/lib/routes";

/** Whole days from start to end, both included ("2026-06-01" to "2026-06-03" is 3). */
function tripDays(startDate: string, endDate: string): number {
  const ms = Date.parse(endDate) - Date.parse(startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}

const pinIcon = (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
    <path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" />
    <circle cx="12" cy="9.5" r="2.5" />
  </svg>
);

/** Whether a trip matches every word of a search: in its name, destination, creator, pace, style or type. */
function matchesSearch(trip: BrowseTrip, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const haystack = [
    trip.name,
    trip.destinationSummary,
    trip.ownerUsername ? `@${trip.ownerUsername}` : "",
    trip.pace,
    ...trip.styles,
    trip.tripType === "road_trip" ? "road trip" : "destination",
  ]
    .join(" ")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}

/** Browse Trips: trips other travelers made public and chose to list. Open to everyone, signed in or not. */
export default function BrowseTripsPage() {
  const [trips, setTrips] = useState<BrowseTrip[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const shownTrips = trips?.filter((trip) => matchesSearch(trip, query)) ?? null;

  useEffect(() => {
    let cancelled = false;
    listBrowseTrips()
      .then((result) => {
        if (!cancelled) setTrips(result);
      })
      .catch((err: unknown) => {
        console.error("Failed to load Browse Trips:", err);
        if (!cancelled) setError("We couldn't load trips right now. Check your connection and try again.");
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  function retry() {
    setError(null);
    setTrips(null);
    setAttempt((n) => n + 1);
  }

  return (
    <main className="wp-container wp-section">
      <div className="mb-8">
        <h1 className="wp-h2">Browse Trips</h1>
        <p className="wp-body-sm mt-2" style={{ color: "var(--color-text-secondary)" }}>
          Itineraries other travelers made public and shared. Open one to see the full plan.
        </p>
        <div className="mt-6 max-w-xl">
          <Input
            type="search"
            aria-label="Search trips"
            placeholder="Search by destination, trip name, creator, or style"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            disabled={!trips || trips.length === 0}
          />
        </div>
      </div>

      {error ? (
        <div className="wp-state" role="alert">
          <p className="wp-body">{error}</p>
          <div className="mt-6">
            <Button variant="secondary" onClick={retry}>Retry</Button>
          </div>
        </div>
      ) : trips === null || shownTrips === null ? (
        <div className="wp-card-grid" aria-busy="true">
          {[1, 2, 3].map((n) => (
            <Card key={n}>
              <div className="wp-skeleton" style={{ height: "12.5rem", borderRadius: 0 }} />
              <Card.Body className="space-y-3">
                <div className="wp-skeleton" style={{ height: "1.25rem", width: "66%" }} />
                <div className="wp-skeleton" style={{ height: "1rem", width: "50%" }} />
                <div className="wp-skeleton" style={{ height: "2.25rem", marginTop: "1.5rem" }} />
              </Card.Body>
            </Card>
          ))}
        </div>
      ) : trips.length === 0 ? (
        <div className="wp-state">
          <p className="wp-h4">No shared trips yet</p>
          <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
            Make one of your trips public from its Share menu and list it here for other travelers to find.
          </p>
          <div className="mt-6">
            <Button href={routes.createTrip}>Plan a trip →</Button>
          </div>
        </div>
      ) : shownTrips.length === 0 ? (
        <div className="wp-state">
          <p className="wp-h4">No trips match &ldquo;{query.trim()}&rdquo;</p>
          <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
            Try a city, country, or trip style instead.
          </p>
          <div className="mt-6">
            <Button variant="secondary" onClick={() => setQuery("")}>Clear search</Button>
          </div>
        </div>
      ) : (
        <div className="wp-card-grid">
          {shownTrips.map((trip) => {
            const href = `/trip-planning?id=${encodeURIComponent(trip.id)}`;
            const days = tripDays(trip.startDate, trip.endDate);
            return (
              <Card key={trip.id} href={href} aria-label={`Open ${trip.name}`} className="flex flex-col">
                <Card.Image>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={trip.imageUrl || getDefaultTripPhoto(trip.destinationSummary).url}
                    alt=""
                    loading="lazy"
                  />
                  {trip.imageCredit && (
                    <span className="wp-card-chip wp-card-chip--end wp-card-credit">{trip.imageCredit}</span>
                  )}
                  <div className="wp-card-badges">
                    <span className="wp-badge">{trip.tripType === "road_trip" ? "ROAD TRIP" : "DESTINATION"}</span>
                  </div>
                </Card.Image>
                <Card.Body className="flex flex-col flex-1">
                  <h3 className="wp-h4">{trip.name}</h3>
                  <div className="wp-meta flex items-center gap-1.5 mt-2">
                    {pinIcon}
                    <span className="truncate">{trip.destinationSummary}</span>
                    <span aria-hidden="true">·</span>
                    <span className="shrink-0">{days} {days === 1 ? "day" : "days"}</span>
                  </div>
                  {trip.ownerUsername && (
                    <p className="wp-caption mt-2 font-medium" style={{ color: "var(--color-accent)" }}>
                      Created by @{trip.ownerUsername}
                    </p>
                  )}
                  <p className="wp-body-sm mt-3 capitalize" style={{ color: "var(--color-text-secondary)" }}>
                    {[`${trip.pace} pace`, ...trip.styles.slice(0, 3)].join(" · ")}
                  </p>
                  <div className="mt-auto pt-6">
                    <span className="wp-button wp-button--secondary wp-button--sm w-full">View itinerary</span>
                  </div>
                </Card.Body>
              </Card>
            );
          })}
        </div>
      )}
    </main>
  );
}
