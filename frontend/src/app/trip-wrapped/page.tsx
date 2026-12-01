"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import TripWrappedStory from "@/components/wrapped/TripWrappedStory";
import { useAuth } from "@/context/AuthContext";
import {
  getTripAlbum,
  getTripBenchmark,
  getTripJournal,
  getTripWorkspace,
  listTrips,
  type AlbumPhoto,
  type JournalEntry,
  type TripResponse,
  type TripWorkspace,
  type TripWrappedBenchmark,
} from "@/lib/api";
import { getPlaceReviews, getTravelState, type PlaceReviews, type TravelState } from "@/lib/travel";

function WrappedContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser } = useAuth();

  const [workspace, setWorkspace] = useState<TripWorkspace | null>(null);
  const [benchmark, setBenchmark] = useState<TripWrappedBenchmark | null>(null);
  const [photos, setPhotos] = useState<AlbumPhoto[]>([]);
  const [travel, setTravel] = useState<TravelState | null>(null);
  const [reviews, setReviews] = useState<PlaceReviews | null>(null);
  const [journal, setJournal] = useState<JournalEntry[]>([]);
  const [userTrips, setUserTrips] = useState<TripResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!tripId) {
      setError("No trip ID specified.");
      setLoading(false);
      return;
    }

    let isCancelled = false;

    async function loadData() {
      try {
        setLoading(true);
        setError(null);

        const token = firebaseUser ? await firebaseUser.getIdToken() : undefined;

        // Fetch workspace, benchmark, album, travel state, place reviews, and user trips concurrently
        const [ws, bm, album, trv, revs, notes, myTrips] = await Promise.all([
          getTripWorkspace(tripId!, token),
          getTripBenchmark(tripId!, token),
          getTripAlbum(tripId!).catch(() => ({ photos: [] })),
          getTravelState(tripId!).catch(() => null),
          getPlaceReviews(tripId!).catch(() => null),
          getTripJournal(tripId!).catch(() => ({ entries: [] as JournalEntry[] })),
          token ? listTrips(token).catch(() => []) : Promise.resolve([]),
        ]);

        if (isCancelled) return;
        setWorkspace(ws);
        setBenchmark(bm);
        setPhotos(album.photos || []);
        setTravel(trv);
        setReviews(revs);
        setJournal(notes.entries || []);
        setUserTrips(myTrips || []);
      } catch (err: unknown) {
        if (isCancelled) return;
        const msg = err instanceof Error ? err.message : "Failed to load Trip Wrapped.";
        setError(msg);
      } finally {
        if (!isCancelled) setLoading(false);
      }
    }

    loadData();

    return () => {
      isCancelled = true;
    };
  }, [tripId, firebaseUser]);

  if (loading) {
    return (
      <main className="wp-container wp-section flex justify-center" aria-busy="true">
        <p className="wp-label flex items-center gap-3 text-muted">
          <span className="wp-spinner text-(--color-accent)" aria-hidden="true" />
          Unwrapping your trip…
        </p>
      </main>
    );
  }

  if (error || !workspace || !benchmark) {
    return (
      <main className="wp-container wp-section">
        <div className="wp-state max-w-lg mx-auto">
          <span className="wp-eyebrow">Trip Wrapped</span>
          <h1 className="wp-h3 mt-2">Could not load Trip Wrapped</h1>
          <p className="wp-body-sm mt-2 text-muted">{error || "Trip not found."}</p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Link href={tripId ? `/trip-album?id=${encodeURIComponent(tripId)}` : "/trips"}
              className="wp-button wp-button--secondary">
              Back to Trip
            </Link>
            <Link href="/trips" className="wp-button wp-button--primary">My Trips</Link>
          </div>
        </div>
      </main>
    );
  }

  // Trip Wrapped is only accessible once the trip has completed/ended
  const trip = workspace.trip;
  const isEnded = Boolean(trip.endedAt) || travel?.status === "completed" || trip.status === "completed";

  if (!isEnded) {
    return (
      <main className="wp-container wp-section">
        <div className="wp-state max-w-lg mx-auto">
          <span className="wp-tag">Trip in Progress</span>
          <h1 className="wp-h3 mt-4">Trip Wrapped Unlocks Once Completed</h1>
          <p className="wp-body-sm mt-3 text-muted">
            Trip Wrapped recaps your whole trip, your travel archetype, the standout reviews and how it compares with
            your other trips, once the trip is completed.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Link href={`/trip-album?id=${encodeURIComponent(tripId!)}`} className="wp-button wp-button--primary">
              ← Back to Trip Album
            </Link>
            <Link href={`/trip-planning?id=${encodeURIComponent(tripId!)}`} className="wp-button wp-button--secondary">
              Itinerary Planner
            </Link>
          </div>
        </div>
      </main>
    );
  }

  return (
    <TripWrappedStory
      workspace={workspace}
      benchmark={benchmark}
      photos={photos}
      travel={travel}
      reviews={reviews}
      journal={journal}
      userTrips={userTrips}
      currentUserId={firebaseUser?.uid}
      currentUsername={firebaseUser?.displayName ?? undefined}
      onClose={() => router.push(`/trip-album?id=${encodeURIComponent(tripId!)}`)}
    />
  );
}

export default function TripWrappedPage() {
  return (
    <Suspense
      fallback={
        <main className="wp-container wp-section flex justify-center" aria-busy="true">
          <span className="wp-spinner text-(--color-accent)" aria-hidden="true" />
        </main>
      }
    >
      <WrappedContent />
    </Suspense>
  );
}
