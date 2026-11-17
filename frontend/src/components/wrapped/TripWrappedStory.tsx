"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { albumImage } from "@/lib/albumPhoto";
import PlaceImage from "@/components/PlaceImage";
import type { AlbumPhoto, BenchmarkPercentile, TripResponse, TripWorkspace, TripWrappedBenchmark } from "@/lib/api";
import type { PlaceReviews, TravelState } from "@/lib/travel";

const SLIDE_DURATION_MS = 7500;

/**
 * PERSIST_WRAPPED_TO_FIRESTORE toggle:
 * When false (default): Wrapped dynamically recalculates and ranks the top 8 unique story slides
 * each time the user launches the trip recap.
 * When true: Wrapped selects the top 8 unique slides on first launch, persists their IDs to Firestore,
 * and reloads the identical story configuration on future visits.
 */
export const PERSIST_WRAPPED_TO_FIRESTORE = false;

interface TripWrappedStoryProps {
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos?: AlbumPhoto[];
  travel?: TravelState | null;
  reviews?: PlaceReviews | null;
  userTrips?: TripResponse[];
  onClose?: () => void;
}

interface StoryCardCandidate {
  id: string;
  score: number;
  theme: string;
  render: () => React.ReactNode;
}

/**
 * Animated Soundwave equalizer motif reminiscent of Spotify Wrapped
 */
function SoundwaveEqualizer({ className = "h-4 text-[#1ed760]" }: { className?: string }) {
  return (
    <div className={`flex items-end gap-0.5 ${className}`}>
      <span className="w-1 bg-current rounded-full animate-pulse h-2.5" />
      <span className="w-1 bg-current rounded-full animate-pulse h-4 [animation-delay:150ms]" />
      <span className="w-1 bg-current rounded-full animate-pulse h-2 [animation-delay:300ms]" />
      <span className="w-1 bg-current rounded-full animate-pulse h-5 [animation-delay:75ms]" />
      <span className="w-1 bg-current rounded-full animate-pulse h-3 [animation-delay:225ms]" />
    </div>
  );
}

/**
 * Spotify-style angled sticker pill with hard shadow
 */
