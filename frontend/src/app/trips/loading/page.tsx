"use client";

import React, { useState, useEffect, Suspense, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  getTrip,
  generateTripPlan,
  type TripResponse,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import { useAuth } from "@/context/AuthContext";
import Logo from "@/components/Logo";

const TIPS = [
  "Waypoint balances drive times, attraction visit windows, and popular hours.",
  "Deterministic recommendations ensure your schedule follows real-world distances.",
  "You will be able to swap alternative attractions directly from the interactive map.",
  "Weather forecasts and daily pacing are automatically tailored to your dates.",
];

function TripLoadingContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser, loading: authLoading } = useAuth();

  const [trip, setTrip] = useState<TripResponse | null>(() => {
    if (typeof window === "undefined" || !tripId) return null;
    try {
      const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
      if (Array.isArray(stored)) {
        const found = stored.find((t: { id?: string }) => t && t.id === tripId);
        return (found as unknown as TripResponse) || null;
      }
    } catch {
      // Ignore parse error
    }
    return null;
  });
  const [progress, setProgress] = useState<number>(10);
  const [statusMessage, setStatusMessage] = useState<string>(
    "Setting up your trip workspace..."
  );
  const [error, setError] = useState<string | null>(null);
  const [isComplete, setIsComplete] = useState<boolean>(false);
  const [tipIndex, setTipIndex] = useState<number>(0);
  const [retryCount, setRetryCount] = useState<number>(0);

  const isMountedRef = useRef(true);
  const activeRunKeyRef = useRef<string | null>(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // Rotate helpful tips while waiting
  useEffect(() => {
    const tipInterval = setInterval(() => {
      setTipIndex((prev) => (prev + 1) % TIPS.length);
    }, 3500);
    return () => clearInterval(tipInterval);
  }, []);

  // Smoothly increment progress bar while generation is in flight
  useEffect(() => {
    if (isComplete || error) return;

    const timer = setInterval(() => {
      setProgress((prev) => {
        if (prev < 30) {
          setStatusMessage("Connecting routes and travel distances...");
          return prev + 4;
        } else if (prev < 60) {
          setStatusMessage("Finding curated attractions and local places...");
          return prev + 3;
        } else if (prev < 90) {
          setStatusMessage("Generating personalized itinerary recommendations...");
          return prev + 1.5;
        } else if (prev < 96) {
          setStatusMessage("Finalizing daily schedule and weather forecasts...");
          return prev + 0.5;
        }
        return prev;
      });
    }, 250);

    return () => clearInterval(timer);
  }, [isComplete, error]);

  // Redirect automatically to the planning page as soon as generation completes
  useEffect(() => {
    if (!isComplete) return;
    const targetUrl = tripId
      ? `/trip-planning?id=${encodeURIComponent(tripId)}`
      : "/trip-planning";
    const redirectTimer = window.setTimeout(() => {
      router.replace(targetUrl);
    }, 350);
    return () => window.clearTimeout(redirectTimer);
  }, [isComplete, tripId, router]);

  // Load trip metadata & trigger generation once auth state is ready
  useEffect(() => {
    if (authLoading) return;
    if (!tripId) {
      setProgress(100);
      setIsComplete(true);
      return;
    }

    const runKey = `${tripId}:${retryCount}`;
    if (activeRunKeyRef.current === runKey) return;
    activeRunKeyRef.current = runKey;

    async function runGeneration() {
      try {
        let token: string | undefined = undefined;
        try {
          const user = firebaseUser ?? auth.currentUser;
          if (user) {
            token = await user.getIdToken();
          }
        } catch {
          // guest or unauthenticated
        }

        // Fetch official trip from API
        try {
          const tripData = await getTrip(tripId!, token);
          if (isMountedRef.current && tripData) {
            setTrip(tripData);
          }
        } catch {
          // Proceed with draft or stored metadata
        }

        // Generate recommendations on-demand
        await generateTripPlan(tripId!, undefined, token);

        if (!isMountedRef.current) return;

        // Complete progress to 100% and trigger redirect
        setProgress(100);
        setStatusMessage("Itinerary ready! Opening your planner...");
        setIsComplete(true);
        router.replace(`/trip-planning?id=${encodeURIComponent(tripId!)}`);
      } catch (err: unknown) {
        if (!isMountedRef.current) return;
        console.error("Trip plan generation error:", err);

        const errMsg =
          err instanceof Error
            ? err.message
            : typeof err === "object" && err !== null && "message" in err
            ? String((err as { message: unknown }).message)
            : "No drivable route found between these stops. Driving between these locations is not possible.";

        setError(errMsg);
      }
    }

    void runGeneration();
  }, [tripId, authLoading, firebaseUser, retryCount, router]);

  function handleRetry() {
    setError(null);
    setProgress(15);
    setStatusMessage("Retrying recommendation generation...");
    activeRunKeyRef.current = null;
    setRetryCount((prev) => prev + 1);
  }

  const tripDisplayName = trip?.name || "Your New Trip";
  const tripSummary =
    trip?.destinationSummary ||
    trip?.primaryDestination ||
    (trip?.startingCity && trip?.endingCity
      ? `${trip.startingCity} → ${trip.endingCity}`
      : trip?.startingCity || "Waypoint Adventure");

  return (
    <div className="min-h-screen bg-ground font-body text-ink flex flex-col justify-between p-4 sm:p-6 md:p-8">
      {/* Top Header */}
      <header className="max-w-4xl w-full mx-auto flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2 group">
          <Logo />
        </Link>
        <Link
          href="/trips"
          className="text-xs font-semibold text-muted hover:text-ink transition-colors"
        >
          My Trips
        </Link>
      </header>

      {/* Main Loading Card */}
      <main className="max-w-xl w-full mx-auto my-auto py-8">
        <div className="bg-panel border border-border rounded-2xl shadow-xl p-6 sm:p-8 md:p-10 relative overflow-hidden backdrop-blur-sm">
          {/* Subtle decorative background glow */}
          <div className="absolute -top-24 -right-24 w-48 h-48 bg-amber/10 rounded-full blur-3xl pointer-events-none" />
          <div className="absolute -bottom-24 -left-24 w-48 h-48 bg-amber/10 rounded-full blur-3xl pointer-events-none" />

          {error ? (
            /* Error State (e.g. undrivable road trip) */
            <div className="space-y-6 text-center animate-in fade-in zoom-in-95 duration-200">
              <div className="w-16 h-16 rounded-2xl bg-red-500/10 border border-red-500/20 text-red-600 flex items-center justify-center mx-auto shadow-inner">
                <svg
                  className="w-8 h-8"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
                  />
                </svg>
              </div>

              <div>
                <h1 className="font-display text-2xl font-bold text-ink">
                  Could Not Generate Itinerary
                </h1>
                <p className="text-sm text-muted mt-2 max-w-md mx-auto leading-relaxed">
                  {error}
                </p>
              </div>

              <div className="pt-2 flex flex-col sm:flex-row items-center justify-center gap-3">
                <Link
                  href="/trips/create"
                  className="w-full sm:w-auto rounded-xl bg-amber text-white font-semibold px-5 py-2.5 text-xs hover:bg-amber/90 transition-colors shadow-sm"
                >
                  Edit Trip Locations
                </Link>
                <button
                  type="button"
                  onClick={handleRetry}
                  className="w-full sm:w-auto rounded-xl border border-border bg-surface text-ink font-semibold px-5 py-2.5 text-xs hover:bg-surface/80 transition-colors cursor-pointer"
                >
                  Try Again
                </button>
              </div>
            </div>
          ) : (
            /* Active Progress State */
            <div className="space-y-8 text-center">
              {/* Compass Animation */}
              <div className="relative w-20 h-20 mx-auto flex items-center justify-center">
                <div className="absolute inset-0 rounded-full bg-amber/15 animate-ping duration-1000 opacity-60" />
                <div className="relative w-16 h-16 rounded-2xl bg-amber text-white flex items-center justify-center shadow-lg transform transition-transform">
                  <svg
                    className={`w-8 h-8 ${isComplete ? "" : "animate-spin"}`}
                    style={{ animationDuration: "4s" }}
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth="2"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M12 2v2m0 16v2m10-10h-2M4 12H2m15.071-7.071l-1.414 1.414M6.343 17.657l-1.414 1.414m12.728 0l-1.414-1.414M6.343 6.343L4.929 4.929"
                    />
                  </svg>
                </div>
              </div>

              {/* Title & Destination */}
              <div>
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-amber/10 text-amber border border-amber/20 mb-3">
                  {trip?.tripType === "destination" ? "🛫 Destination Trip" : "🚗 Road Trip"}
                  {" · "}
                  {tripSummary}
                </span>
                <h1 className="font-display text-2xl sm:text-3xl font-bold text-ink">
                  {tripDisplayName}
                </h1>
                <p className="text-xs sm:text-sm text-muted mt-2">
                  Building your itinerary with authentic places and deterministic route matching.
                </p>
              </div>

              {/* Progress Bar Container */}
              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between text-xs font-semibold">
                  <span className="flex items-center gap-2 text-ink">
                    <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                    <span>{statusMessage}</span>
                  </span>
                  <span className="text-amber font-mono font-bold">
                    {Math.round(progress)}%
                  </span>
                </div>

                <div className="w-full bg-surface h-3.5 rounded-full overflow-hidden border border-border p-0.5 shadow-inner">
                  <div
                    className="h-full rounded-full bg-amber transition-all duration-300 ease-out shadow-xs"
                    style={{ width: `${Math.min(100, Math.max(5, progress))}%` }}
                  />
                </div>
              </div>

              {/* Informative Tip Carousel */}
              <div className="pt-4 border-t border-border/60">
                <p className="text-[11px] text-muted uppercase tracking-wider font-semibold">
                  Did you know?
                </p>
                <p className="text-xs text-stone-600 dark:text-stone-300 mt-1.5 min-h-[36px] flex items-center justify-center transition-all animate-in fade-in duration-300">
                  {TIPS[tipIndex]}
                </p>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* Footer */}
      <footer className="max-w-4xl w-full mx-auto text-center text-xs text-muted py-4">
        Waypoint · Purdue CS307 Team 10
      </footer>
    </div>
  );
}

export default function TripLoadingPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-ground flex flex-col items-center justify-center text-ink p-6">
          <div className="w-8 h-8 border-4 border-amber border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-sm font-semibold text-muted">
            Preparing your itinerary generator...
          </p>
        </div>
      }
    >
      <TripLoadingContent />
    </Suspense>
  );
}
