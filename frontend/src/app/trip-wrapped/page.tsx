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
import { getPlaceReviews, getTravelState } from "@/lib/travel";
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!tripId) {
      setError("No trip ID specified.");
      setLoading(false);
      return;
    }

    if (authLoading && !signedIn) return; // who's signed in decides which kept Wrapped is theirs

    let isCancelled = false;

    async function loadData() {
      try {
        setLoading(true);
        setError(null);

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
        const [ws, bm, album, trv, revs, notes, myTrips] = await Promise.all([
          getTripWorkspace(tripId!, token),
          getTripBenchmark(tripId!, token),
          getTripAlbum(tripId!).catch(() => ({ photos: [] as AlbumPhoto[] })),
          getTravelState(tripId!).catch(() => null),
          getPlaceReviews(tripId!).catch(() => null),
          getTripJournal(tripId!).catch(() => ({ entries: [] as JournalEntry[] })),
          token ? listTrips(token).catch(() => [] as TripResponse[]) : Promise.resolve([] as TripResponse[]),
        ]);
        let snapshot = buildWrappedSnapshot({
          workspace: ws,
          benchmark: bm,
          photos: album.photos || [],
          travel: trv,
          reviews: revs,
          journal: notes.entries || [],
          userTrips: myTrips || [],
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
        setError(msg);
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
      <div className="flex min-h-screen items-center justify-center bg-[var(--color-background)] text-[var(--color-text-primary)] p-4 font-sans select-none">
        <div className="flex flex-col items-center gap-3">
          <div className="h-10 w-10 animate-spin rounded-full border-4 border-[var(--color-accent)] border-t-transparent" />
          <p className="text-sm font-semibold tracking-wider uppercase text-[var(--color-text-secondary)]">
            Unwrapping your trip...
          </p>
        </div>
      </div>
    );
  }

  if (error || !wrapped) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-black text-white p-6">
        <div className="max-w-md text-center">
          <div className="text-4xl mb-3">🧭</div>
          <h1 className="text-xl font-bold">Could not load Trip Wrapped</h1>
          <p className="mt-2 text-sm text-white/70">{error || "Trip not found."}</p>
          <div className="mt-6 flex justify-center gap-3">
            <Link
              href={tripId ? `/trip-album?id=${encodeURIComponent(tripId)}` : "/trips"}
              className="rounded-xl bg-white/10 px-4 py-2 text-sm font-medium hover:bg-white/20 transition-colors"
            >
              Back to Trip
            </Link>
            <Link
              href="/trips"
              className="rounded-xl bg-emerald-500 px-4 py-2 text-sm font-bold text-black hover:bg-emerald-400 transition-colors"
            >
              My Trips
            </Link>
          </div>
        </div>
      </div>
    );
  }

  // Trip Wrapped is only accessible once the trip has completed/ended
  const { workspace, benchmark, photos, travel, reviews, journal, userTrips } = wrapped;
  const trip = workspace.trip;
  const isEnded = Boolean(trip.endedAt) || travel?.status === "completed" || trip.status === "completed";

  if (!isEnded) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-black text-white p-6 select-none font-sans">
        <div className="max-w-md w-full text-center rounded-3xl border border-white/10 bg-[#0d0217] p-8 shadow-[0_0_50px_rgba(0,0,0,0.8)] backdrop-blur-2xl">
          <div className="text-5xl mb-4">⏳</div>
          <div className="inline-flex items-center gap-1.5 rounded-full bg-[#ffe869] text-black px-3.5 py-1 text-xs font-black uppercase tracking-wider mb-4 shadow-[2px_2px_0px_rgba(0,0,0,0.8)]">
            Trip in Progress
          </div>
          <h1 className="text-2xl sm:text-3xl font-black text-white tracking-tight">
            Trip Wrapped Unlocks Once Completed
          </h1>
          <p className="mt-3 text-sm text-white/70 leading-relaxed">
            Trip Wrapped recaps your full adventure, travel archetype, standout review highlights, and Spotify-style benchmarks once your trip is completed.
          </p>
          <div className="mt-6 flex flex-col sm:flex-row justify-center gap-2.5">
            <Link
              href={`/trip-album?id=${encodeURIComponent(tripId!)}`}
              className="rounded-full bg-[#1ed760] px-5 py-3 text-xs sm:text-sm font-black text-black uppercase tracking-wider hover:bg-[#1fdf64] transition-all shadow-[0_0_20px_rgba(30,215,96,0.3)] text-center cursor-pointer"
            >
              ← Back to Trip Album
            </Link>
            <Link
              href={`/trip-planning?id=${encodeURIComponent(tripId!)}`}
              className="rounded-full bg-white/10 px-5 py-3 text-xs sm:text-sm font-bold text-white hover:bg-white/20 transition-all text-center border border-white/15 cursor-pointer"
            >
              🗺️ Itinerary Planner
            </Link>
          </div>
        </div>
      </div>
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
        <div className="flex min-h-screen items-center justify-center bg-[var(--color-background)] text-[var(--color-text-primary)]">
          <div className="h-8 w-8 animate-spin rounded-full border-3 border-[var(--color-accent)] border-t-transparent" />
        </div>
      }
    >
      <WrappedContent />
    </Suspense>
  );
}
