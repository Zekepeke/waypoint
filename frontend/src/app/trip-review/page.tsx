"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Button } from "@/components/ui";

/**
 * Where an ended trip goes (POST /trips/{tripId}/end): its review. A placeholder for now; the review itself (how the
 * trip went, its highlights) comes later. Until then it points back to the trip, kept as it was.
 */
function ReviewContent() {
  const tripId = useSearchParams().get("id") ?? "";
  return (
    <main className="wp-container wp-section">
      <div className="wp-state">
        <h1 className="wp-h2">Trip review</h1>
        <p className="wp-body mt-3" style={{ color: "var(--color-text-secondary)" }}>
          Your trip has ended. Reviewing it is coming soon.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          {tripId && <Button href={`/trip-album?id=${encodeURIComponent(tripId)}`}>Back to the trip</Button>}
          <Button variant="secondary" href="/trips">My Trips</Button>
        </div>
      </div>
    </main>
  );
}

export default function TripReviewPage() {
  return (
    <Suspense fallback={null}>
      <ReviewContent />
    </Suspense>
  );
}
