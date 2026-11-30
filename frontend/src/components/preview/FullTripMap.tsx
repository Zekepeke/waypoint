"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState } from "react";

import type { TripLocation } from "@/components/planning/types";
import AddActivityPhoto from "@/components/trip/AddActivityPhoto";
import { DirectionsButtons } from "@/components/trip/DirectionsMenu";
import WriteAboutButton from "@/components/trip/WriteAboutButton";
import LogExpenseButton from "@/components/budget/LogExpenseButton";
import { expensesAt, type Expense } from "@/lib/budget";
import MapPlaceCard from "@/components/trip/MapPlaceCard";
import { getTripRoute, type AlbumPhoto, type JournalEntry, type TripPlanResponse, type TripResponse, type TripRouteResult } from "@/lib/api";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";
import { entriesForLocation, photosForLocation } from "@/lib/albumPhoto";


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
  /** The day it opens on (null: all of them). */
  initialDay?: number | null;
  /** A picked place's card offers directions to it (a finished trip, used on the trip). */
  withDirections?: boolean;
  /** Uploaded album photos to preview on pins and cards. */
  photos?: AlbumPhoto[];
  /** Journal entries to show as notebook paper pages on pins and cards. */
  journal?: JournalEntry[];
  /** Open a photo full-size. */
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  /** Open a journal entry in full notebook spread. */
  onOpenJournal?: (entry: JournalEntry) => void;
  /** A picked place's card offers to add photos of it to the album (a finished trip), handed back here. */
  onPhotoAdded?: (photo: AlbumPhoto) => void;
  /** A picked place's card offers to write a journal entry about it (a finished trip). */
  onWriteAbout?: (place: TripLocation) => void;
  /** The group's expenses, shown on each place's card, and logging one from it (Story S3-6). */
  expenses?: Expense[];
  onLogExpense?: (place: TripLocation) => void;
  onOpenExpense?: (expense: Expense) => void;
}

/**
 * The trip preview's map, in a pop-up over the page: every place on the trip as the planner draws it (numbered pins, a road trip's
 * route), to pan and zoom around, one day at a time or all of them. Picking a pin says what it is. Closes on Escape,
 * the close button, or the Back to the trip button.
 */
export default function FullTripMap({
  trip,
  plan,
  route,
  onClose,
  initialDay = null,
  withDirections = false,
  photos,
  journal,
  onOpenPhoto,
  onOpenJournal,
  onPhotoAdded,
  onWriteAbout,
  expenses,
  onLogExpense,
  onOpenExpense,
}: FullTripMapProps) {
  const [day, setDay] = useState<number | null>(initialDay);
  const [picked, setPicked] = useState<TripLocation | null>(null);
  // A road trip's whole route, for "All days": the preview's own, else asked for once the map opens (a preview made
  // before its route was kept). Without it the map would route through every pin at once, which is more stops than
  // the routing services take, and draw a dotted guess.
  const needsRoute = trip.tripType === "road_trip" && !(route?.points?.length);
  const [fetched, setFetched] = useState<{ points: TripRouteResult["points"]; distance?: string; duration?: string } | null>(null);
  const [routeLookup, setRouteLookup] = useState<"idle" | "loading" | "done">(needsRoute ? "loading" : "idle");
  useEffect(() => {
    if (!needsRoute) return;
    let live = true;
    getTripRoute(trip.id)
      .then((r) => {
        if (live && r?.points?.length) setFetched({ points: r.points, distance: r.distanceText, duration: r.durationText });
      })
      .catch(() => {}) // drawn without it, as the planner does when its route can't be had
      .finally(() => live && setRouteLookup("done"));
    return () => {
      live = false;
    };
  }, [needsRoute, trip.id]);
  const routePoints = route?.points?.length ? route.points : fetched?.points ?? null;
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
    // A pop-up over the preview: the page dims behind it, and clicking there closes it.
    <div className="tp-fullmap-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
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
          albumPhotos={photos}
          journalEntries={journal}
          onOpenPhoto={onOpenPhoto}
          onOpenJournal={onOpenJournal}
          tripType={trip.tripType}
          routePoints={routePoints}
          routePending={routeLookup === "loading"}
          routeDistance={route?.distanceText ?? fetched?.distance}
          routeDuration={route?.durationText ?? fetched?.duration}
          startCityName={trip.startingCity}
          destinationCityName={trip.primaryDestination}
        />
        {shown && (
          <MapPlaceCard
            place={shown}
            tripId={trip.id}
            photos={photosForLocation(photos, shown)}
            journalEntries={entriesForLocation(journal, shown)}
            onOpenPhoto={onOpenPhoto}
            onOpenJournal={onOpenJournal}
            expenses={expensesAt(expenses, shown)}
            onOpenExpense={onOpenExpense}
            onClose={() => setPicked(null)}
            actions={withDirections ? <DirectionsButtons place={shown} /> : undefined}
            photoAction={onPhotoAdded || onWriteAbout || onLogExpense ? (
              <>
                {onPhotoAdded && <AddActivityPhoto key={shown.id} tripId={trip.id} place={shown} onAdded={onPhotoAdded} />}
                {onWriteAbout && <WriteAboutButton place={shown} onWrite={onWriteAbout} />}
                {onLogExpense && <LogExpenseButton place={shown} onLog={onLogExpense} />}
              </>
            ) : undefined} />
        )}
      </div>
    </div>
    </div>
  );
}
