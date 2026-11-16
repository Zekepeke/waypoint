"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import TripWrappedStory from "@/components/wrapped/TripWrappedStory";
import { useAuth } from "@/context/AuthContext";
import {
  getTripAlbum,
  getTripBenchmark,
  getTripWorkspace,
  type AlbumPhoto,
  type TripWorkspace,
  type TripWrappedBenchmark,
} from "@/lib/api";

function WrappedContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser } = useAuth();

  const [workspace, setWorkspace] = useState<TripWorkspace | null>(null);
  const [benchmark, setBenchmark] = useState<TripWrappedBenchmark | null>(null);
  const [photos, setPhotos] = useState<AlbumPhoto[]>([]);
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

        // Fetch workspace and benchmark concurrently
        const [ws, bm, album] = await Promise.all([
          getTripWorkspace(tripId!, token),
          getTripBenchmark(tripId!, token),
          getTripAlbum(tripId!).catch(() => ({ photos: [] })),
        ]);

        if (isCancelled) return;
        setWorkspace(ws);
        setBenchmark(bm);
        setPhotos(album.photos || []);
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
      <div className="flex min-h-screen items-center justify-center bg-black text-white p-4">
        <div className="flex flex-col items-center gap-3">
          <div className="h-10 w-10 animate-spin rounded-full border-4 border-emerald-500 border-t-transparent" />
          <p className="text-sm font-semibold tracking-wider uppercase text-emerald-400">
            Unwrapping your trip...
          </p>
        </div>
      </div>
    );
  }

  if (error || !workspace || !benchmark) {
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

  return (
    <TripWrappedStory
      workspace={workspace}
      benchmark={benchmark}
      photos={photos}
      onClose={() => router.push(`/trip-album?id=${encodeURIComponent(tripId!)}`)}
    />
  );
}

export default function TripWrappedPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-black text-white">
          <div className="h-8 w-8 animate-spin rounded-full border-3 border-emerald-500 border-t-transparent" />
        </div>
      }
    >
      <WrappedContent />
    </Suspense>
  );
}
