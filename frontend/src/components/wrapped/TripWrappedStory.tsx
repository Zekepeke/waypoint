"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { albumImage } from "@/lib/albumPhoto";
import type { AlbumPhoto, TripWorkspace, TripWrappedBenchmark } from "@/lib/api";

const SLIDE_DURATION_MS = 6500;

interface TripWrappedStoryProps {
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos?: AlbumPhoto[];
  onClose?: () => void;
}

export default function TripWrappedStory({
  workspace,
  benchmark,
  photos = [],
  onClose,
}: TripWrappedStoryProps) {
  const router = useRouter();
  const trip = workspace.trip;
  const plan = workspace.plan;

  const [activeSlide, setActiveSlide] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const [progress, setProgress] = useState(0);
  const [copied, setCopied] = useState(false);

  // Parse key stats
  const daysCount = Math.max(
    1,
    Math.round(
      (new Date(trip.endDate).getTime() - new Date(trip.startDate).getTime()) /
        (1000 * 60 * 60 * 24)
    ) + 1
  );

  const budgetUsd = trip.preferences?.budget ?? plan?.budget?.totalUsd ?? 0;
  const totalStops = (plan?.stops?.length ?? trip.stops?.length) || 0;
  const stopsPerDay = (totalStops / daysCount).toFixed(1);

  const distanceKm =
    workspace.route?.distanceMeters != null
      ? Math.round(workspace.route.distanceMeters / 1000)
      : null;

  const lengthBench = benchmark.benchmarks["length"];
  const costBench = benchmark.benchmarks["cost"];
  const activityBench = benchmark.benchmarks["activities"];
  const distanceBench = benchmark.benchmarks["distance"];
  const photoBench = benchmark.benchmarks["photos"];
  const journalBench = benchmark.benchmarks["journal"];

  const superlatives = benchmark.superlatives.length > 0
    ? benchmark.superlatives
    : ["The Modern Nomad"];

  const totalSlides = 6;

  // Auto-advance timer
  useEffect(() => {
    if (isPaused) return;

    const interval = 50;
    const step = (interval / SLIDE_DURATION_MS) * 100;

    const timer = setInterval(() => {
      setProgress((prev) => {
        if (prev >= 100) {
          if (activeSlide < totalSlides - 1) {
            setActiveSlide((s) => s + 1);
            return 0;
          } else {
            return 100;
          }
        }
        return prev + step;
      });
    }, interval);

    return () => clearInterval(timer);
  }, [activeSlide, isPaused, totalSlides]);

  const goToSlide = useCallback((index: number) => {
    setActiveSlide(Math.max(0, Math.min(index, totalSlides - 1)));
    setProgress(0);
  }, [totalSlides]);

  const nextSlide = useCallback(() => {
    if (activeSlide < totalSlides - 1) {
      goToSlide(activeSlide + 1);
    }
  }, [activeSlide, goToSlide, totalSlides]);

  const prevSlide = useCallback(() => {
    if (activeSlide > 0) {
      goToSlide(activeSlide - 1);
    } else {
      setProgress(0);
    }
  }, [activeSlide, goToSlide]);

  // Keyboard navigation
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "ArrowRight") nextSlide();
      else if (e.key === "ArrowLeft") prevSlide();
      else if (e.key === " ") setIsPaused((p) => !p);
      else if (e.key === "Escape") {
        if (onClose) onClose();
        else router.push(`/trip-album?id=${encodeURIComponent(trip.id)}`);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [nextSlide, prevSlide, onClose, router, trip.id]);

  const handleShare = async () => {
    const url = window.location.href;
    if (navigator.share) {
      try {
        await navigator.share({
          title: `${trip.name} • Waypoint Wrapped`,
          text: `Check out our Trip Wrapped for ${trip.name} on Waypoint!`,
          url,
        });
        return;
      } catch {
        // Fall back to copy
      }
    }
    await navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  // Background gradient per slide
  const slideThemes = [
    // 0: Intro (Deep indigo & cyan aurora)
    "from-[#0b0f19] via-[#1a103c] to-[#0a192f]",
    // 1: Length & Road (Teal & emerald neon)
    "from-[#041a15] via-[#093327] to-[#032018]",
    // 2: Budget & Value (Amber & deep obsidian gold)
    "from-[#241306] via-[#3d1e05] to-[#120a02]",
    // 3: Pace & Energy (Hot coral, rose & electric magenta)
    "from-[#260a16] via-[#3b0b23] to-[#1a0512]",
    // 4: Memories & Photos (Royal violet & midnight purple)
    "from-[#1b0a2a] via-[#2d1145] to-[#0e0517]",
    // 5: Final Recap Card (Holographic contrast)
    "from-[#0d1117] via-[#161b22] to-[#090d13]",
  ];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/90 p-0 sm:p-4 select-none"
      onMouseDown={() => setIsPaused(true)}
      onMouseUp={() => setIsPaused(false)}
      onTouchStart={() => setIsPaused(true)}
      onTouchEnd={() => setIsPaused(false)}
    >
      {/* Phone-aspect story card container */}
      <div
        className={`relative flex h-full w-full max-w-md flex-col justify-between overflow-hidden sm:rounded-3xl shadow-2xl bg-gradient-to-b ${slideThemes[activeSlide]} text-white transition-colors duration-700`}
        style={{
          boxShadow: "0 25px 60px -15px rgba(0, 0, 0, 0.7), 0 0 50px rgba(255, 255, 255, 0.05)",
        }}
      >
        {/* Atmospheric ambient glow spots */}
        <div className="pointer-events-none absolute -top-24 -left-24 h-72 w-72 rounded-full bg-white/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -right-24 h-72 w-72 rounded-full bg-white/10 blur-3xl" />

        {/* TOP CONTROLS: Progress bars & Header */}
        <div className="relative z-20 flex flex-col gap-3 p-4 sm:p-5">
          {/* Multi-segment story progress indicators */}
          <div className="flex gap-1.5">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className="h-1 flex-1 overflow-hidden rounded-full bg-white/20 backdrop-blur-xs cursor-pointer"
                onClick={(e) => {
                  e.stopPropagation();
                  goToSlide(idx);
                }}
              >
                <div
                  className="h-full bg-white transition-all duration-75"
                  style={{
                    width:
                      idx < activeSlide
                        ? "100%"
                        : idx === activeSlide
                        ? `${progress}%`
                        : "0%",
                  }}
                />
              </div>
            ))}
          </div>

          {/* Subheader: Trip branding & exit */}
          <div className="flex items-center justify-between text-xs text-white/70">
            <div className="flex items-center gap-2">
              <span className="font-semibold tracking-wider uppercase text-emerald-400">
                Waypoint Wrapped
              </span>
              <span>•</span>
              <span className="truncate max-w-[160px] text-white/90 font-medium">
                {trip.name}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setIsPaused((p) => !p);
                }}
                className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] font-medium text-white/80 hover:bg-white/20 transition-colors"
                title={isPaused ? "Play" : "Pause"}
              >
                {isPaused ? "Resume" : "Pause"}
              </button>

              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  if (onClose) onClose();
                  else router.push(`/trip-album?id=${encodeURIComponent(trip.id)}`);
                }}
                className="flex h-7 w-7 items-center justify-center rounded-full bg-white/10 text-white/80 hover:bg-white/25 transition-colors"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
          </div>
        </div>

        {/* TAP TARGETS FOR TOUCH NAVIGATION (Left 30% / Right 70%) */}
        <div className="absolute inset-0 z-10 flex">
          <div
            className="h-full w-[30%] cursor-w-resize"
            onClick={(e) => {
              e.stopPropagation();
              prevSlide();
            }}
          />
          <div
            className="h-full w-[70%] cursor-e-resize"
            onClick={(e) => {
              e.stopPropagation();
              nextSlide();
            }}
          />
        </div>

        {/* SLIDE CONTENTS */}
        <div className="relative z-10 flex flex-1 flex-col justify-center px-6 sm:px-8 py-4">
          {/* SLIDE 0: INTRO COVER */}
          {activeSlide === 0 && (
            <div className="flex flex-col items-center text-center animate-fade-in">
              <div className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-white/10 px-3.5 py-1 text-xs font-semibold tracking-widest uppercase text-cyan-300">
                <span>✨</span> Trip Recap
              </div>

              <h1 className="text-4xl sm:text-5xl font-black tracking-tight leading-tight text-transparent bg-clip-text bg-gradient-to-br from-white via-white/95 to-white/70">
                {trip.name}
              </h1>

              <p className="mt-3 text-lg font-medium text-white/80">
                {trip.destinationSummary || "Your Journey"}
              </p>

              <div className="mt-6 flex flex-wrap justify-center gap-2">
                <span className="rounded-xl bg-white/10 px-3 py-1 text-xs text-white/80 backdrop-blur-md">
                  🗓️ {trip.startDate} – {trip.endDate}
                </span>
                <span className="rounded-xl bg-white/10 px-3 py-1 text-xs text-white/80 backdrop-blur-md">
                  {trip.tripType === "road_trip" ? "🏎️ Road Trip" : "✈️ Destination"}
                </span>
              </div>

              <div className="mt-12 text-sm text-white/50 animate-pulse">
                Tap anywhere to begin your story →
              </div>
            </div>
          )}

          {/* SLIDE 1: LENGTH & ROAD WARRIOR */}
          {activeSlide === 1 && (
            <div className="flex flex-col justify-center animate-fade-in">
              <span className="text-xs font-bold tracking-widest uppercase text-emerald-400">
                Duration & Journey
              </span>

              <div className="mt-2 text-6xl sm:text-7xl font-extrabold tracking-tight text-emerald-300">
                {daysCount} <span className="text-3xl text-emerald-400/80">Days</span>
              </div>

              {lengthBench && (
                <div className="mt-4 rounded-2xl border border-emerald-500/30 bg-emerald-950/40 p-4 backdrop-blur-md">
                  <div className="text-xs uppercase tracking-wider text-emerald-300/80 font-semibold">
                    Global Benchmark
                  </div>
                  <div className="mt-1 text-lg font-bold text-white">
                    {lengthBench.rankMessage}
                  </div>
                  <div className="mt-1 text-xs text-emerald-300/60">
                    Platform average: {lengthBench.platformAverage.toFixed(1)} days
                  </div>
                </div>
              )}

              {distanceKm != null && distanceKm > 0 && (
                <div className="mt-4 rounded-2xl border border-teal-500/30 bg-teal-950/40 p-4 backdrop-blur-md">
                  <div className="flex items-center justify-between">
                    <span className="text-xs uppercase tracking-wider text-teal-300/80 font-semibold">
                      Drivetime Odometers
                    </span>
                    <span className="rounded-full bg-teal-400/20 px-2 py-0.5 text-[11px] font-bold text-teal-300">
                      Road Warrior
                    </span>
                  </div>
                  <div className="mt-1 text-2xl font-black text-teal-200">
                    {distanceKm.toLocaleString()} km
                  </div>
                  <div className="mt-1 text-xs text-teal-300/70">
                    {distanceBench?.rankMessage || "Clocked on the open highways"}
                  </div>
                </div>
              )}

              <div className="mt-6 text-sm text-white/70 italic">
                “Every mile covered was a story etched into memory.”
              </div>
            </div>
          )}

          {/* SLIDE 2: BUDGET & INDULGENCE */}
          {activeSlide === 2 && (
            <div className="flex flex-col justify-center animate-fade-in">
              <span className="text-xs font-bold tracking-widest uppercase text-amber-400">
                Style & Budget
              </span>

              <div className="mt-2 text-6xl sm:text-7xl font-extrabold tracking-tight text-amber-300">
                {budgetUsd > 0 ? (
                  <>
                    <span className="text-4xl text-amber-400/70">$</span>
                    {Math.round(budgetUsd).toLocaleString()}
                  </>
                ) : (
                  <span className="text-4xl text-amber-200">Custom</span>
                )}
              </div>

              {costBench && budgetUsd > 0 ? (
                <div className="mt-4 rounded-2xl border border-amber-500/30 bg-amber-950/40 p-4 backdrop-blur-md">
                  <div className="text-xs uppercase tracking-wider text-amber-300/80 font-semibold">
                    Cost Efficiency & Ranking
                  </div>
                  <div className="mt-1 text-lg font-bold text-white">
                    {costBench.rankMessage}
                  </div>
                  <div className="mt-1 text-xs text-amber-300/60">
                    Platform average: ${Math.round(costBench.platformAverage).toLocaleString()}
                  </div>
                </div>
              ) : (
                <div className="mt-4 rounded-2xl border border-amber-500/30 bg-amber-950/40 p-4 backdrop-blur-md">
                  <div className="text-sm font-semibold text-white">
                    Priceless Experiences
                  </div>
                  <div className="mt-1 text-xs text-amber-200/70">
                    Curated without compromise for maximum adventure value.
                  </div>
                </div>
              )}

              <div className="mt-6 rounded-2xl bg-white/5 p-4 border border-white/10">
                <div className="text-xs text-white/60 uppercase tracking-wider font-semibold">
                  Daily Spend Pace
                </div>
                <div className="mt-1 text-xl font-bold text-white">
                  ${budgetUsd > 0 ? Math.round(budgetUsd / daysCount) : 0}{" "}
                  <span className="text-xs font-normal text-white/60">/ day per traveler</span>
                </div>
              </div>
            </div>
          )}

          {/* SLIDE 3: PACE & STOPS */}
          {activeSlide === 3 && (
            <div className="flex flex-col justify-center animate-fade-in">
              <span className="text-xs font-bold tracking-widest uppercase text-rose-400">
                Itinerary Intensity
              </span>

              <div className="mt-2 text-6xl sm:text-7xl font-extrabold tracking-tight text-rose-300">
                {totalStops} <span className="text-3xl text-rose-400/80">Stops</span>
              </div>

              <div className="mt-1 text-lg font-semibold text-rose-200/90">
                Averaging {stopsPerDay} places every single day
              </div>

              {activityBench && (
                <div className="mt-4 rounded-2xl border border-rose-500/30 bg-rose-950/40 p-4 backdrop-blur-md">
                  <div className="text-xs uppercase tracking-wider text-rose-300/80 font-semibold">
                    Activity Benchmark
                  </div>
                  <div className="mt-1 text-lg font-bold text-white">
                    {activityBench.rankMessage}
                  </div>
                </div>
              )}

              {/* Sample stops pill list */}
              {trip.stops && trip.stops.length > 0 && (
                <div className="mt-5">
                  <div className="text-xs font-semibold uppercase tracking-wider text-white/50 mb-2">
                    Highlights checked off:
                  </div>
                  <div className="flex flex-wrap gap-1.5 max-h-28 overflow-hidden">
                    {trip.stops.slice(0, 6).map((s, idx) => (
                      <span
                        key={idx}
                        className="rounded-lg bg-rose-500/20 border border-rose-500/30 px-2.5 py-1 text-xs text-rose-100 font-medium"
                      >
                        📍 {s.name}
                      </span>
                    ))}
                    {trip.stops.length > 6 && (
                      <span className="rounded-lg bg-white/10 px-2 py-1 text-xs text-white/60">
                        +{trip.stops.length - 6} more
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* SLIDE 4: MEMORIES & STORIES */}
          {activeSlide === 4 && (
            <div className="flex flex-col justify-center animate-fade-in">
              <span className="text-xs font-bold tracking-widest uppercase text-purple-400">
                Moments & Reflections
              </span>

              <div className="mt-2 flex items-baseline gap-3">
                <span className="text-5xl sm:text-6xl font-extrabold text-purple-300">
                  {photos.length}
                </span>
                <span className="text-xl text-purple-200 font-semibold">
                  Photos Snapped
                </span>
              </div>

              {photoBench && (
                <div className="mt-3 rounded-2xl border border-purple-500/30 bg-purple-950/40 p-3.5 backdrop-blur-md">
                  <div className="text-sm font-bold text-white">
                    {photoBench.rankMessage}
                  </div>
                </div>
              )}

              {/* Optional featured album image */}
              {photos.length > 0 ? (
                <WrappedPhotoPreview tripId={trip.id} photo={photos[0]} />
              ) : (
                <div className="mt-4 rounded-2xl bg-purple-900/30 border border-purple-500/20 p-6 text-center text-sm text-purple-200/80">
                  📷 Shared photo album preserved forever
                </div>
              )}

              <div className="mt-4 text-xs text-purple-300/70 text-center">
                {journalBench?.rankMessage || "Shared stories preserved with your group"}
              </div>
            </div>
          )}

          {/* SLIDE 5: THE FINAL RECAP POSTER */}
          {activeSlide === 5 && (
            <div className="flex flex-col items-center justify-center text-center animate-fade-in">
              <div className="w-full rounded-2xl border border-white/20 bg-white/10 p-5 backdrop-blur-xl shadow-2xl">
                <span className="text-[10px] font-black tracking-widest uppercase text-emerald-400">
                  Waypoint • Trip Wrapped
                </span>

                <h2 className="mt-1 text-2xl font-black text-white">
                  {trip.name}
                </h2>
                <p className="text-xs text-white/70">
                  {trip.destinationSummary || "Adventure"}
                </p>

                {/* Key Stat Badges Grid */}
                <div className="mt-4 grid grid-cols-2 gap-2 text-left">
                  <div className="rounded-xl bg-black/40 p-2.5 border border-white/10">
                    <div className="text-[10px] uppercase font-bold text-white/50">
                      Duration
                    </div>
                    <div className="text-lg font-black text-emerald-300">
                      {daysCount} Days
                    </div>
                  </div>

                  <div className="rounded-xl bg-black/40 p-2.5 border border-white/10">
                    <div className="text-[10px] uppercase font-bold text-white/50">
                      Total Stops
                    </div>
                    <div className="text-lg font-black text-rose-300">
                      {totalStops} Visited
                    </div>
                  </div>

                  {distanceKm != null && distanceKm > 0 && (
                    <div className="rounded-xl bg-black/40 p-2.5 border border-white/10">
                      <div className="text-[10px] uppercase font-bold text-white/50">
                        Distance
                      </div>
                      <div className="text-lg font-black text-teal-300">
                        {distanceKm} km
                      </div>
                    </div>
                  )}

                  <div className="rounded-xl bg-black/40 p-2.5 border border-white/10">
                    <div className="text-[10px] uppercase font-bold text-white/50">
                      Memories
                    </div>
                    <div className="text-lg font-black text-purple-300">
                      {photos.length} Photos
                    </div>
                  </div>
                </div>

                {/* Superlative Titles Awarded */}
                <div className="mt-4 text-left">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-amber-300/80 mb-1.5">
                    Badges & Superlatives Earned:
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {superlatives.map((sup, idx) => (
                      <span
                        key={idx}
                        className="rounded-full bg-amber-400/20 border border-amber-400/40 px-2.5 py-0.5 text-xs font-bold text-amber-200"
                      >
                        🏅 {sup}
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              {/* Action Buttons */}
              <div className="mt-5 flex w-full flex-col gap-2">
                <button
                  type="button"
                  onClick={handleShare}
                  className="w-full rounded-xl bg-emerald-500 py-3 text-sm font-bold text-black shadow-lg hover:bg-emerald-400 transition-all active:scale-95"
                >
                  {copied ? "✓ Link Copied!" : "📤 Share Trip Wrapped"}
                </button>

                <div className="flex gap-2">
                  <Link
                    href={`/trip-album?id=${encodeURIComponent(trip.id)}`}
                    className="flex-1 rounded-xl bg-white/10 py-2.5 text-center text-xs font-semibold text-white/90 hover:bg-white/20 transition-colors"
                  >
                    View Album
                  </Link>
                  <Link
                    href={`/trip-planning?id=${encodeURIComponent(trip.id)}`}
                    className="flex-1 rounded-xl bg-white/10 py-2.5 text-center text-xs font-semibold text-white/90 hover:bg-white/20 transition-colors"
                  >
                    Itinerary Map
                  </Link>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* BOTTOM CONTROLS & SLIDE DOTS */}
        <div className="relative z-20 flex items-center justify-between p-4 sm:p-5 text-xs text-white/60">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              prevSlide();
            }}
            disabled={activeSlide === 0}
            className="flex items-center gap-1 rounded-lg px-2.5 py-1 hover:bg-white/10 disabled:opacity-30 disabled:pointer-events-none transition-colors"
          >
            ← Back
          </button>

          <div className="flex gap-1">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className={`h-1.5 w-1.5 rounded-full transition-all ${
                  idx === activeSlide ? "w-4 bg-white" : "bg-white/30"
                }`}
              />
            ))}
          </div>

          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              if (activeSlide < totalSlides - 1) nextSlide();
              else goToSlide(0);
            }}
            className="flex items-center gap-1 rounded-lg px-2.5 py-1 hover:bg-white/10 transition-colors font-medium text-white/90"
          >
            {activeSlide < totalSlides - 1 ? "Next →" : "Replay ↻"}
          </button>
        </div>
      </div>
    </div>
  );
}

function WrappedPhotoPreview({ tripId, photo }: { tripId: string; photo: AlbumPhoto }) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    albumImage(tripId, photo.id, "thumb").then(
      (url) => active && setSrc(url),
      () => active && setSrc(null),
    );
    return () => {
      active = false;
    };
  }, [tripId, photo.id]);

  if (!src) {
    return (
      <div className="mt-4 rounded-2xl bg-purple-900/30 border border-purple-500/20 p-6 text-center text-sm text-purple-200/80">
        📷 Shared photo album preserved forever
      </div>
    );
  }

  return (
    <div className="mt-4 overflow-hidden rounded-2xl border-2 border-white/20 shadow-lg aspect-video relative">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={photo.caption || "Trip moment"} className="h-full w-full object-cover" />
      {photo.caption && (
        <div className="absolute inset-x-0 bottom-0 bg-black/60 p-2 text-xs text-white truncate">
          “{photo.caption}”
        </div>
      )}
    </div>
  );
}
