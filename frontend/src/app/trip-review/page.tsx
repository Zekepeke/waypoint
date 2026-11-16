"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Button } from "@/components/ui";

/**
 * Where an ended trip goes (POST /trips/{tripId}/end): its post-trip review and Trip Wrapped recap.
 */
function ReviewContent() {
  const tripId = useSearchParams().get("id") ?? "";

  return (
    <main className="wp-container wp-section flex min-h-[75vh] flex-col items-center justify-center">
      <div className="w-full max-w-xl text-center">
        {/* Trip Wrapped Hero Card */}
        <div
          className="relative overflow-hidden rounded-3xl p-8 sm:p-10 text-white shadow-2xl transition-all"
          style={{
            background: "linear-gradient(135deg, #0b0f19 0%, #1a103c 50%, #0a192f 100%)",
            border: "1px solid rgba(255, 255, 255, 0.15)",
            boxShadow: "0 25px 50px -12px rgba(16, 185, 129, 0.25)",
          }}
        >
          {/* Neon Accent Glow */}
          <div className="pointer-events-none absolute -top-12 -right-12 h-44 w-44 rounded-full bg-emerald-500/20 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-12 -left-12 h-44 w-44 rounded-full bg-cyan-500/20 blur-3xl" />

          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-950/50 px-3.5 py-1 text-xs font-bold tracking-widest uppercase text-emerald-300">
            <span>✨</span> Trip Concluded
          </span>

          <h1 className="mt-4 text-3xl sm:text-4xl font-black tracking-tight text-white">
            Your Trip Wrapped is Ready
          </h1>

          <p className="mt-3 text-sm sm:text-base text-white/80 leading-relaxed max-w-md mx-auto">
            Discover how your journey stacked up against travelers worldwide. Relive your pacing,
            top milestones, and badges earned along the way.
          </p>

          <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
            {tripId && (
              <Link
                href={`/trip-wrapped?id=${encodeURIComponent(tripId)}`}
                className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-2xl bg-emerald-400 px-6 py-3.5 text-sm font-black text-black shadow-lg hover:bg-emerald-300 hover:scale-[1.02] active:scale-95 transition-all"
              >
                <span>🎉</span> Launch Trip Wrapped
              </Link>
            )}
            {tripId && (
              <Button
                variant="secondary"
                href={`/trip-album?id=${encodeURIComponent(tripId)}`}
                className="w-full sm:w-auto"
              >
                View Photo Album
              </Button>
            )}
          </div>
        </div>

        {/* Secondary Navigation */}
        <div className="mt-6 flex justify-center gap-4 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          <Link href="/trips" className="hover:underline">
            ← Back to My Trips
          </Link>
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