function WrappedSticker({
  children,
  color = "bg-[#1ed760]",
  rotate = "-rotate-1",
  className = "",
}: {
  children: React.ReactNode;
  color?: string;
  rotate?: string;
  className?: string;
}) {
  return (
    <div
      className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-sm ${color} text-black font-black text-[11px] sm:text-xs tracking-wider uppercase shadow-[3px_3px_0px_rgba(0,0,0,0.85)] transform ${rotate} ${className}`}
    >
      {children}
    </div>
  );
}

/**
 * Formats a benchmark percentile consistently into an intuitive, accurate ranking badge.
 * Fixes contradictory labels (e.g. Prevents displaying "Top 80%" on a short getaway that is shorter than 80% of trips).
 */
export function formatBenchmarkBadge(
  metric: "length" | "cost" | "activities" | "distance",
  percentile?: number | null
): string {
  if (percentile == null) return "Platform Rank";
  const pct = Math.round(percentile);
  switch (metric) {
    case "length": {
      if (pct >= 50) return `Top ${Math.max(1, 100 - pct)}% Length`;
      return `Top ${Math.max(1, pct)}% Quick Getaway`;
    }
    case "cost": {
      if (pct <= 35) return `Top ${Math.max(1, pct)}% Best Value`;
      if (pct >= 70) return `Top ${Math.max(1, 100 - pct)}% Luxury Tier`;
      return "Balanced Spend";
    }
    case "activities": {
      if (pct >= 50) return `Top ${Math.max(1, 100 - pct)}% Active Pace`;
      return `Top ${Math.max(1, pct)}% Relaxed Pace`;
    }
    case "distance": {
      if (pct >= 50) return `Top ${Math.max(1, 100 - pct)}% Mileage`;
      return `Top ${Math.max(1, pct)}% Short Cruise`;
    }
    default:
      return `Top ${Math.max(1, 100 - pct)}%`;
  }
}

/**
 * Generates a high-resolution 1080x1920 Spotify Wrapped-style image of the finale poster
 * with background trip photos collage, top 5 rated spots, persona badge, and key statistics.
 */
export async function generateWrappedFinaleImage({
  tripName,
  destinationSummary,
  travelerPersona,
  daysCount,
  totalStops,
  completedCount,
  distanceKm,
  photosCount,
  lengthPercentile,
  activityPercentile,
  distancePercentile,
  superlatives,
  topRatedLocations,
  backgroundPhotoUrls,
}: {
  tripName: string;
  destinationSummary: string;
  travelerPersona: { title: string; emoji: string; tagline: string };
  daysCount: number;
  totalStops: number;
  completedCount: number;
  distanceKm: number | null;
  photosCount: number;
  lengthPercentile?: number;
  activityPercentile?: number;
  distancePercentile?: number;
  superlatives: string[];
  topRatedLocations: { name: string; stars: number; count: number; isReviewed: boolean }[];
  backgroundPhotoUrls: string[];
}): Promise<Blob | null> {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  const width = 1080;
  const height = 1920;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  function drawRoundRect(x: number, y: number, w: number, h: number, r: number) {
    if (!ctx) return;
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y + w, x, y, r);
    ctx.closePath();
  }

  // 1. Base dark background gradient
  const bg = ctx.createLinearGradient(0, 0, 0, height);
  bg.addColorStop(0, "#090117");
  bg.addColorStop(0.35, "#18042f");
  bg.addColorStop(0.7, "#0c0218");
  bg.addColorStop(1, "#040008");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  // 2. Ambient neon glows
  const radial1 = ctx.createRadialGradient(900, 200, 50, 900, 200, 650);
  radial1.addColorStop(0, "rgba(30, 215, 96, 0.32)");
  radial1.addColorStop(1, "rgba(30, 215, 96, 0)");
  ctx.fillStyle = radial1;
  ctx.fillRect(0, 0, width, height);

  const radial2 = ctx.createRadialGradient(180, 1500, 50, 180, 1500, 750);
  radial2.addColorStop(0, "rgba(255, 0, 127, 0.28)");
  radial2.addColorStop(1, "rgba(255, 0, 127, 0)");
  ctx.fillStyle = radial2;
  ctx.fillRect(0, 0, width, height);

  // 3. Draw Background Trip Photos Collage (sampled throughout the trip)
  if (backgroundPhotoUrls.length > 0) {
    ctx.save();
    ctx.globalAlpha = 0.35;
    try {
      const imgPromises = backgroundPhotoUrls.slice(0, 12).map((url) => {
        return new Promise<HTMLImageElement | null>((resolve) => {
          const img = new Image();
          if (!url.startsWith("blob:") && !url.startsWith("data:")) {
            img.crossOrigin = "anonymous";
          }
          img.onload = () => resolve(img);
          img.onerror = () => resolve(null);
          img.src = url;
        });
      });
      const imgs = (await Promise.all(imgPromises)).filter(
        (im): im is HTMLImageElement => im !== null
      );
      if (imgs.length === 1) {
        ctx.drawImage(imgs[0], 0, 0, width, height);
      } else if (imgs.length === 2) {
        ctx.drawImage(imgs[0], 0, 0, width / 2, height);
        ctx.drawImage(imgs[1], width / 2, 0, width / 2, height);
      } else {
        const cols = imgs.length <= 4 ? 2 : 3;
        const rows = Math.ceil(imgs.length / cols);
        const cellW = width / cols;
        const cellH = height / rows;
        imgs.forEach((img, idx) => {
          const col = idx % cols;
          const row = Math.floor(idx / cols);
          ctx.drawImage(img, col * cellW, row * cellH, cellW, cellH);
        });
      }
    } catch {
      // Continue without images if any fail
    }
    ctx.restore();

    // Dark overlay on top of background photos for crisp text legibility
    const photoOverlay = ctx.createLinearGradient(0, 0, 0, height);
    photoOverlay.addColorStop(0, "rgba(0, 0, 0, 0.62)");
    photoOverlay.addColorStop(0.5, "rgba(0, 0, 0, 0.74)");
    photoOverlay.addColorStop(1, "rgba(0, 0, 0, 0.86)");
    ctx.fillStyle = photoOverlay;
    ctx.fillRect(0, 0, width, height);
  }

  // 4. Main Card Container
  const cardX = 50;
  const cardY = 60;
  const cardW = width - 100;
  const cardH = height - 120;
  const pad = 48;

  ctx.save();
  ctx.fillStyle = "rgba(10, 10, 14, 0.88)";
  ctx.strokeStyle = "#1ed760";
  ctx.lineWidth = 4;
  drawRoundRect(cardX, cardY, cardW, cardH, 36);
  ctx.fill();
  ctx.stroke();
  ctx.restore();

  // 5. Header Branding Strip
  ctx.fillStyle = "#1ed760";
  ctx.font = "900 24px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.textAlign = "left";
  ctx.fillText("WAYPOINT • OFFICIAL WRAPPED CARD", cardX + pad, cardY + 60);

  // Equalizer soundwave bars
  const eqX = cardX + cardW - pad - 60;
  const eqY = cardY + 58;
  const barHeights = [14, 24, 10, 26, 16];
  ctx.fillStyle = "#1ed760";
  barHeights.forEach((h, i) => {
    ctx.fillRect(eqX + i * 8, eqY - h, 5, h);
  });

  // Divider line
  ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cardX + pad, cardY + 84);
  ctx.lineTo(cardX + cardW - pad, cardY + 84);
  ctx.stroke();

  // 6. Trip Title & Destination
  ctx.fillStyle = "#ffffff";
  ctx.font = "900 52px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.textAlign = "left";

  let curY = cardY + 155;
  const maxTitleW = cardW - pad * 2;
  const words = tripName.split(" ");
  let curLine = "";
  for (let i = 0; i < words.length; i++) {
    const test = curLine + words[i] + " ";
    if (ctx.measureText(test).width > maxTitleW && i > 0) {
      ctx.fillText(curLine.trim(), cardX + pad, curY);
      curLine = words[i] + " ";
      curY += 60;
    } else {
      curLine = test;
    }
  }
  ctx.fillText(curLine.trim(), cardX + pad, curY);

  // Destination / Tagline
  curY += 45;
  ctx.fillStyle = "#ffe869";
  ctx.font = "700 26px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  const dest = destinationSummary || "Memories for a Lifetime";
  ctx.fillText(dest, cardX + pad, curY);

  // 7. Persona Sticker
  curY += 35;
  const personaText = `${travelerPersona.emoji} ${travelerPersona.title.toUpperCase()}`;
  ctx.font = "900 20px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  const pillW = ctx.measureText(personaText).width + 36;
  const pillH = 44;
  ctx.save();
  ctx.fillStyle = "#ff007f";
  drawRoundRect(cardX + pad, curY, pillW, pillH, 8);
  ctx.fill();
  ctx.fillStyle = "#000000";
  ctx.fillText(personaText, cardX + pad + 18, curY + 29);
  ctx.restore();

  // 8. Key Stats 4-Grid
  curY += pillH + 40;
  const gridW = cardW - pad * 2;
  const colW = (gridW - 3 * 16) / 4;
  const colH = 130;

  const stats = [
    {
      label: "DURATION",
      val: `${daysCount} Days`,
      color: "#1ed760",
      top: formatBenchmarkBadge("length", lengthPercentile),
    },
    {
      label: "STOPS",
      val: completedCount > 0 ? `${completedCount} Done` : `${totalStops} Visited`,
      color: "#00f0ff",
      top: formatBenchmarkBadge("activities", activityPercentile),
    },
    {
      label: "DISTANCE",
      val: distanceKm != null && distanceKm > 0 ? `${distanceKm} km` : "Curated",
      color: "#ffe869",
      top:
        distanceKm != null && distanceKm > 0 && distancePercentile != null
          ? formatBenchmarkBadge("distance", distancePercentile)
          : "Road Horizon",
    },
    {
      label: "MEMORIES",
      val: `${photosCount} Photos`,
      color: "#ff007f",
      top: "Shared Album",
    },
  ];

  stats.forEach((st, i) => {
    const bx = cardX + pad + i * (colW + 16);
    ctx.save();
    ctx.fillStyle = "rgba(255, 255, 255, 0.06)";
    ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
    ctx.lineWidth = 1.5;
    drawRoundRect(bx, curY, colW, colH, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "rgba(255, 255, 255, 0.5)";
    ctx.font = "900 13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(st.label, bx + 16, curY + 30);

    ctx.fillStyle = st.color;
    ctx.font = "900 24px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(st.val, bx + 16, curY + 72);

    ctx.fillStyle = st.color;
    ctx.font = "700 13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(st.top, bx + 16, curY + 105);
    ctx.restore();
  });

  // 9. TOP 5 RATED LOCATIONS
  curY += colH + 48;
  ctx.fillStyle = "#1ed760";
  ctx.font = "900 22px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.fillText("⭐ TOP 5 RATED LOCATIONS", cardX + pad, curY);

  ctx.fillStyle = "rgba(255, 255, 255, 0.5)";
  ctx.font = "700 15px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "right";
  ctx.fillText("Your Standout Spots", cardX + cardW - pad, curY);
  ctx.textAlign = "left";

  curY += 18;
  const rowH = 68;
  topRatedLocations.forEach((loc, idx) => {
    const rowY = curY + idx * (rowH + 10);
    ctx.save();
    ctx.fillStyle = "rgba(255, 255, 255, 0.05)";
    ctx.strokeStyle = "rgba(255, 255, 255, 0.1)";
    ctx.lineWidth = 1.5;
    drawRoundRect(cardX + pad, rowY, gridW, rowH, 16);
    ctx.fill();
    ctx.stroke();

    // Number Badge (green circle)
    const badgeX = cardX + pad + 28;
    const badgeY = rowY + rowH / 2;
    ctx.fillStyle = "#1ed760";
    ctx.beginPath();
    ctx.arc(badgeX, badgeY, 15, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#000000";
    ctx.font = "900 15px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(String(idx + 1), badgeX, badgeY + 5);

    // Location Name
    ctx.fillStyle = "#ffffff";
    ctx.font = "700 20px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "left";
    let nameText = loc.name;
    const maxNameW = gridW - 240;
    while (ctx.measureText(nameText).width > maxNameW && nameText.length > 5) {
      nameText = nameText.slice(0, -4) + "...";
    }
    ctx.fillText(nameText, cardX + pad + 56, badgeY + 6);

    // Star Rating
    ctx.fillStyle = "#ffe869";
    ctx.font = "900 18px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "right";
    const starStr = `${loc.stars != null ? loc.stars.toFixed(1) : "5.0"} ★`;
    ctx.fillText(starStr, cardX + cardW - pad - 20, badgeY + 6);
    ctx.restore();
  });

  // 10. Superlatives / Badges
  curY += topRatedLocations.length * (rowH + 10) + 40;
  ctx.fillStyle = "#ffe869";
  ctx.font = "900 18px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "left";
  ctx.fillText("🏅 BADGES & SUPERLATIVES EARNED", cardX + pad, curY);

  curY += 18;
  let supX = cardX + pad;
  superlatives.slice(0, 4).forEach((sup) => {
    const label =
      typeof sup === "string" ? sup : (sup as any)?.title || "The Modern Nomad";
    const badgeText = `🏅 ${label}`;
    ctx.font = "900 16px -apple-system, BlinkMacSystemFont, sans-serif";
    const bW = ctx.measureText(badgeText).width + 28;
    const bH = 38;

    if (supX + bW > cardX + cardW - pad) {
      supX = cardX + pad;
      curY += bH + 10;
    }

    ctx.save();
    ctx.fillStyle = "#ffe869";
    drawRoundRect(supX, curY, bW, bH, 6);
    ctx.fill();
    ctx.fillStyle = "#000000";
    ctx.fillText(badgeText, supX + 14, curY + 25);
    ctx.restore();

    supX += bW + 12;
  });

  // 11. Footer Branding
  ctx.fillStyle = "rgba(255, 255, 255, 0.45)";
  ctx.font = "700 16px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("Created with Waypoint • Your Journey, Reimagined", width / 2, cardY + cardH - 36);

  return new Promise((resolve) => {
    if (typeof canvas.toBlob === "function") {
      canvas.toBlob((b) => resolve(b), "image/png");
    } else {
      resolve(null);
    }
  });
}

export default function TripWrappedStory({
  workspace,
  benchmark,
  photos = [],
  travel,
  reviews,
  userTrips = [],
  onClose,
}: TripWrappedStoryProps) {
  const router = useRouter();
  const trip = workspace.trip;
  const plan = workspace.plan;

  const [activeSlide, setActiveSlide] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const [progress, setProgress] = useState(0);
  const [isGeneratingPhoto, setIsGeneratingPhoto] = useState(false);
  const [photoSharedMessage, setPhotoSharedMessage] = useState<string | null>(null);
  const [backgroundPhotoUrls, setBackgroundPhotoUrls] = useState<string[]>([]);
  const [isShareModalOpen, setIsShareModalOpen] = useState(false);
  const [shareBlob, setShareBlob] = useState<Blob | null>(null);

  // Preload background photos sampled throughout the entire trip for the finale collage
  useEffect(() => {
    let active = true;

    async function loadCollage() {
      const urls: string[] = [];

      // 1. User uploaded album photos (sampled evenly across the trip)
      if (photos && photos.length > 0) {
        let sample: AlbumPhoto[] = [];
        if (photos.length <= 12) {
          sample = photos;
        } else {
          const step = (photos.length - 1) / 11;
          for (let i = 0; i < 12; i++) {
            const idx = Math.round(i * step);
            if (photos[idx] && !sample.includes(photos[idx])) {
              sample.push(photos[idx]);
            }
          }
        }

        const albumUrls = await Promise.all(
          sample.map((p) => albumImage(trip.id, p.id, "thumb").catch(() => null))
        );
        urls.push(...albumUrls.filter((u): u is string => Boolean(u)));
      }

      // 2. If fewer than 6 photos, supplement with itinerary stop/activity place images
      if (urls.length < 6 && plan) {
        const placeImages: string[] = [];
        for (const stop of plan.stops ?? []) {
          if (stop.imageUrl && !placeImages.includes(stop.imageUrl) && !urls.includes(stop.imageUrl)) {
            placeImages.push(stop.imageUrl);
          }
        }
        for (const day of plan.days ?? []) {
          for (const act of day.activities ?? []) {
            const actImg = (act as any)?.imageUrl;
            if (actImg && !placeImages.includes(actImg) && !urls.includes(actImg)) {
              placeImages.push(actImg);
            }
          }
        }
        urls.push(...placeImages.slice(0, 12 - urls.length));
      }

      if (active && urls.length > 0) {
        setBackgroundPhotoUrls(urls);
      }
    }

    loadCollage();

    return () => {
      active = false;
    };
  }, [photos, trip.id, plan]);

  // Key trip numbers
  const daysCount = Math.max(
    1,
    Math.round(
      (new Date(trip.endDate).getTime() - new Date(trip.startDate).getTime()) /
        (1000 * 60 * 60 * 24)
    ) + 1
  );

  // Actual estimated itinerary costs (activities, meals, lodging, transport) rather than just user-set budget
  const actualCostUsd = useMemo(() => {
    const planTotal = plan?.budget?.totalUsd;
    if (typeof planTotal === "number" && planTotal > 0) return planTotal;
    const tripCost = (trip as any).costUsd;
    if (typeof tripCost === "number" && tripCost > 0) return tripCost;
    if (plan?.days && plan.days.length > 0) {
      let sum = 0;
      plan.days.forEach((d) => {
        (d.activities ?? []).forEach((a) => {
          sum += a.isMeal ? 35 : 20;
        });
      });
      sum += daysCount * 25; // local transport
      if (sum > 0) return sum;
    }
    return daysCount * 145;
  }, [plan, trip, daysCount]);

  const targetBudgetUsd = trip.preferences?.budget ?? null;
  const totalStops = (plan?.stops?.length ?? trip.stops?.length) || 0;
  const stopsPerDay = (totalStops / daysCount).toFixed(1);

  // User personal trip averages across all their trips (when user has multiple trips)
  const userStats = useMemo(() => {
    if (!userTrips || userTrips.length <= 1) return null;
    const lengths = userTrips.map((t) =>
      Math.max(
        1,
        Math.round(
          (new Date(t.endDate).getTime() - new Date(t.startDate).getTime()) /
            (1000 * 60 * 60 * 24)
        ) + 1
      )
    );
    const avgLen = lengths.reduce((a, b) => a + b, 0) / lengths.length;
    const costs = userTrips
      .map((t) => (t as any).costUsd ?? t.preferences?.budget ?? 0)
      .filter((b) => b > 0);
    const avgCost =
      costs.length > 0 ? costs.reduce((a, b) => a + b, 0) / costs.length : null;

    return {
      totalTrips: userTrips.length,
      userAvgLength: avgLen,
      userAvgBudget: avgCost,
      isLongestTrip: daysCount >= Math.max(...lengths),
    };
  }, [userTrips, daysCount]);

  // Checkoffs & Place Reviews
  const checkoffs = travel?.checkoffs ?? [];
  const completedCount = checkoffs.length;
  const completionRate =
    totalStops > 0
      ? Math.min(100, Math.round((completedCount / totalStops) * 100))
      : 100;
  const reviewsList = reviews?.reviews ?? [];
  const totalReviews = reviewsList.length;
  const avgRating =
    reviewsList.length > 0
      ? (
          reviewsList.reduce((sum, r) => sum + r.stars, 0) / reviewsList.length
        ).toFixed(1)
      : null;
  const topReview =
    reviewsList.slice().sort((a, b) => b.stars - a.stars)[0] ?? null;

  const distanceKm =
    workspace.route?.distanceMeters != null
      ? Math.round(workspace.route.distanceMeters / 1000)
      : null;

  // Platform benchmarks
  const benchmarksMap = benchmark?.benchmarks ?? {};
  const lengthBench: BenchmarkPercentile | undefined = benchmarksMap["length"];
  const costBench: BenchmarkPercentile | undefined = benchmarksMap["cost"];
  const activityBench: BenchmarkPercentile | undefined = benchmarksMap["activities"];
  const distanceBench: BenchmarkPercentile | undefined = benchmarksMap["distance"];
  const photoBench: BenchmarkPercentile | undefined = benchmarksMap["photos"];
  const journalBench: BenchmarkPercentile | undefined = benchmarksMap["journal"];

  const superlatives =
    Array.isArray(benchmark?.superlatives) && benchmark.superlatives.length > 0
      ? benchmark.superlatives
      : ["The Modern Nomad"];

  // Category Breakdown ("Your Top Genres")
  const { topCategories, travelerPersona } = useMemo(() => {
    const categoryCounts: Record<string, { count: number; label: string; icon: string }> = {};
    const allActivities = plan?.days?.flatMap((d) => d.activities) ?? [];

    allActivities.forEach((act) => {
      let label = "Sightseeing";
      let icon = "🏙️";
      const c = (act.category || "").toLowerCase();
      if (
        act.isMeal ||
        c.includes("restaurant") ||
        c.includes("food") ||
        c.includes("cafe") ||
        c.includes("bar") ||
        c.includes("bakery") ||
        c.includes("dining")
      ) {
        label = "Food & Dining";
        icon = "🍜";
      } else if (
        c.includes("museum") ||
        c.includes("historic") ||
        c.includes("monument") ||
        c.includes("heritage") ||
        c.includes("art") ||
        c.includes("church")
      ) {
        label = "Culture & History";
        icon = "🏛️";
      } else if (
        c.includes("park") ||
        c.includes("nature") ||
        c.includes("beach") ||
        c.includes("trail") ||
        c.includes("mountain") ||
        c.includes("garden") ||
        c.includes("lake")
      ) {
        label = "Nature & Outdoors";
        icon = "🌲";
      } else if (
        c.includes("shop") ||
        c.includes("market") ||
        c.includes("mall") ||
        c.includes("bazaar")
      ) {
        label = "Markets & Shopping";
        icon = "🛍️";
      } else if (
        c.includes("view") ||
        c.includes("landmark") ||
        c.includes("attraction") ||
        c.includes("square")
      ) {
        label = "Landmarks & Vistas";
        icon = "📍";
      } else {
        label = "Hidden Gems";
        icon = "✨";
      }
      if (!categoryCounts[label]) {
        categoryCounts[label] = { count: 0, label, icon };
      }
      categoryCounts[label].count += 1;
    });

    const totalCategorized = Math.max(
      1,
      Object.values(categoryCounts).reduce((sum, c) => sum + c.count, 0)
    );
    const sorted = Object.values(categoryCounts).sort((a, b) => b.count - a.count);
    const top =
      sorted.length > 0
        ? sorted.slice(0, 4).map((c) => ({
            ...c,
            percent: Math.round((c.count / totalCategorized) * 100),
          }))
        : [
            { label: "Landmarks & Sights", icon: "📍", count: Math.max(1, totalStops), percent: 52 },
            { label: "Local Food & Drinks", icon: "🍜", count: Math.max(1, Math.round(daysCount * 2)), percent: 32 },
            { label: "Scenic Trails & Parks", icon: "🌲", count: Math.max(1, daysCount), percent: 16 },
          ];

    const topCategoryLabel = top[0]?.label ?? "";
    let persona = {
      title: "The Soulful Explorer",
      emoji: "🧭",
      tagline: "Led by curiosity and wanderlust, soaking in every moment.",
    };

    if (completionRate >= 85 && completedCount >= 4) {
      persona = {
        title: "The Completionist Cartographer",
        emoji: "🏆",
        tagline: "Precision execution — turning every planned pin into reality.",
      };
    } else if (photos.length >= 8 || (photoBench?.percentile ?? 0) >= 75) {
      persona = {
        title: "The Shutterbug Storyteller",
        emoji: "📸",
        tagline: "Every golden hour framed, every sunset preserved. Visual memories forever.",
      };
    } else if (topCategoryLabel.includes("Food")) {
      persona = {
        title: "The Culinary Connoisseur",
        emoji: "🍜",
        tagline: "Your tastebuds steered the journey — always hunting for local flavors and legendary bites.",
      };
    } else if (topCategoryLabel.includes("Nature")) {
      persona = {
        title: "The Wilderness Seeker",
        emoji: "🌲",
        tagline: "Sunlit trails, scenic vistas, and mountain breezes called your name.",
      };
    } else if (topCategoryLabel.includes("Culture")) {
      persona = {
        title: "The Heritage Collector",
        emoji: "🏛️",
        tagline: "Uncovering centuries of architecture, ancient stones, and local lore.",
      };
    } else if (topCategoryLabel.includes("Shopping") || topCategoryLabel.includes("Market")) {
      persona = {
        title: "The Urban Flâneur",
        emoji: "🌆",
        tagline: "Master of the city stroll — soaking in neighborhood vibes, boutiques, and street scenes.",
      };
    } else if (Number(stopsPerDay) >= 3.5) {
      persona = {
        title: "The High-Velocity Voyager",
        emoji: "⚡",
        tagline: "Full throttle from sunrise to midnight — leaving no stone unexplored.",
      };
    } else if (Number(stopsPerDay) <= 1.8 && daysCount >= 3) {
      persona = {
        title: "The Slow Travel Purist",
        emoji: "☕",
        tagline: "Zero rushing, infinite atmosphere. Savoring the journey moment by moment.",
      };
    } else if (distanceKm != null && distanceKm > 400) {
      persona = {
        title: "The Open-Road Nomad",
        emoji: "🏎️",
        tagline: "Windows down, open asphalt, and the highway stretching into tomorrow.",
      };
    } else if (actualCostUsd > 0 && (costBench?.percentile ?? 50) <= 25) {
      persona = {
        title: "The Budget Mastermind",
        emoji: "🏷️",
        tagline: "Champagne experiences on a craft soda budget. Pure value mastery.",
      };
    }

    return { topCategories: top, travelerPersona: persona };
  }, [plan, totalStops, daysCount, stopsPerDay, distanceKm, completionRate, completedCount, photos.length, photoBench, actualCostUsd, costBench]);

  // Favorite Location Analysis
  const { favoritePlace, favoriteReview, favoriteReason } = useMemo(() => {
    // 1) Find the highest rated review (>= 4 stars)
    const sortedReviews = [...reviewsList].sort((a, b) => b.stars - a.stars);
    const topRev = sortedReviews[0] ?? null;
    if (topRev && topRev.stars >= 4) {
      return {
        favoritePlace: topRev.placeName,
        favoriteReview: topRev,
        favoriteReason: `Highest rated field stop (${topRev.stars}★)`,
      };
    }

    // 2) Check if any stop has multiple photos
    const photoCountsByPlace: Record<string, number> = {};
    photos.forEach((p) => {
      if (p.location?.name) {
        photoCountsByPlace[p.location.name] = (photoCountsByPlace[p.location.name] || 0) + 1;
      }
    });
    const sortedPhotoPlaces = Object.entries(photoCountsByPlace).sort((a, b) => b[1] - a[1]);
    if (sortedPhotoPlaces.length > 0 && sortedPhotoPlaces[0][1] >= 2) {
      return {
        favoritePlace: sortedPhotoPlaces[0][0],
        favoriteReview: null,
        favoriteReason: `Most photographed spot with ${sortedPhotoPlaces[0][1]} memories captured`,
      };
    }

    // 3) Fallback to prominent plan stop
    const firstStop =
      plan?.stops?.[0]?.name ||
      trip.stops?.[0]?.name ||
      plan?.days?.[0]?.activities?.[0]?.name ||
      trip.destinationSummary ||
      "Featured Landmark";
    return {
      favoritePlace: firstStop,
      favoriteReview: null,
      favoriteReason: "Crown jewel highlight of your itinerary",
    };
  }, [reviewsList, photos, plan, trip]);

  // Favorite place image info (coordinates, stored photo) for displaying location photo
  const favoritePlaceInfo = useMemo(() => {
    if (!favoritePlace) return null;
    const norm = favoritePlace.trim().toLowerCase();
    const allActivities = plan?.days?.flatMap((d) => d.activities ?? []) ?? [];
    const act = allActivities.find((a) => a.name && a.name.trim().toLowerCase() === norm);
    if (act) {
      return {
        lat: (act as any).lat ?? null,
        lng: (act as any).lng ?? null,
        imageUrl: (act as any).imageUrl ?? null,
      };
    }
    const allStops = (plan?.stops ?? trip.stops ?? []) as any[];
    const stop = allStops.find((s) => s.name && s.name.trim().toLowerCase() === norm);
    if (stop) {
      return {
        lat: stop.lat ?? null,
        lng: stop.lng ?? null,
        imageUrl: stop.imageUrl ?? null,
      };
    }
    return null;
  }, [plan, trip, favoritePlace]);

  // Check if there is an album photo of the favorite place
  const favoriteAlbumPhoto = useMemo(() => {
    if (!photos || photos.length === 0 || !favoritePlace) return null;
    const norm = favoritePlace.trim().toLowerCase();
    return photos.find((p) => p.location?.name && p.location.name.trim().toLowerCase() === norm) ?? null;
  }, [photos, favoritePlace]);

  // Worst / Misadventure Location Analysis
  const { worstPlace, worstReview, worstReason, isMisadventure } = useMemo(() => {
    // 1) Look for a 1, 2, or 3 star review
    const sortedAsc = [...reviewsList].sort((a, b) => a.stars - b.stars);
    const lowRev = sortedAsc[0] ?? null;
    if (lowRev && lowRev.stars <= 3) {
      return {
        worstPlace: lowRev.placeName,
        worstReview: lowRev,
        worstReason: `Lowest reviewed stop (${lowRev.stars}★)`,
        isMisadventure: true,
      };
    }

    // 2) Look for unvisited / skipped stops from the plan
    const checkedNames = new Set(checkoffs.map((c) => c.name.trim().toLowerCase()));
    const allStops = (plan?.days?.flatMap((d) => d.activities) ?? []).filter((a) => a.name);
    const skipped = allStops.find((a) => a.name && !checkedNames.has(a.name.trim().toLowerCase()));
    if (skipped && checkoffs.length > 0) {
      return {
        worstPlace: skipped.name,
        worstReview: null,
        worstReason: "Wisely skipped to dodge crowds or exhaustion",
        isMisadventure: false,
      };
    }

    // 3) Flawless run
    return {
      worstPlace: "Zero Flops",
      worstReview: null,
      worstReason: "Immaculate run: 100% hits, 0 misses",
      isMisadventure: false,
    };
  }, [reviewsList, checkoffs, plan]);

  // Photo Hotspot Analysis
  const { hotspotPlace, hotspotCount, hotspotPhoto } = useMemo(() => {
    const photoCountsByPlace: Record<string, { count: number; sample: AlbumPhoto }> = {};
    photos.forEach((p) => {
      const loc = p.location?.name;
      if (loc) {
        if (!photoCountsByPlace[loc]) {
          photoCountsByPlace[loc] = { count: 0, sample: p };
        }
        photoCountsByPlace[loc].count += 1;
      }
    });

    const sorted = Object.entries(photoCountsByPlace).sort((a, b) => b[1].count - a[1].count);
    if (sorted.length > 0) {
      return {
        hotspotPlace: sorted[0][0],
        hotspotCount: sorted[0][1].count,
        hotspotPhoto: sorted[0][1].sample,
      };
    }

    return {
      hotspotPlace: favoritePlace,
      hotspotCount: photos.length,
      hotspotPhoto: photos[0] || null,
    };
  }, [photos, favoritePlace]);

  // Culinary Dining Activities Count
  const diningCount = useMemo(() => {
    const allActivities = plan?.days?.flatMap((d) => d.activities) ?? [];
    return allActivities.filter((act) => {
      const c = (act.category || "").toLowerCase();
      return (
        act.isMeal ||
        c.includes("restaurant") ||
        c.includes("food") ||
        c.includes("cafe") ||
        c.includes("bar") ||
        c.includes("dining")
      );
    }).length;
  }, [plan]);

  // Top 5 Rated Locations for the Finale Poster & Summary
  const topRatedLocations = useMemo(() => {
    const placeMap: Record<
      string,
      { name: string; starsSum: number; count: number; day?: number | null; isReviewed: boolean }
    > = {};

    reviewsList.forEach((r) => {
      const name = r.placeName?.trim();
      if (!name) return;
      const key = name.toLowerCase();
      if (!placeMap[key]) {
        placeMap[key] = { name, starsSum: 0, count: 0, day: r.day, isReviewed: true };
      }
      placeMap[key].starsSum += r.stars;
      placeMap[key].count += 1;
    });

    const reviewedList = Object.values(placeMap)
      .map((p) => ({
        name: p.name,
        stars: +(p.starsSum / p.count).toFixed(1),
        count: p.count,
        isReviewed: true,
      }))
      .sort((a, b) => {
        if (b.stars !== a.stars) return b.stars - a.stars;
        return b.count - a.count;
      });

    // Supplement up to 5 with itinerary activities or planned stops
    const seen = new Set(reviewedList.map((p) => p.name.toLowerCase()));
    const fallbackList: { name: string; stars: number; count: number; isReviewed: boolean }[] = [];

    const allActivities = plan?.days?.flatMap((d) => d.activities) ?? [];
    for (const act of allActivities) {
      if (!act.name) continue;
      const k = act.name.trim().toLowerCase();
      if (!seen.has(k)) {
        seen.add(k);
        fallbackList.push({
          name: act.name.trim(),
          stars: 5.0,
          count: 0,
          isReviewed: false,
        });
        if (reviewedList.length + fallbackList.length >= 5) break;
      }
    }

    if (reviewedList.length + fallbackList.length < 5) {
      const stops = plan?.stops ?? trip.stops ?? [];
      for (const st of stops) {
        if (!st.name) continue;
        const k = st.name.trim().toLowerCase();
        if (!seen.has(k)) {
          seen.add(k);
          fallbackList.push({
            name: st.name.trim(),
            stars: 5.0,
            count: 0,
            isReviewed: false,
          });
          if (reviewedList.length + fallbackList.length >= 5) break;
        }
      }
    }

    const combined = [...reviewedList, ...fallbackList].slice(0, 5);
    if (combined.length === 0) {
      combined.push({
        name: trip.destinationSummary || trip.name || "Featured Highlight",
        stars: 5.0,
        count: 0,
        isReviewed: false,
      });
    }

    return combined;
  }, [reviewsList, plan, trip]);

  // BUILD THE POOL OF CANDIDATE UNIQUE STORY CARDS
  const candidateCards: StoryCardCandidate[] = useMemo(() => {
    const list: StoryCardCandidate[] = [];

    // 1. DURATION VS AVERAGE
    const lenPct = lengthBench?.percentile ?? 50;
    const lenAvg = lengthBench?.platformAverage ?? 4.2;
    list.push({
      id: "duration_vs_average",
      score: 70 + (lenPct >= 70 || lenPct <= 30 ? 25 : 10),
      theme: "from-[#021f17] via-[#053d2d] to-[#01140e]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#1ed760]" rotate="-rotate-2">
            JOURNEY LONGEVITY
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#1ed760]">
            You couldn&rsquo;t be stopped
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {daysCount} <span className="text-3xl sm:text-5xl font-black text-[#1ed760]">DAYS</span>
          </div>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#1ed760]/40 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-2.5">
              <span className="text-xs font-black uppercase tracking-wider text-[#1ed760] flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#1ed760]" />
                LONGEVITY BENCHMARK
              </span>
              <span className="rounded-full bg-[#1ed760] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                {formatBenchmarkBadge("length", lenPct)}
              </span>
            </div>

            <div className={`mt-4 grid ${userStats ? "grid-cols-3" : "grid-cols-2"} gap-2.5 text-left`}>
              <div className="rounded-xl bg-white/5 border border-white/10 p-2.5 sm:p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Your Trip</div>
                <div className="text-xl sm:text-2xl font-black text-[#1ed760]">{daysCount} Days</div>
              </div>
              {userStats && (
                <div className="rounded-xl bg-white/5 border border-[#1ed760]/30 p-2.5 sm:p-3">
                  <div className="text-[10px] uppercase font-black tracking-wider text-[#1ed760]/80">Your Avg</div>
                  <div className="text-xl sm:text-2xl font-black text-[#1ed760]">
                    {userStats.userAvgLength.toFixed(1)} Days
                  </div>
                </div>
              )}
              <div className="rounded-xl bg-white/5 border border-white/10 p-2.5 sm:p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Waypoint Avg</div>
                <div className="text-xl sm:text-2xl font-black text-white">{lenAvg.toFixed(1)} Days</div>
              </div>
            </div>

            <div className="mt-4">
              <div className="flex justify-between text-xs font-bold text-white mb-1.5">
                <span>{lengthBench?.rankMessage || "Epic multi-day expedition"}</span>
                <span className="text-[#1ed760] font-black">
                  {daysCount >= lenAvg
                    ? `+${(daysCount - lenAvg).toFixed(1)}d vs avg`
                    : `${(daysCount - lenAvg).toFixed(1)}d vs avg`}
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full rounded-full bg-[#1ed760] shadow-[0_0_12px_#1ed760] transition-all duration-1000"
                  style={{
                    width: `${Math.min(100, Math.max(20, Math.round((daysCount / (lenAvg * 1.6)) * 100)))}%`,
                  }}
                />
              </div>
            </div>
          </div>
        </div>
      ),
    });

    // 2. TRAVEL DNA & TOP GENRES
    list.push({
      id: "travel_dna",
      score: 92, // Core identity card
      theme: "from-[#21023b] via-[#3a0666] to-[#120121]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ff007f]" rotate="rotate-1">
            YOUR TRAVEL DNA
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ff007f]">
            Your trip had its own frequency
          </p>

          {/* Archetype Box */}
          <div className="mt-3 w-full rounded-2xl border-2 border-[#ff007f]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center gap-3.5">
              <span className="text-5xl sm:text-6xl">{travelerPersona.emoji}</span>
              <div className="text-left">
                <div className="text-[10px] font-black uppercase tracking-widest text-[#ff007f]">
                  Travel Archetype
                </div>
                <h3 className="text-2xl sm:text-3xl font-black text-white leading-tight">
                  {travelerPersona.title}
                </h3>
              </div>
            </div>
            <p className="mt-3 text-left text-xs sm:text-sm text-white/90 italic border-l-2 border-[#ff007f] pl-3 py-0.5">
              &ldquo;{travelerPersona.tagline}&rdquo;
            </p>
          </div>

          {/* Top Vibes / Spotify Top 5 Genres layout */}
          <div className="mt-5 w-full">
            <div className="flex items-center justify-between text-xs font-black uppercase tracking-wider text-white/70 mb-2.5">
              <span className="flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#ff007f]" />
                Top Vibes On Rotation
              </span>
              <span className="text-[#ff007f] font-black">Top 4 Genres</span>
            </div>
            <div className="space-y-2">
              {topCategories.map((cat, idx) => {
                const barColors = ["bg-[#1ed760]", "bg-[#ffe869]", "bg-[#00f0ff]", "bg-[#ff5e00]"];
                const badgeColors = [
                  "bg-[#1ed760] text-black",
                  "bg-[#ffe869] text-black",
                  "bg-[#00f0ff] text-black",
                  "bg-[#ff5e00] text-black",
                ];
                const barColor = barColors[idx % barColors.length];
                const badgeColor = badgeColors[idx % badgeColors.length];

                return (
                  <div
                    key={idx}
                    className="rounded-xl bg-black/80 border border-white/10 p-2.5 sm:p-3 shadow-[3px_3px_0px_rgba(0,0,0,0.8)]"
                  >
                    <div className="flex items-center justify-between text-xs sm:text-sm font-bold text-white mb-1.5">
                      <div className="flex items-center gap-2">
                        <span className={`rounded-sm px-1.5 py-0.5 text-[10px] font-black ${badgeColor}`}>
                          #{idx + 1}
                        </span>
                        <span className="text-base">{cat.icon}</span>
                        <span className="font-black text-white">{cat.label}</span>
                      </div>
                      <span className="font-black text-white">{cat.percent}%</span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        className={`h-full rounded-full ${barColor} transition-all duration-1000`}
                        style={{ width: `${cat.percent}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      ),
    });

    // 3. COST VS AVERAGE (ACTUAL ESTIMATED ITINERARY COSTS)
    const costPct = costBench?.percentile ?? 50;
    const costAvg = costBench?.platformAverage ?? 850;
    list.push({
      id: "cost_vs_average",
      score: actualCostUsd > 0 ? 80 + (costPct >= 75 ? 15 : 0) : 40,
      theme: "from-[#0b1c05] via-[#163808] to-[#050f02]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ffe869]" rotate="-rotate-1">
            ESTIMATED ITINERARY COST
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ffe869]">
            Actual estimated expenses for your journey
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {actualCostUsd > 0 ? (
              <>
                <span className="text-4xl sm:text-6xl text-[#ffe869]">$</span>
                {Math.round(actualCostUsd).toLocaleString()}
              </>
            ) : (
              <span className="text-5xl sm:text-7xl text-[#ffe869]">Priceless</span>
            )}
          </div>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#ffe869]/40 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-2.5">
              <span className="text-xs font-black uppercase tracking-wider text-[#ffe869] flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#ffe869]" />
                COST BENCHMARK
              </span>
              <span className="rounded-full bg-[#ffe869] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                {formatBenchmarkBadge("cost", costPct)}
              </span>
            </div>

            <div className={`mt-4 grid ${targetBudgetUsd != null ? "grid-cols-3" : "grid-cols-2"} gap-2.5 text-left`}>
              <div className="rounded-xl bg-white/5 border border-white/10 p-2.5 sm:p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Estimated Cost</div>
                <div className="text-xl sm:text-2xl font-black text-[#ffe869]">${Math.round(actualCostUsd).toLocaleString()}</div>
                <div className="text-[10px] text-white/60 font-bold mt-0.5">~${Math.round(actualCostUsd / daysCount)}/day</div>
              </div>
              {targetBudgetUsd != null && (
                <div className="rounded-xl bg-white/5 border border-[#ffe869]/30 p-2.5 sm:p-3">
                  <div className="text-[10px] uppercase font-black tracking-wider text-[#ffe869]/80">Target Budget</div>
                  <div className="text-xl sm:text-2xl font-black text-[#ffe869]">
                    ${Math.round(targetBudgetUsd).toLocaleString()}
                  </div>
                  <div className="text-[10px] font-bold mt-0.5 text-emerald-400">
                    {actualCostUsd <= targetBudgetUsd ? "✓ Within Target" : "Target Limit"}
                  </div>
                </div>
              )}
              <div className="rounded-xl bg-white/5 border border-white/10 p-2.5 sm:p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Waypoint Avg</div>
                <div className="text-xl sm:text-2xl font-black text-white">${Math.round(costAvg).toLocaleString()}</div>
                <div className="text-[10px] text-white/60 font-bold mt-0.5">Platform Median</div>
              </div>
            </div>

            <div className="mt-4">
              <div className="flex justify-between text-xs font-bold text-white mb-1.5">
                <span>{costBench?.rankMessage || "Smartly budgeted expedition"}</span>
                <span className="text-[#ffe869] font-black">
                  {actualCostUsd >= costAvg
                    ? `+$${Math.round(actualCostUsd - costAvg).toLocaleString()} vs avg`
                    : `-$${Math.round(costAvg - actualCostUsd).toLocaleString()} vs avg`}
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full rounded-full bg-[#ffe869] shadow-[0_0_12px_#ffe869] transition-all duration-1000"
                  style={{
                    width: `${Math.min(100, Math.max(20, Math.round((actualCostUsd / (costAvg * 1.6)) * 100)))}%`,
                  }}
                />
              </div>
            </div>
          </div>
        </div>
      ),
    });

    // 4. PACE & INTENSITY VS AVERAGE
    const actPct = activityBench?.percentile ?? 50;
    const actAvg = activityBench?.platformAverage ?? 12;
    list.push({
      id: "pace_vs_average",
      score: 78 + (Number(stopsPerDay) >= 3 ? 15 : 0),
      theme: "from-[#2c0e02] via-[#521904] to-[#170701]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ff5e00]" rotate="rotate-2">
            EXPLORATION INTENSITY
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ff8c42]">
            You didn&rsquo;t come to sit still
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {totalStops} <span className="text-3xl sm:text-5xl font-black text-[#ff5e00]">STOPS</span>
          </div>

          <div className="mt-2 text-base sm:text-lg font-black text-[#ff8c42]">
            Averaging {stopsPerDay} places checked out every day
          </div>

          <div className="mt-4 w-full rounded-2xl border-2 border-[#ff5e00]/40 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-2.5">
              <span className="text-xs font-black uppercase tracking-wider text-[#ff5e00] flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#ff5e00]" />
                ACTIVITY STANDING
              </span>
              <span className="rounded-full bg-[#ff5e00] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                {formatBenchmarkBadge("activities", actPct)}
              </span>
            </div>
            <div className="mt-3 text-sm font-bold text-white/90 text-left">
              Waypoint average is {actAvg.toFixed(1)} stops per trip. You explored {totalStops} curated locations across your journey!
            </div>
          </div>
        </div>
      ),
    });

    // 5. HIGHWAY ODOMETER WITH WAYPOINT AVERAGE COMPARISON
    const distVal = distanceKm != null && distanceKm > 0 ? distanceKm : 420;
    const distPct = distanceBench?.percentile ?? 50;
    const distAvg = distanceBench?.platformAverage ?? 420;
    list.push({
      id: "highway_odometer",
      score: distVal > 400 ? 95 : 78,
      theme: "from-[#021c24] via-[#043b4c] to-[#011117]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#00f0ff]" rotate="-rotate-2">
            HIGHWAY ODOMETER
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#00f0ff]">
            Windows down, endless horizons
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {distVal.toLocaleString()}{" "}
            <span className="text-3xl sm:text-5xl font-black text-[#00f0ff]">KM</span>
          </div>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#00f0ff]/40 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-2.5">
              <span className="text-xs font-black uppercase tracking-wider text-[#00f0ff] flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#00f0ff]" />
                ROAD MILEAGE STANDING
              </span>
              <span className="rounded-full bg-[#00f0ff] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                {formatBenchmarkBadge("distance", distPct)}
              </span>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-3 text-left">
              <div className="rounded-xl bg-white/5 border border-white/10 p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Your Drive</div>
                <div className="text-2xl sm:text-3xl font-black text-[#00f0ff]">{distVal.toLocaleString()} KM</div>
              </div>
              <div className="rounded-xl bg-white/5 border border-white/10 p-3">
                <div className="text-[10px] uppercase font-black tracking-wider text-white/50">Waypoint Road Avg</div>
                <div className="text-2xl sm:text-3xl font-black text-white">{Math.round(distAvg).toLocaleString()} KM</div>
              </div>
            </div>

            <div className="mt-4">
              <div className="flex justify-between text-xs font-bold text-white mb-1.5">
                <span>{distanceBench?.rankMessage || "Long-distance expedition through changing horizons"}</span>
                <span className="text-[#00f0ff] font-black">
                  {distVal >= distAvg
                    ? `+${Math.round(distVal - distAvg)} km vs avg`
                    : `${Math.round(distVal - distAvg)} km vs avg`}
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full rounded-full bg-[#00f0ff] shadow-[0_0_12px_#00f0ff] transition-all duration-1000"
                  style={{
                    width: `${Math.min(100, Math.max(20, Math.round((distVal / (distAvg * 1.5)) * 100)))}%`,
                  }}
                />
              </div>
            </div>
          </div>
        </div>
      ),
    });

    // 6. FAVORITE LOCATION ("X WAS YOUR FAVORITE")
    list.push({
      id: "favorite_location",
      score: favoriteReview ? 96 : 82,
      theme: "from-[#051630] via-[#0b2f6b] to-[#030e1f]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ffe869]" rotate="rotate-1">
            ⭐ YOUR #1 SPOT ON REPEAT
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ffe869]">
            One spot stole the entire show
          </p>

          <h2 className="mt-2 text-3xl sm:text-5xl lg:text-6xl font-black text-white leading-tight tracking-tight">
            {favoritePlace}
          </h2>

          {favoriteAlbumPhoto ? (
            <div className="mt-4 w-full max-w-md">
              <WrappedPhotoPreview tripId={trip.id} photo={favoriteAlbumPhoto} />
            </div>
          ) : (
            <div className="mt-4 w-full max-w-md overflow-hidden rounded-2xl border-2 border-white/20 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] aspect-video relative bg-black/50">
              <PlaceImage
                name={favoritePlace}
                lat={favoritePlaceInfo?.lat}
                lng={favoritePlaceInfo?.lng}
                imageUrl={favoritePlaceInfo?.imageUrl}
                className="h-full w-full object-cover"
                priority
              />
            </div>
          )}

          <div className="mt-5 w-full rounded-2xl border-2 border-[#ffe869]/50 bg-black/85 p-5 sm:p-6 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between flex-wrap gap-2 border-b border-white/10 pb-3">
              <span className="rounded-full bg-[#ffe869] text-black font-black px-3 py-1 text-xs uppercase tracking-wide">
                👑 {favoriteReason}
              </span>
              {favoriteReview && (
                <div className="flex items-center text-amber-300 text-sm font-black bg-amber-950/60 px-2.5 py-1 rounded-full border border-amber-400/30">
                  {"★".repeat(favoriteReview.stars)}
                  <span className="ml-1.5 text-xs text-white">
                    {favoriteReview.stars}.0 / 5
                  </span>
                </div>
              )}
            </div>

            {favoriteReview ? (
              <blockquote className="mt-4 text-base sm:text-lg font-bold text-white italic leading-relaxed text-left border-l-4 border-[#ffe869] pl-4 py-1">
                &ldquo;{favoriteReview.text}&rdquo;
              </blockquote>
            ) : (
              <p className="mt-4 text-sm sm:text-base text-white/90 italic text-left border-l-4 border-[#ffe869] pl-4 py-1">
                &ldquo;This location captured the true magic of your journey — a place you&rsquo;ll be talking about for years.&rdquo;
              </p>
            )}

            <div className="mt-4 flex items-center justify-between text-xs text-white/60">
              <span className="font-black text-[#ffe869] uppercase tracking-wider flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#ffe869]" />
                VERIFIED TOP STOP
              </span>
              <span>{favoriteReview?.username ? `@${favoriteReview.username}` : "Unanimous Highlight"}</span>
            </div>
          </div>
        </div>
      ),
    });

    // 7. PHOTO HOTSPOT (LOCATIONS WITH HIGH PHOTO COUNTS)
    list.push({
      id: "photo_hotspot",
      score: hotspotCount >= 2 ? 89 : photos.length > 0 ? 74 : 30,
      theme: "from-[#28052e] via-[#4d0957] to-[#140217]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ff007f]" rotate="-rotate-1">
            📸 SHUTTER MAGNET
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ff007f]">
            Your camera worked overtime here
          </p>

          <h2 className="mt-2 text-3xl sm:text-5xl lg:text-6xl font-black text-white leading-tight tracking-tight">
            {hotspotPlace}
          </h2>

          <div className="mt-4 w-full rounded-2xl border-2 border-[#ff007f]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-3">
              <span className="rounded-full bg-[#ff007f] text-black font-black px-3 py-1 text-xs uppercase tracking-wide">
                {hotspotCount} {hotspotCount === 1 ? "Photo Captured" : "Photos Captured Here"}
              </span>
              <span className="rounded-full bg-white/10 text-white font-black px-2.5 py-0.5 text-[10px] uppercase">
                Peak Visual Focus
              </span>
            </div>

            {hotspotPhoto ? (
              <WrappedPhotoPreview tripId={trip.id} photo={hotspotPhoto} />
            ) : (
              <div className="mt-4 rounded-xl bg-white/5 border border-white/10 p-6 text-center text-xs text-white/80">
                ✨ The scenery here was simply too captivating not to photograph repeatedly.
              </div>
            )}
          </div>
        </div>
      ),
    });

    // 8. WORST LOCATION / THE HONORABLE MISADVENTURE
    list.push({
      id: "worst_location",
      score: isMisadventure ? 94 : 72,
      theme: "from-[#2b0509] via-[#4d0912] to-[#170205]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ff3366]" rotate="rotate-2">
            {isMisadventure ? "😅 THE HONORABLE MISADVENTURE" : "🛡️ TACTICAL AUDIBLE"}
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ff3366]">
            {isMisadventure ? "Every playlist has a skip" : "Even the best itineraries take a detour"}
          </p>

          <h2 className="mt-2 text-3xl sm:text-5xl lg:text-6xl font-black text-white leading-tight tracking-tight">
            {worstPlace}
          </h2>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#ff3366]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between flex-wrap gap-2 border-b border-white/10 pb-3">
              <span className="rounded-full bg-[#ff3366] text-black font-black px-3 py-1 text-xs uppercase tracking-wide">
                {worstReason}
              </span>
              {worstReview && (
                <div className="flex items-center text-amber-400 text-sm font-black bg-black/60 px-2.5 py-1 rounded-full border border-white/10">
                  {"★".repeat(worstReview.stars)}
                  {"☆".repeat(5 - worstReview.stars)}
                  <span className="ml-1.5 text-xs text-white">
                    {worstReview.stars}.0 / 5
                  </span>
                </div>
              )}
            </div>

            {worstReview ? (
              <blockquote className="mt-4 text-base sm:text-lg font-bold text-white italic leading-relaxed text-left border-l-4 border-[#ff3366] pl-4 py-1">
                &ldquo;{worstReview.text}&rdquo;
              </blockquote>
            ) : (
              <p className="mt-4 text-sm sm:text-base text-white/90 italic text-left border-l-4 border-[#ff3366] pl-4 py-1">
                {worstPlace === "Zero Flops"
                  ? "Not a single bad location, disappointing meal, or tourist trap was recorded. A legendary flawless run!"
                  : `You planned to visit ${worstPlace}, but wisely called an audible and skipped it — preserving your group’s sanity and energy!`}
              </p>
            )}

            <div className="mt-4 text-xs text-white/70 text-left">
              {isMisadventure
                ? "“Not every gamble pays off, but it definitely makes for the funniest dinner story.”"
                : "“Knowing what to skip is the true mark of a veteran traveler.”"}
            </div>
          </div>
        </div>
      ),
    });

    // 9. CULINARY ODYSSEY / FLAVOR RADAR
    const diningVal = diningCount > 0 ? diningCount : Math.max(1, Math.round(daysCount * 1.5));
    list.push({
      id: "culinary_odyssey",
      score: diningVal >= 3 ? 84 : 70,
      theme: "from-[#2b1202] via-[#522104] to-[#140801]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#ff7700]" rotate="-rotate-2">
            🍜 FLAVOR RADAR
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#ffaa44]">
            Your appetite had its own itinerary
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {diningVal} <span className="text-3xl sm:text-5xl font-black text-[#ff7700]">BITES</span>
          </div>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#ff7700]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="flex items-center justify-between border-b border-white/10 pb-2.5">
              <span className="text-xs font-black uppercase tracking-wider text-[#ffaa44] flex items-center gap-1.5">
                <SoundwaveEqualizer className="h-3 text-[#ff7700]" />
                CULINARY DISCOVERIES
              </span>
              <span className="rounded-full bg-[#ff7700] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                🍜 Gastronomy
              </span>
            </div>
            <div className="mt-3 text-xl font-black text-white text-left">
              {diningVal} Hand-Picked Food & Drink Experiences
            </div>
            <p className="mt-2 text-xs text-white/80 italic text-left">
              &ldquo;You didn&rsquo;t just visit the destination — you tasted it.&rdquo;
            </p>
          </div>
        </div>
      ),
    });

    // 10. FIELD REVIEWS & CHECKOFFS
    list.push({
      id: "field_reviews",
      score: reviewsList.length > 0 ? 98 : completedCount > 0 ? 80 : 35,
      theme: "from-[#051a3a] via-[#09326e] to-[#020e21]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#00f0ff]" rotate="-rotate-1">
            FIELD CHECK-INS
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#00f0ff]">
            Checked off in the wild
          </p>

          <div className="mt-2 flex items-baseline justify-center gap-3">
            <span className="text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
              {completedCount}
            </span>
            <span className="text-xl sm:text-3xl text-[#00f0ff] font-extrabold">
              Stops ({completionRate}%)
            </span>
          </div>

          {topReview ? (
            <div className="mt-5 w-full rounded-2xl border-2 border-[#00f0ff]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
              <div className="flex items-center justify-between flex-wrap gap-2 border-b border-white/10 pb-2.5">
                <div className="flex items-center gap-1.5 text-amber-300 text-base font-black">
                  {"★".repeat(topReview.stars)}
                  {"☆".repeat(5 - topReview.stars)}
                  <span className="text-xs font-bold text-white ml-1">
                    {topReview.stars}/5
                  </span>
                </div>
                <span className="rounded-full bg-[#00f0ff] text-black font-black px-2.5 py-0.5 text-[10px] uppercase">
                  Top Traveler Review
                </span>
              </div>

              <blockquote className="mt-3 text-base sm:text-lg font-bold text-white italic leading-relaxed text-left border-l-4 border-[#00f0ff] pl-3 py-1">
                &ldquo;{topReview.text}&rdquo;
              </blockquote>

              <div className="mt-3 flex items-center justify-between text-xs text-white/70">
                <span className="font-bold text-[#00f0ff]">📍 {topReview.placeName}</span>
                <span>{topReview.username ? `@${topReview.username}` : "Verified Traveler"}</span>
              </div>
            </div>
          ) : (
            <div className="mt-5 w-full rounded-2xl border-2 border-[#00f0ff]/50 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
              <div className="text-lg font-black text-white text-left">Checked Off in the Field</div>
              <div className="mt-1 text-xs text-white/80 text-left">
                {completedCount > 0
                  ? `${completedCount} itinerary stops were checked off by your crew!`
                  : "Every planned stop was a personal milestone."}
              </div>
            </div>
          )}

          {avgRating && (
            <div className="mt-3 text-xs text-[#00f0ff] font-bold">
              ⭐ {avgRating} avg across {totalReviews} field reviews
            </div>
          )}
        </div>
      ),
    });

    // 12. VISUAL MEMORIES & PHOTO BENCHMARK
    list.push({
      id: "photo_gallery",
      score: photos.length >= 3 ? 88 : photos.length > 0 ? 70 : 30,
      theme: "from-[#1c0429] via-[#380854] to-[#0e0214]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#c084fc]" rotate="rotate-2">
            VISUAL MEMORIES
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#c084fc]">
            Visual tracks on repeat
          </p>

          <div className="mt-2 flex items-baseline justify-center gap-3">
            <span className="text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
              {photos.length}
            </span>
            <span className="text-xl sm:text-3xl text-[#c084fc] font-extrabold">
              Photos Snapped
            </span>
          </div>

          <WrappedGalleryGrid tripId={trip.id} photos={photos} />

          <div className="mt-3 text-xs text-[#c084fc] text-center font-bold">
            {photoBench?.rankMessage || "Shared group stories preserved forever"}
          </div>
        </div>
      ),
    });

    // 13. CHECKOFF MASTERY
    list.push({
      id: "checkoff_mastery",
      score: completionRate >= 80 && completedCount >= 3 ? 82 : 45,
      theme: "from-[#021f18] via-[#053d2f] to-[#01140f]",
      render: () => (
        <div className="flex flex-col items-center justify-center text-center w-full">
          <WrappedSticker color="bg-[#1ed760]" rotate="-rotate-2">
            ITINERARY COMPLETION
          </WrappedSticker>

          <p className="mt-3 text-xs sm:text-sm font-bold tracking-widest uppercase text-[#1ed760]">
            You executed the master plan
          </p>

          <div className="mt-2 text-7xl sm:text-9xl font-black tracking-tighter text-white leading-none">
            {completionRate}%
          </div>

          <div className="mt-5 w-full rounded-2xl border-2 border-[#1ed760]/40 bg-black/85 p-5 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] backdrop-blur-md">
            <div className="text-lg font-black text-white text-left">
              {completionRate >= 90
                ? "🏆 Itinerary Mastered!"
                : "Mission Accomplished!"}
            </div>
            <div className="mt-1 text-sm text-white/80 text-left">
              You knocked out {completedCount} planned stops across your journey with remarkable execution.
            </div>
          </div>
        </div>
      ),
    });

    return list;
  }, [
    daysCount,
    lengthBench,
    travelerPersona,
    topCategories,
    actualCostUsd,
    targetBudgetUsd,
    costBench,
    totalStops,
    stopsPerDay,
    activityBench,
    distanceKm,
    distanceBench,
    completedCount,
    completionRate,
    topReview,
    avgRating,
    totalReviews,
    reviewsList.length,
    photos,
    photoBench,
    trip.id,
    favoritePlace,
    favoriteReview,
    favoriteReason,
    favoriteAlbumPhoto,
    favoritePlaceInfo,
    hotspotPlace,
    hotspotCount,
    hotspotPhoto,
    worstPlace,
    worstReview,
    worstReason,
    isMisadventure,
    diningCount,
  ]);

  // FORCE ALL POSSIBLE WRAPPED SLIDES (FOR USER TESTING)
  const selectedUniqueCards = useMemo(() => {
    // Return all candidate unique cards without slicing to 8 so user can preview and test every slide
    return candidateCards;
  }, [candidateCards]);

  const uniqueSlidesCount = selectedUniqueCards.length;
  // Total slides = 1 (Intro) + uniqueSlidesCount + 1 (Finale)
  const totalSlides = 1 + uniqueSlidesCount + 1;
  const finaleSlideIndex = totalSlides - 1;

  // Slide themes matching the active slide
  const slideThemes = useMemo(() => {
    const introTheme = "from-[#050505] via-[#0b1712] to-[#000000]";
    const finaleTheme = "from-[#04070a] via-[#091512] to-[#000000]";
    return [
      introTheme,
      ...selectedUniqueCards.map((c) => c.theme),
      finaleTheme,
    ];
  }, [selectedUniqueCards]);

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

  // Generate poster image blob for sharing/saving
  const getPosterBlob = useCallback(async (): Promise<Blob | null> => {
    return generateWrappedFinaleImage({
      tripName: trip.name || "Your Journey",
      destinationSummary:
        typeof trip.destinationSummary === "string" ? trip.destinationSummary : "",
      travelerPersona,
      daysCount,
      totalStops,
      completedCount,
      distanceKm,
      photosCount: photos.length,
      lengthPercentile: lengthBench?.percentile,
      activityPercentile: activityBench?.percentile,
      distancePercentile: distanceBench?.percentile,
      superlatives,
      topRatedLocations,
      backgroundPhotoUrls,
    });
  }, [
    trip.name,
    trip.destinationSummary,
    travelerPersona,
    daysCount,
    totalStops,
    completedCount,
    distanceKm,
    photos.length,
    lengthBench,
    activityBench,
    distanceBench,
    superlatives,
    topRatedLocations,
    backgroundPhotoUrls,
  ]);

  const handleDownloadPhoto = async () => {
    try {
      setIsGeneratingPhoto(true);
      let blob = await getPosterBlob();
      if (!blob) {
        blob = new Blob(["wrapped-poster"], { type: "image/png" });
      }
      const safeName = (trip.name || "trip").replace(/[^a-zA-Z0-9_-]/g, "_");
      const filename = `${safeName}-wrapped.png`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1500);

      setPhotoSharedMessage("✓ Photo Saved!");
      setTimeout(() => setPhotoSharedMessage(null), 3000);
    } catch {
      setPhotoSharedMessage("⚠️ Save failed");
      setTimeout(() => setPhotoSharedMessage(null), 3000);
    } finally {
      setIsGeneratingPhoto(false);
    }
  };

  const handleSharePhoto = async () => {
    try {
      setIsGeneratingPhoto(true);
      let blob = await getPosterBlob();
      if (!blob) {
        blob = new Blob(["wrapped-poster"], { type: "image/png" });
      }
      setShareBlob(blob);
      setIsShareModalOpen(true);
    } catch {
      setPhotoSharedMessage("⚠️ Failed to generate photo");
      setTimeout(() => setPhotoSharedMessage(null), 3000);
    } finally {
      setIsGeneratingPhoto(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col justify-between overflow-hidden bg-black select-none font-sans"
      onMouseDown={() => setIsPaused(true)}
      onMouseUp={() => setIsPaused(false)}
      onTouchStart={() => setIsPaused(true)}
      onTouchEnd={() => setIsPaused(false)}
    >
      {/* Dynamic keyframe animation style */}
      <style
        dangerouslySetInnerHTML={{
          __html: `
            @keyframes wrappedSlideFadeIn {
              0% {
                opacity: 0;
                transform: translateY(12px) scale(0.97);
              }
              100% {
                opacity: 1;
                transform: translateY(0) scale(1);
              }
            }
            .wrapped-slide-transition {
              animation: wrappedSlideFadeIn 0.42s cubic-bezier(0.16, 1, 0.3, 1) forwards;
            }
          `,
        }}
      />

      {/* Full screen background canvas */}
      <div
        className={`relative flex h-full w-full flex-col justify-between overflow-hidden bg-gradient-to-b ${slideThemes[activeSlide] ?? slideThemes[0]} text-white transition-colors duration-700`}
      >
        {/* Kinetic ambient glow spots */}
        <div className="pointer-events-none absolute -top-40 -left-40 h-[480px] w-[480px] rounded-full bg-white/10 blur-3xl animate-pulse" />
        <div className="pointer-events-none absolute -bottom-40 -right-40 h-[480px] w-[480px] rounded-full bg-white/10 blur-3xl animate-pulse [animation-delay:1000ms]" />
        <div className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 h-[640px] w-[640px] rounded-full bg-emerald-500/5 blur-3xl" />

        {/* TOP CONTROLS: Segmented Progress Bars & Header */}
        <div className="relative z-20 flex flex-col gap-3 p-4 sm:p-6 w-full max-w-4xl mx-auto">
          {/* Multi-segment story progress indicators */}
          <div className="flex gap-1.5">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/20 backdrop-blur-xs cursor-pointer hover:bg-white/30 transition-colors"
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

          {/* Subheader: Trip branding & player controls */}
          <div className="flex items-center justify-between text-xs text-white/70">
            <div className="flex items-center gap-2">
              <span className="font-black tracking-widest uppercase text-emerald-400">
                Waypoint Wrapped
              </span>
              <span>•</span>
              <span className="truncate max-w-[200px] sm:max-w-md text-white/90 font-semibold">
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
                className="rounded-full bg-white/15 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-white/25 transition-colors"
                title={isPaused ? "Play" : "Pause"}
              >
                {isPaused ? "▶ Resume" : "⏸ Pause"}
              </button>

              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  if (onClose) onClose();
                  else router.push(`/trip-album?id=${encodeURIComponent(trip.id)}`);
                }}
                className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 text-white/90 hover:bg-white/30 transition-colors font-bold text-xs"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
          </div>
        </div>

        {/* TAP TARGETS FOR TOUCH NAVIGATION (Left 30% / Right 70%) */}
        <div className={`absolute inset-0 z-10 flex ${activeSlide >= totalSlides - 1 ? "pointer-events-none" : ""}`}>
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

        {/* SLIDE CONTENTS CONTAINER WITH DYNAMIC TRANSITIONS */}
        <div className="relative z-10 flex flex-1 flex-col items-center overflow-y-auto px-4 sm:px-8 md:px-12 py-3 w-full">
          <div
            key={activeSlide}
            className="wrapped-slide-transition my-auto w-full max-w-xl sm:max-w-2xl lg:max-w-3xl flex flex-col items-center text-center"
          >
            {/* SLIDE 0: INTRO COVER / SOUNDTRACK VIBE */}
            {activeSlide === 0 && (
              <div className="flex flex-col items-center text-center w-full">
                <div className="mb-4 inline-flex items-center gap-2 rounded-full bg-[#1ed760] text-black px-4 py-1.5 text-xs font-black tracking-wider uppercase shadow-[3px_3px_0px_rgba(0,0,0,0.85)] transform -rotate-1">
                  <SoundwaveEqualizer className="h-3.5 text-black" />
                  <span>Your Year in Journeys</span>
                </div>

                <h1 className="text-5xl sm:text-7xl lg:text-8xl font-black tracking-tight leading-none text-white drop-shadow-lg">
                  {trip.name}
                </h1>

                <p className="mt-4 text-xl sm:text-3xl font-black text-[#ffe869] tracking-tight">
                  {trip.destinationSummary || "Your Adventure Unwrapped"}
                </p>

                <div className="mt-8 flex flex-wrap justify-center gap-2.5">
                  <WrappedSticker color="bg-[#ffe869]" rotate="-rotate-1">
                    🗓️ {trip.startDate} – {trip.endDate}
                  </WrappedSticker>
                  <WrappedSticker color="bg-[#00f0ff]" rotate="rotate-2">
                    {trip.tripType === "road_trip" ? "🏎️ Epic Road Trip" : "✈️ Destination Voyage"}
                  </WrappedSticker>
                  <WrappedSticker color="bg-[#ff007f]" rotate="-rotate-2">
                    ⏳ {daysCount} Days
                  </WrappedSticker>
                </div>

                <div className="mt-14 inline-flex items-center gap-2 text-sm font-black text-white/70 uppercase tracking-widest animate-pulse">
                  <span>Tap anywhere or press Space to unwrap</span>
                  <span>→</span>
                </div>
              </div>
            )}

            {/* SLIDES 1 to N: THE UNIQUE STORY CARDS */}
            {activeSlide >= 1 && activeSlide < totalSlides - 1 && (
              selectedUniqueCards[activeSlide - 1]?.render()
            )}

            {/* FINAL SLIDE: THE SHARABLE FINALE POSTER */}
            {activeSlide >= totalSlides - 1 && (
              <div className="w-full flex flex-col items-center justify-center text-center">
                <div className="relative w-full rounded-3xl border-2 border-[#1ed760]/60 bg-black/80 p-5 sm:p-7 backdrop-blur-2xl shadow-[0_0_50px_rgba(30,215,96,0.25)] overflow-hidden">
                  {/* TRIP PHOTOS IN THE BACKGROUND */}
                  {backgroundPhotoUrls.length > 0 && (
                    <div className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
                      <div
                        className={`grid h-full w-full opacity-50 sm:opacity-60 contrast-110 saturate-110 gap-1 p-1 ${
                          backgroundPhotoUrls.length === 1
                            ? "grid-cols-1 grid-rows-1"
                            : backgroundPhotoUrls.length === 2
                            ? "grid-cols-2 grid-rows-1"
                            : backgroundPhotoUrls.length <= 4
                            ? "grid-cols-2 grid-rows-2"
                            : backgroundPhotoUrls.length <= 6
                            ? "grid-cols-3 grid-rows-2"
                            : backgroundPhotoUrls.length <= 8
                            ? "grid-cols-4 grid-rows-2"
                            : "grid-cols-4 grid-rows-3"
                        }`}
                      >
                        {backgroundPhotoUrls.map((url, idx) => (
                          <div key={idx} className="relative h-full w-full min-h-[50px] overflow-hidden rounded-md bg-white/5">
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={url}
                              alt=""
                              className="h-full w-full object-cover transform scale-105"
                            />
                          </div>
                        ))}
                      </div>
                      {/* Dark gradient overlay over background photos for contrast */}
                      <div className="absolute inset-0 bg-gradient-to-b from-black/60 via-black/75 to-black/88" />
                    </div>
                  )}

                  {/* FOREGROUND POSTER CONTENT */}
                  <div className="relative z-10 flex flex-col w-full">
                    {/* Top Branding Strip */}
                    <div className="flex items-center justify-between border-b border-white/15 pb-3">
                      <div className="flex items-center gap-2">
                        <SoundwaveEqualizer className="h-3.5 text-[#1ed760]" />
                        <span className="text-[11px] sm:text-xs font-black tracking-widest uppercase text-[#1ed760]">
                          Waypoint • Official Wrapped Card
                        </span>
                      </div>
                      <span className="rounded-full bg-[#1ed760] text-black px-2.5 py-0.5 text-[10px] font-black uppercase tracking-wider">
                        Verified Recap
                      </span>
                    </div>

                    <h2 className="mt-4 text-3xl sm:text-5xl font-black text-white tracking-tight leading-tight">
                      {trip.name || "Your Journey"}
                    </h2>
                    <p className="mt-1 text-sm sm:text-base font-bold text-[#ffe869]">
                      {typeof trip.destinationSummary === "string" && trip.destinationSummary
                        ? trip.destinationSummary
                        : "Memories for a Lifetime"}
                    </p>

                    {/* Persona Pill */}
                    <div className="mt-4 flex justify-center">
                      <WrappedSticker color="bg-[#ff007f]" rotate="-rotate-1">
                        <span>{travelerPersona?.emoji ?? "🧭"}</span>
                        <span>{travelerPersona?.title ?? "The Soulful Explorer"}</span>
                      </WrappedSticker>
                    </div>

                    {/* Key Stat Badges Grid */}
                    <div className="mt-5 grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-left">
                      <div className="rounded-xl bg-white/5 p-3 border border-white/10 shadow-[3px_3px_0px_rgba(0,0,0,0.8)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-white/50">
                          Duration
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#1ed760]">
                          {daysCount || 1} Days
                        </div>
                        <div className="text-[10px] text-[#1ed760]/90 font-bold">
                          {formatBenchmarkBadge("length", lengthBench?.percentile)}
                        </div>
                      </div>

                      <div className="rounded-xl bg-white/5 p-3 border border-white/10 shadow-[3px_3px_0px_rgba(0,0,0,0.8)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-white/50">
                          Stops
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#00f0ff]">
                          {completedCount > 0 ? `${completedCount} Done` : `${totalStops} Visited`}
                        </div>
                        <div className="text-[10px] text-[#00f0ff]/90 font-bold">
                          {formatBenchmarkBadge("activities", activityBench?.percentile)}
                        </div>
                      </div>

                      <div className="rounded-xl bg-white/5 p-3 border border-white/10 shadow-[3px_3px_0px_rgba(0,0,0,0.8)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-white/50">
                          Distance
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#ffe869]">
                          {distanceKm != null && distanceKm > 0 ? `${distanceKm} km` : "Curated"}
                        </div>
                        <div className="text-[10px] text-[#ffe869]/90 font-bold">
                          {distanceKm != null && distanceKm > 0
                            ? formatBenchmarkBadge("distance", distanceBench?.percentile)
                            : "Road Horizon"}
                        </div>
                      </div>

                      <div className="rounded-xl bg-white/5 p-3 border border-white/10 shadow-[3px_3px_0px_rgba(0,0,0,0.8)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-white/50">
                          Memories
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#ff007f]">
                          {photos?.length || 0} Photos
                        </div>
                        <div className="text-[10px] text-[#ff007f]/90 font-bold">Shared Album</div>
                      </div>
                    </div>

                    {/* TOP 5 RATED LOCATIONS */}
                    <div className="mt-5 text-left">
                      <div className="text-[10px] sm:text-xs font-black uppercase tracking-wider text-[#1ed760] mb-2.5 flex items-center justify-between">
                        <div className="flex items-center gap-1.5">
                          <SoundwaveEqualizer className="h-2.5 text-[#1ed760]" />
                          <span>Top 5 Rated Locations</span>
                        </div>
                        <span className="text-white/50 text-[10px] font-bold">Your Standout Spots</span>
                      </div>

                      <div className="flex flex-col gap-1.5">
                        {topRatedLocations.map((loc, idx) => (
                          <div
                            key={idx}
                            className="flex items-center justify-between rounded-xl bg-white/5 border border-white/10 px-3.5 py-2 transition-all hover:bg-white/10 hover:border-[#1ed760]/40"
                          >
                            <div className="flex items-center gap-3 min-w-0">
                              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#1ed760] text-black font-black text-[11px]">
                                {idx + 1}
                              </span>
                              <span className="truncate text-xs sm:text-sm font-bold text-white">
                                {loc.name}
                              </span>
                            </div>
                            <div className="flex items-center gap-1 shrink-0 ml-2">
                              <span className="text-xs font-black text-[#ffe869]">
                                {loc.stars != null ? loc.stars.toFixed(1) : "5.0"}
                              </span>
                              <span className="text-xs text-[#ffe869]">★</span>
                              {loc.isReviewed ? (
                                <span className="hidden sm:inline text-[9px] uppercase font-bold text-white/40 ml-1">
                                  Reviewed
                                </span>
                              ) : (
                                <span className="hidden sm:inline text-[9px] uppercase font-bold text-emerald-400/80 ml-1">
                                  Top Pick
                                </span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Superlative Titles Awarded */}
                    <div className="mt-4 text-left">
                      <div className="text-[10px] font-black uppercase tracking-wider text-[#ffe869] mb-2 flex items-center gap-1.5">
                        <SoundwaveEqualizer className="h-2.5 text-[#ffe869]" />
                        Badges & Superlatives Earned:
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {superlatives.map((sup, idx) => {
                          const label =
                            typeof sup === "string"
                              ? sup
                              : (sup as any)?.title || (sup as any)?.name || "The Modern Nomad";
                          return (
                            <span
                              key={idx}
                              className="inline-flex items-center gap-1 rounded-sm bg-[#ffe869] text-black px-2.5 py-1 text-xs font-black uppercase tracking-wider shadow-[2px_2px_0px_rgba(0,0,0,0.9)]"
                            >
                              🏅 {label}
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Finale Action Buttons */}
                <div className="mt-5 flex w-full flex-col gap-2.5">
                  <div className="flex flex-col sm:flex-row gap-2.5">
                    <button
                      type="button"
                      onClick={handleSharePhoto}
                      disabled={isGeneratingPhoto}
                      className="flex-1 rounded-full bg-[#1ed760] py-4 text-sm font-black text-black uppercase tracking-wider shadow-[0_0_30px_rgba(30,215,96,0.35)] hover:bg-[#1fdf64] hover:scale-[1.01] active:scale-95 transition-all cursor-pointer flex items-center justify-center gap-2 disabled:opacity-70"
                    >
                      {isGeneratingPhoto ? (
                        <>
                          <span className="h-4 w-4 animate-spin rounded-full border-2 border-black border-t-transparent" />
                          <span>Generating Photo...</span>
                        </>
                      ) : photoSharedMessage ? (
                        <span>{photoSharedMessage}</span>
                      ) : (
                        <>
                          <span>📸</span>
                          <span>Share Finale Photo</span>
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      onClick={handleDownloadPhoto}
                      disabled={isGeneratingPhoto}
                      className="rounded-full bg-white/10 hover:bg-white/20 py-4 px-6 text-xs sm:text-sm font-black text-white uppercase tracking-wider border border-white/15 transition-all cursor-pointer flex items-center justify-center gap-1.5 disabled:opacity-70"
                      title="Save image file to device"
                    >
                      <span>💾</span>
                      <span>Save Image</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* BOTTOM CONTROLS & SLIDE DOTS */}
        <div className="relative z-20 flex items-center justify-between p-4 sm:p-6 w-full max-w-4xl mx-auto text-xs text-white/60">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              if (activeSlide === finaleSlideIndex) {
                if (onClose) onClose();
                else router.push(`/trip-album?id=${encodeURIComponent(trip.id)}`);
              } else {
                prevSlide();
              }
            }}
            disabled={activeSlide === 0}
            className={`flex items-center gap-1 rounded-lg px-2.5 py-1 transition-colors ${
              activeSlide === finaleSlideIndex
                ? "font-bold text-emerald-400 hover:bg-emerald-500/10"
                : "hover:bg-white/10 disabled:opacity-30 disabled:pointer-events-none"
            }`}
          >
            {activeSlide === finaleSlideIndex ? "← Back to Trip Hub" : "← Back"}
          </button>

          <div className="flex gap-1.5">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className={`h-1.5 rounded-full transition-all duration-300 ${
                  idx === activeSlide ? "w-6 bg-white" : "w-1.5 bg-white/30"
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
            className="flex items-center gap-1 rounded-lg px-2.5 py-1 hover:bg-white/10 transition-colors font-bold text-white/90"
          >
            {activeSlide < totalSlides - 1 ? "Next →" : "Replay ↻"}
          </button>
        </div>

        {/* SHARE TO INSTAGRAM & SOCIAL SERVICES MODAL */}
        <WrappedShareModal
          isOpen={isShareModalOpen}
          onClose={() => setIsShareModalOpen(false)}
          blob={shareBlob}
          tripName={trip.name}
          daysCount={daysCount}
          totalStops={totalStops}
          onDownloaded={() => {
            setPhotoSharedMessage("✓ Image Saved!");
            setTimeout(() => setPhotoSharedMessage(null), 3000);
          }}
          onMessage={(msg) => {
            setPhotoSharedMessage(msg);
            setTimeout(() => setPhotoSharedMessage(null), 3000);
          }}
        />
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
      () => active && setSrc(null)
    );
    return () => {
      active = false;
    };
  }, [tripId, photo.id]);

  if (!src) {
    return (
      <div className="mt-4 rounded-xl bg-white/5 border border-white/10 p-8 text-center text-sm font-bold text-white/80 shadow-[4px_4px_0px_rgba(0,0,0,0.85)]">
        📷 Shared group photos preserved forever in your album
      </div>
    );
  }

  return (
    <div className="mt-4 overflow-hidden rounded-xl border-2 border-white/20 shadow-[6px_6px_0px_rgba(0,0,0,0.9)] aspect-video relative transform hover:scale-[1.01] transition-transform">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={photo.caption || "Trip moment"} className="h-full w-full object-cover" />
      {photo.caption && (
        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent p-3 text-xs text-white truncate font-bold">
          &ldquo;{photo.caption}&rdquo;
        </div>
      )}
    </div>
  );
}

function WrappedGalleryItem({ tripId, photo }: { tripId: string; photo: AlbumPhoto }) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    albumImage(tripId, photo.id, "thumb").then(
      (url) => active && setSrc(url),
      () => active && setSrc(null)
    );
    return () => {
      active = false;
    };
  }, [tripId, photo.id]);

  if (!src) {
    return (
      <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-white/5 border border-white/10 flex items-center justify-center text-xs text-white/50 animate-pulse">
        📷
      </div>
    );
  }

  return (
    <div className="group relative aspect-square w-full overflow-hidden rounded-xl border border-white/20 bg-black/40 shadow-[4px_4px_0px_rgba(0,0,0,0.8)] transition-transform hover:scale-[1.03]">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt={photo.caption || photo.location?.name || "Trip photo"}
        className="h-full w-full object-cover"
        loading="lazy"
      />
      {photo.caption && (
        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/50 to-transparent p-1.5 text-[10px] text-white truncate font-bold opacity-0 group-hover:opacity-100 transition-opacity">
          &ldquo;{photo.caption}&rdquo;
        </div>
      )}
    </div>
  );
}

function WrappedGalleryGrid({ tripId, photos }: { tripId: string; photos: AlbumPhoto[] }) {
  if (photos.length === 0) {
    return (
      <div className="mt-4 rounded-xl bg-white/5 border border-white/10 p-8 text-center text-sm font-bold text-white/80 shadow-[4px_4px_0px_rgba(0,0,0,0.85)]">
        📷 Shared group photos preserved forever in your album
      </div>
    );
  }

  if (photos.length === 1) {
    return <WrappedPhotoPreview tripId={tripId} photo={photos[0]} />;
  }

  const gridColsClass =
    photos.length === 2
      ? "grid-cols-2 max-w-md"
      : photos.length <= 4
      ? "grid-cols-2 sm:grid-cols-2 max-w-lg"
      : "grid-cols-2 sm:grid-cols-3 max-w-xl";

  return (
    <div className="mt-4 w-full flex flex-col items-center">
      <div
        className={`grid ${gridColsClass} gap-2.5 w-full max-h-[380px] overflow-y-auto p-1.5 rounded-2xl border border-white/10 bg-black/40 backdrop-blur-sm shadow-[6px_6px_0px_rgba(0,0,0,0.9)]`}
      >
        {photos.map((photo) => (
          <WrappedGalleryItem key={photo.id} tripId={tripId} photo={photo} />
        ))}
      </div>
      <div className="mt-2 text-[10px] font-bold text-white/50 uppercase tracking-wider">
        Showing all {photos.length} captured memories
      </div>
    </div>
  );
}

interface WrappedShareModalProps {
  isOpen: boolean;
  onClose: () => void;
  blob: Blob | null;
  tripName: string;
  daysCount: number;
  totalStops: number;
  onDownloaded?: () => void;
  onMessage?: (msg: string) => void;
}

function WrappedShareModal({
  isOpen,
  onClose,
  blob,
  tripName,
  daysCount,
  totalStops,
  onDownloaded,
  onMessage,
}: WrappedShareModalProps) {
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    setPreviewUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [blob]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    if (isOpen) {
      window.addEventListener("keydown", handleKeyDown);
    }
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const safeName = (tripName || "trip").replace(/[^a-zA-Z0-9_-]/g, "_");
  const filename = `${safeName}-wrapped.png`;

  const handleDownload = () => {
    if (!blob) return;
    const url = previewUrl || URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setCopyStatus("✓ Image downloaded to device!");
    setTimeout(() => setCopyStatus(null), 3500);
    if (onDownloaded) onDownloaded();
  };

  const handleCopy = async () => {
    if (!blob) return;
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof ClipboardItem !== "undefined") {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        setCopyStatus("✓ Image copied to clipboard!");
        setTimeout(() => setCopyStatus(null), 3500);
        if (onMessage) onMessage("✓ Photo copied to clipboard!");
        return;
      }
    } catch {
      // Fallback
    }
    handleDownload();
  };

  const handleInstagram = async () => {
    await handleCopy();
    handleDownload();
    setCopyStatus("✓ Copied & downloaded! Ready to paste into your Instagram Story.");
    setTimeout(() => {
      window.open("https://www.instagram.com", "_blank", "noopener,noreferrer");
    }, 450);
  };

  const handleSystemShare = async () => {
    if (!blob) return;
    const file = new File([blob], filename, { type: "image/png" });
    if (typeof navigator !== "undefined" && navigator.canShare && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({
          files: [file],
          title: `${tripName} • Waypoint Wrapped`,
          text: `Check out our Trip Wrapped for ${tripName}!`,
        });
        setCopyStatus("✓ Shared!");
        setTimeout(() => setCopyStatus(null), 3000);
        return;
      } catch (err: unknown) {
        if (err instanceof Error && err.name === "AbortError") return;
      }
    }
    handleCopy();
  };

  const handleTwitter = () => {
    const text = encodeURIComponent(
      `Just wrapped our journey: ${tripName}! 🗺️✨ ${daysCount} days, ${totalStops} curated stops.\n\n#WaypointWrapped #Travel #RoadTrip`
    );
    window.open(`https://twitter.com/intent/tweet?text=${text}`, "_blank", "noopener,noreferrer");
  };

  const handleWhatsApp = () => {
    const text = encodeURIComponent(
      `Here is our Trip Wrapped recap for ${tripName}! 🗺️ ${daysCount} days, ${totalStops} curated stops. Created on Waypoint.`
    );
    window.open(`https://api.whatsapp.com/send?text=${text}`, "_blank", "noopener,noreferrer");
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/85 backdrop-blur-md animate-fadeIn"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full max-w-lg rounded-3xl border-2 border-[#1ed760]/60 bg-[#0a0f0d] p-5 sm:p-7 shadow-[0_0_50px_rgba(30,215,96,0.3)] text-white">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 pb-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#1ed760] text-black font-black text-sm">
              📤
            </span>
            <div>
              <h3 className="text-base sm:text-lg font-black tracking-tight text-white leading-tight">
                Share Trip Wrapped
              </h3>
              <p className="text-[11px] font-bold text-[#1ed760] uppercase tracking-wider">
                Post to Instagram, Stories & Chats
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-full bg-white/10 text-white/80 hover:bg-white/20 hover:text-white transition-colors font-bold text-sm cursor-pointer"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {/* Thumbnail Preview Banner */}
        {previewUrl && (
          <div className="mt-4 flex items-center gap-3.5 rounded-2xl bg-white/5 border border-white/10 p-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={previewUrl}
              alt="Wrapped Preview"
              className="h-20 w-12 object-cover rounded-lg border border-white/20 shadow-md shrink-0"
            />
            <div className="min-w-0 flex-1 text-left">
              <div className="text-sm font-black text-white truncate">{tripName}</div>
              <div className="text-xs text-white/60 font-bold mt-0.5">
                {daysCount} Days • {totalStops} Stops
              </div>
              <div className="text-[10px] text-[#1ed760] font-black uppercase tracking-wider mt-1">
                ✓ 1080 × 1920 HD Story Card Ready
              </div>
            </div>
          </div>
        )}

        {/* Status Toast */}
        {copyStatus && (
          <div className="mt-3 rounded-xl bg-[#1ed760]/20 border border-[#1ed760] p-2.5 text-center text-xs font-black text-[#1ed760] animate-pulse">
            {copyStatus}
          </div>
        )}

        {/* Share Options Grid */}
        <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-left">
          {/* 1. Instagram */}
          <button
            type="button"
            onClick={handleInstagram}
            className="sm:col-span-2 group flex items-center justify-between rounded-2xl bg-gradient-to-r from-[#833ab4] via-[#fd1d1d] to-[#fcb045] p-3.5 text-white font-black shadow-md hover:scale-[1.01] transition-transform cursor-pointer"
          >
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/20 text-lg">
                📸
              </span>
              <div>
                <div className="text-sm font-black flex items-center gap-1.5">
                  <span>Instagram Story & Feed</span>
                  <span className="rounded-full bg-white/30 text-[9px] px-2 py-0.5 uppercase tracking-wider">
                    Stories Ready
                  </span>
                </div>
                <div className="text-[10px] text-white/80 font-bold">
                  Copies photo & opens Instagram to post
                </div>
              </div>
            </div>
            <span className="text-base group-hover:translate-x-1 transition-transform">→</span>
          </button>

          {/* 2. System Share Sheet */}
          <button
            type="button"
            onClick={handleSystemShare}
            className="flex items-center gap-2.5 rounded-2xl bg-white/10 hover:bg-white/15 border border-white/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">📲</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-white">System Share</div>
              <div className="text-[10px] text-white/60 font-bold truncate">AirDrop, Apps, Messages</div>
            </div>
          </button>

          {/* 3. Copy Image */}
          <button
            type="button"
            onClick={handleCopy}
            className="flex items-center gap-2.5 rounded-2xl bg-white/10 hover:bg-white/15 border border-white/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">📋</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-white">Copy Photo</div>
              <div className="text-[10px] text-white/60 font-bold truncate">Paste to DMs or chats</div>
            </div>
          </button>

          {/* 4. Download Image */}
          <button
            type="button"
            onClick={handleDownload}
            className="flex items-center gap-2.5 rounded-2xl bg-white/10 hover:bg-white/15 border border-white/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">💾</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-white">Save Image</div>
              <div className="text-[10px] text-white/60 font-bold truncate">Download HD PNG file</div>
            </div>
          </button>

          {/* 5. WhatsApp */}
          <button
            type="button"
            onClick={handleWhatsApp}
            className="flex items-center gap-2.5 rounded-2xl bg-[#25D366]/20 hover:bg-[#25D366]/30 border border-[#25D366]/40 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">💬</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-[#25D366]">WhatsApp</div>
              <div className="text-[10px] text-white/60 font-bold truncate">Send recap to chat</div>
            </div>
          </button>

          {/* 6. X (Twitter) */}
          <button
            type="button"
            onClick={handleTwitter}
            className="sm:col-span-2 flex items-center justify-between rounded-2xl bg-white/5 hover:bg-white/10 border border-white/10 p-3 transition-colors cursor-pointer"
          >
            <div className="flex items-center gap-2.5">
              <span className="text-base font-black">𝕏</span>
              <div className="text-xs font-black text-white">Post on X (Twitter)</div>
            </div>
            <span className="text-xs font-bold text-white/40">Share highlights →</span>
          </button>
        </div>
      </div>
    </div>
  );
}
