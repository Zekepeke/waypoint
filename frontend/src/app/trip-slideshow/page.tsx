"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import TripSlideshow from "@/components/slideshow/TripSlideshow";
import { useAuth } from "@/context/AuthContext";
import { ApiError, getTripAlbum, getTripWorkspace, type AlbumPhoto, type TripWorkspace } from "@/lib/api";

/** A trip's photo slideshow, opened beside its Trip Wrapped: its album's photos, day by day, place by place. */
function SlideshowContent() {
  const tripId = useSearchParams().get("id");
  const router = useRouter();
  const { firebaseUser } = useAuth();
  const uid = firebaseUser?.uid ?? null;
  const [data, setData] = useState<{ workspace: TripWorkspace; photos: AlbumPhoto[] } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const error = tripId ? loadError : "No trip given.";

  useEffect(() => {
    if (!tripId || !uid) return;
    let live = true;
    Promise.all([getTripWorkspace(tripId), getTripAlbum(tripId)])
      .then(([workspace, album]) => live && setData({ workspace, photos: album.photos }))
      .catch((err: unknown) => {
        if (!live) return;
        setLoadError(err instanceof ApiError && err.status === 403
          ? "Only the people on this trip can see its photos."
          : "We couldn't load the trip's photos. Try again in a moment.");
      });
    return () => {
      live = false;
    };
  }, [tripId, uid]);

  const back = tripId ? `/trip-album?id=${encodeURIComponent(tripId)}` : "/trips";
  if (error) {
    return (
      <main className="wp-container wp-section">
        <div className="wp-state max-w-lg mx-auto">
          <span className="wp-eyebrow">Photo slideshow</span>
          <p className="wp-body mt-2">{error}</p>
          <Link href={back} className="wp-button wp-button--secondary mt-6">Back to the trip</Link>
        </div>
      </main>
    );
  }
  if (!data || !tripId) {
    return (
      <main className="wp-container wp-section flex justify-center" aria-busy="true">
        <span className="wp-spinner text-(--color-accent)" aria-hidden="true" />
      </main>
    );
  }
  return (
    <TripSlideshow tripId={tripId} trip={data.workspace.trip} plan={data.workspace.plan} photos={data.photos}
      myUid={uid} onClose={() => router.push(back)} />
  );
}

export default function TripSlideshowPage() {
  return (
    <Suspense fallback={null}>
      <SlideshowContent />
    </Suspense>
  );
}
