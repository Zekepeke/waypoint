"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import TripWrappedStory from "@/components/wrapped/TripWrappedStory";
import { useAuth } from "@/context/AuthContext";
import {
  getTripAlbum,
  getTripBenchmark,
  getTripJournal,
  getTripWorkspace,
  getTripWrapped,
  listTrips,
  saveTripWrapped,
  type AlbumPhoto,
  type JournalEntry,
  type TripResponse,
} from "@/lib/api";
import { getGroupBudget } from "@/lib/budget";
import { getPlaceReviews, getTravelState, getTripReviews } from "@/lib/travel";
import { buildWrappedSnapshot, usableSnapshot, type WrappedSnapshot } from "@/components/wrapped/wrappedSnapshot";

function WrappedContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser, loading: authLoading } = useAuth();
  // Loaded once per signed-in traveler: a new user object for the same person doesn't make it again.
  const signedIn = Boolean(firebaseUser);
  const uid = firebaseUser?.uid;
  const userRef = useRef(firebaseUser);
  useEffect(() => {
    userRef.current = firebaseUser;
  }, [firebaseUser]);

  const [wrapped, setWrapped] = useState<WrappedSnapshot | null>(null);
  const [loading, setLoading] = useState(Boolean(tripId));
  const [loadError, setLoadError] = useState<string | null>(null);
  const error = tripId ? loadError : "No trip ID specified.";

  useEffect(() => {
    if (!tripId) return;

    if (authLoading && !signedIn) return; // who's signed in decides which kept Wrapped is theirs

    let isCancelled = false;

    async function loadData() {
      try {
        setLoading(true);
        setLoadError(null);

        // A Wrapped is made once: the first open after the trip keeps what it was made from, and every later open
        // shows that same one.
        const user = userRef.current;
        const kept = user
          ? await getTripWrapped<WrappedSnapshot>(tripId!).catch(() => null)
          : null;
        const keptSnapshot = usableSnapshot(kept?.snapshot);
        if (keptSnapshot) {
          if (!isCancelled) setWrapped(keptSnapshot);
          return;
        }

        const token = user ? await user.getIdToken() : undefined;
        const [ws, bm, album, trv, revs, notes, myTrips, budget, ratings] = await Promise.all([
          getTripWorkspace(tripId!, token),
          getTripBenchmark(tripId!, token),
          getTripAlbum(tripId!).catch(() => ({ photos: [] as AlbumPhoto[] })),
          getTravelState(tripId!).catch(() => null),
          getPlaceReviews(tripId!).catch(() => null),
          getTripJournal(tripId!).catch(() => ({ entries: [] as JournalEntry[] })),
          token ? listTrips(token).catch(() => [] as TripResponse[]) : Promise.resolve([] as TripResponse[]),
          user ? getGroupBudget(tripId!).catch(() => null) : Promise.resolve(null),
          user ? getTripReviews(tripId!).catch(() => null) : Promise.resolve(null),
        ]);
        let snapshot = buildWrappedSnapshot({
          workspace: ws,
          benchmark: bm,
          photos: album.photos || [],
          travel: trv,
          reviews: revs,
          journal: notes.entries || [],
          userTrips: myTrips || [],
          budget,
          tripReviews: ratings,
        });

        // Keep it once the trip has ended (another tab may have kept one first: then that one is shown). When it
        // can't be kept, this open still shows it.
        const trip = ws.trip;
        const ended = Boolean(trip.endedAt) || trv?.status === "completed" || trip.status === "completed";
        if (ended && user && !kept?.snapshot) {
          const saved = await saveTripWrapped(tripId!, snapshot).catch(() => null);
          snapshot = usableSnapshot(saved?.snapshot) ?? snapshot;
        }
        if (!isCancelled) setWrapped(snapshot);
      } catch (err: unknown) {
        if (isCancelled) return;
        const msg = err instanceof Error ? err.message : "Failed to load Trip Wrapped.";
        setLoadError(msg);
      } finally {
        if (!isCancelled) setLoading(false);
      }
    }

    loadData();

    return () => {
      isCancelled = true;
    };
  }, [tripId, signedIn, uid, authLoading]);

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

  if (error || !wrapped) {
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
  const { workspace, benchmark, photos, travel, reviews, journal, userTrips, spending, tripReviews } = wrapped;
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
      spending={spending ?? null}
      tripReviews={tripReviews ?? null}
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
