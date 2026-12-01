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
    <main className="wp-container wp-section flex justify-center" aria-busy="true">
      <span className="wp-spinner text-(--color-accent)" aria-hidden="true" />
    </main>
  );
}

export default function TripReviewPage() {
  return (
    <Suspense fallback={null}>
      <ReviewRedirect />
    </Suspense>
  );
}
