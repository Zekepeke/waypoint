"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

/**
 * Review page now consolidated into the trip-album page.
 * Redirects callers to /trip-album?id=... where the map, schedule, photos, journal,
 * reviews, wrapped recap, and share options live.
 */
function ReviewRedirect() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");

  useEffect(() => {
    if (tripId) {
      router.replace(`/trip-album?id=${encodeURIComponent(tripId)}`);
    } else {
      router.replace("/trips");
    }
  }, [tripId, router]);

  return (
    <div className="flex min-h-[50vh] items-center justify-center">
      <div className="h-8 w-8 animate-spin rounded-full border-3 border-emerald-500 border-t-transparent" />
    </div>
  );
}

export default function TripReviewPage() {
  return (
    <Suspense fallback={null}>
      <ReviewRedirect />
    </Suspense>
  );
}
