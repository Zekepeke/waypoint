"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { albumImage } from "@/lib/albumPhoto";
import PlaceImage from "@/components/PlaceImage";
import type {
  AlbumPhoto,
  BenchmarkPercentile,
  JournalEntry,
  TripResponse,
  TripWorkspace,
  TripWrappedBenchmark,
} from "@/lib/api";
import { mostFavorited, type PlaceReviews, type TravelState, type TripReviews } from "@/lib/travel";
import type { WrappedSpending } from "@/components/wrapped/wrappedSnapshot";
import { selectSlides } from "@/components/wrapped/selectSlides";
import {
  board,
  busiestCheckoffDay,
  drivenDistance,
  flownDistance,
  groupReviewExtremes,
  journalTotals,
  mostJournaledDay,
  personalReviewExtremes,
  photographedPlaces,
  reviewedPlaces,
  type BoardEntry,
} from "@/components/wrapped/wrappedStats";

const SLIDE_DURATION_MS = 7500;

/**
 * PERSIST_WRAPPED_TO_FIRESTORE toggle:
 * When false (default): Wrapped recalculates and picks its middle slides (up to 8) each time the recap is opened.
 * When true: Wrapped would keep the slides picked on first launch (not built yet).
 */
export const PERSIST_WRAPPED_TO_FIRESTORE = false;

interface TripWrappedStoryProps {
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos?: AlbumPhoto[];
  travel?: TravelState | null;
  reviews?: PlaceReviews | null;
  /** The trip's journal entries (most journaled day, words written). */
  journal?: JournalEntry[];
  /** The traveler's trips (only their dates are read), for their own averages. */
  userTrips?: Pick<TripResponse, "startDate" | "endDate">[];
  /** What the group actually spent, from the expenses logged on the trip (null: nothing was logged). */
  spending?: WrappedSpending | null;
  /** The members' ratings of the trip, with each one's favorite activity. */
  tripReviews?: TripReviews | null;
  currentUserId?: string;
  currentUsername?: string;
  onClose?: () => void;
}

interface StoryCardCandidate {
  id: string;
  /** How interesting it is for this trip (selectSlides picks the highest). */
  score: number;
  /** What it's about: no more than three slides on one topic, while others are left. */
  topics: string[];
  theme: string;
  render: () => React.ReactNode;
}

/** Waypoint's mark on a story: a dotted route between two stops and a pin (it moves, slowly). */
function RouteMotif({ className = "h-4 text-[#a9c98f]" }: { className?: string }) {
  return (
    <svg className={`${className} w-auto shrink-0`} viewBox="0 0 42 16" fill="none" aria-hidden="true">
      <path d="M3 12 C 10 2, 16 14, 23 7 S 32 3, 36 7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"
        strokeDasharray="2.5 3" className="wp-wrapped-route" />
      <circle cx="3" cy="12" r="2.3" fill="currentColor" />
      <circle cx="23" cy="7" r="1.7" fill="currentColor" opacity="0.65" />
      <path d="M38 1.5a3.2 3.2 0 0 1 3.2 3.2c0 2.3-3.2 5.3-3.2 5.3s-3.2-3-3.2-5.3A3.2 3.2 0 0 1 38 1.5z" fill="currentColor" />
    </svg>
  );
}

/** Faint topographic contour lines behind every slide: a map's texture, in the slide's own colour. */
function ContourTexture() {
  return (
    <svg className="pointer-events-none absolute inset-0 h-full w-full text-[#f8f5ec] opacity-[0.06]" viewBox="0 0 400 800"
      preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <path key={`a${i}`} stroke="currentColor" strokeWidth="1"
          d={`M${-40 + i * 6} ${120 + i * 26} C ${60 + i * 8} ${40 + i * 30}, ${170 - i * 4} ${210 - i * 6}, ${260 + i * 6} ${130 + i * 24} S ${400 + i * 4} ${60 + i * 34}, ${460} ${150 + i * 22}`} />
      ))}
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <ellipse key={`b${i}`} cx="300" cy="610" rx={30 + i * 26} ry={18 + i * 17} stroke="currentColor" strokeWidth="1"
          transform={`rotate(${-18 + i * 3} 300 610)`} />
      ))}
      {[0, 1, 2, 3].map((i) => (
        <ellipse key={`c${i}`} cx="70" cy="460" rx={22 + i * 20} ry={14 + i * 12} stroke="currentColor" strokeWidth="1"
          transform={`rotate(${24 - i * 4} 70 460)`} />
      ))}
    </svg>
  );
}

/**
 * A slide's label, as a luggage tag: a punched hole, small caps, a dashed stitch around it, set at a slight angle.
 */
function WrappedSticker({
  children,
  color = "bg-[#a9c98f]",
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
      className={`wp-wrapped-sticker inline-flex items-center gap-2 rounded-md ${color} py-1 pl-2 pr-3 text-[11px] sm:text-xs font-bold uppercase tracking-[0.14em] text-[#16291f] outline-1 outline-offset-2 outline-dashed outline-[#f8f5ec]/35 shadow-[0_8px_22px_rgba(6,16,11,0.4)] transform ${rotate} ${className}`}
    >
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#16291f]/45" aria-hidden="true" />
      {children}
    </div>
  );
}

/** A middle slide's frame: its tag, a line under it, then its content. */
function SlideFrame({
  sticker,
  stickerColor,
  rotate,
  kicker,
  kickerClass,
  children,
}: {
  sticker: React.ReactNode;
  stickerColor: string;
  rotate: string;
  kicker: string;
  kickerClass: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center text-center w-full">
      <WrappedSticker color={stickerColor} rotate={rotate}>{sticker}</WrappedSticker>
      <p className={`mt-4 text-xs sm:text-sm font-semibold tracking-[0.18em] uppercase ${kickerClass}`}>{kicker}</p>
      <RouteMotif className={`mt-2 h-3 opacity-60 ${kickerClass}`} />
      {children}
    </div>
  );
}

/** A slide's big number, with its unit, in Waypoint's display face. */
function BigStat({ value, unit, unitClass }: { value: React.ReactNode; unit?: string; unitClass: string }) {
  return (
    <div className="wp-wrapped-display mt-2 text-7xl sm:text-9xl font-bold tracking-[-0.045em] text-[#f8f5ec] leading-none">
      {value} {unit && <span className={`text-3xl sm:text-5xl font-semibold tracking-tight ${unitClass}`}>{unit}</span>}
    </div>
  );
}

/** Where a slide's details sit: a postcard, with a dashed inner border like a stamp's. */
function Panel({ borderClass, children }: { borderClass: string; children: React.ReactNode }) {
  return (
    <div className={`relative mt-5 w-full rounded-2xl border ${borderClass} bg-[#f8f5ec]/[0.07] p-5 shadow-[0_18px_40px_rgba(6,16,11,0.45)] backdrop-blur-md`}>
      <span className="pointer-events-none absolute inset-1.5 rounded-xl border border-dashed border-[#f8f5ec]/[0.12]" aria-hidden="true" />
      <div className="relative">{children}</div>
    </div>
  );
}

/** A figure on a slide, as a ticket stub: notched at both sides. */
function StatTile({ label, value, valueClass, note }: { label: string; value: string; valueClass: string; note?: string }) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-[#f8f5ec]/[0.12] bg-[#f8f5ec]/[0.06] px-3 py-2.5 sm:px-3.5 sm:py-3">
      <span className="absolute left-0 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[#0b1711]/80" aria-hidden="true" />
      <span className="absolute right-0 top-1/2 h-3 w-3 translate-x-1/2 -translate-y-1/2 rounded-full bg-[#0b1711]/80" aria-hidden="true" />
      <div className="text-[10px] uppercase font-semibold tracking-[0.16em] text-[#f8f5ec]/55">{label}</div>
      <div className={`wp-wrapped-display text-xl sm:text-2xl font-bold tracking-tight ${valueClass}`}>{value}</div>
      {note && <div className="mt-0.5 text-[10px] font-semibold text-[#f8f5ec]/65">{note}</div>}
    </div>
  );
}

function Bar({ percent, barClass }: { percent: number; barClass: string }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-[#f8f5ec]/10">
      <div className={`h-full rounded-full ${barClass} transition-all duration-700`} style={{ width: `${Math.max(4, Math.min(100, percent))}%` }} />
    </div>
  );
}

/** A date on the boarding pass: "Jun 1, 2026". */
function passDate(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/**
 * Formats a benchmark percentile consistently into an intuitive, accurate ranking badge.
 * Fixes contradictory labels (e.g. Prevents displaying "Top 80%" on a short getaway that is shorter than 80% of trips).
 */
export function formatBenchmarkBadge(
  metric: "length" | "cost" | "activities" | "distance",
  percentile?: number | null
): string {
  if (percentile == null) return "";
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
 * with background trip photos collage, top 5 rated spots, persona badge, key statistics and, when the group logged
 * its costs, what was spent beside the plan's estimate.
 */

/** What the share image says about the trip's cost: the traveler's share of what was spent, beside the estimate. */
export interface PosterSpending {
  /** The plan's estimate per traveler (null when the plan has none). */
  estimatedUsd: number | null;
  /** The traveler's share of the costs logged. */
  spentUsd: number;
  /** Every logged cost, everyone's together. */
  groupUsd: number;
  travelers: number;
}

/** "$180 under the estimate", "$40 over the estimate", "Right on the estimate"; null without an estimate. */
export function estimateVerdict(spentUsd: number, estimatedUsd: number | null): string | null {
  if (estimatedUsd == null) return null;
  const usd = (n: number) => `$${Math.round(n).toLocaleString()}`;
  const versus = spentUsd - estimatedUsd;
  if (Math.abs(versus) < Math.max(1, estimatedUsd * 0.02)) return "Right on the estimate";
  return versus < 0 ? `${usd(-versus)} under the estimate` : `${usd(versus)} over the estimate`;
}
/** Waypoint's faces for the share image: the ones the page loaded (next/font gives them its own names). */
function canvasFonts(): { display: string; body: string } {
  const fallback = { display: "'Bricolage Grotesque', system-ui, sans-serif", body: "Figtree, system-ui, sans-serif" };
  if (typeof window === "undefined" || typeof getComputedStyle !== "function") return fallback;
  const css = getComputedStyle(document.documentElement);
  const display = css.getPropertyValue("--font-bricolage").trim();
  const body = css.getPropertyValue("--font-figtree").trim();
  return { display: display ? `${display}, sans-serif` : fallback.display, body: body ? `${body}, sans-serif` : fallback.body };
}

export async function generateWrappedFinaleImage({
  tripName,
  destinationSummary,
  travelerPersona,
  daysCount,
  totalStops,
  completedCount,
  distanceKm,
  flownKm = null,
  photosCount,
  lengthPercentile,
  activityPercentile,
  distancePercentile,
  superlatives,
  topRatedLocations: allTopRated,
  backgroundPhotoUrls,
  spending = null,
}: {
  tripName: string;
  destinationSummary: string;
  travelerPersona: { title: string; emoji: string; tagline: string };
  daysCount: number;
  totalStops: number;
  completedCount: number;
  distanceKm: number | null;
  /** Every flight of the trip (the way home included), km: shown for distance when there's no driving distance. */
  flownKm?: number | null;
  photosCount: number;
  lengthPercentile?: number;
  activityPercentile?: number;
  distancePercentile?: number;
  superlatives: string[];
  topRatedLocations: { name: string; stars: number; count: number; isReviewed: boolean }[];
  backgroundPhotoUrls: string[];
  /** What was spent, when the group logged its costs: a band under the stats. */
  spending?: PosterSpending | null;
}): Promise<Blob | null> {
  if (typeof document === "undefined") return null;
  // With the spending band, a place fewer in the top rated, so the card still fits the image.
  const topRatedLocations = spending ? allTopRated.slice(0, 4) : allTopRated;
  const canvas = document.createElement("canvas");
  const width = 1080;
  const height = 1920;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const { display: DISPLAY, body: BODY } = canvasFonts();

  function drawRoundRect(x: number, y: number, w: number, h: number, r: number) {
    if (!ctx) return;
    // Not in every browser's canvas (nor jsdom's): drawn by hand below without it.
    const canvasCtx = ctx as CanvasRenderingContext2D & { roundRect?: CanvasRenderingContext2D["roundRect"] };
    if (typeof canvasCtx.roundRect === "function") {
      ctx.beginPath();
      canvasCtx.roundRect(x, y, w, h, r);
      ctx.closePath();
      return;
    }
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  // 1. Base background: Waypoint's pine, darkening to night
  const bg = ctx.createLinearGradient(0, 0, 0, height);
  bg.addColorStop(0, "#1a3a2d");
  bg.addColorStop(0.4, "#12291f");
  bg.addColorStop(0.75, "#0f2219");
  bg.addColorStop(1, "#08120d");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  // 2. Warm light: the sun up one corner, terracotta low in the other
  const radial1 = ctx.createRadialGradient(900, 200, 50, 900, 200, 650);
  radial1.addColorStop(0, "rgba(232, 199, 106, 0.26)");
  radial1.addColorStop(1, "rgba(232, 199, 106, 0)");
  ctx.fillStyle = radial1;
  ctx.fillRect(0, 0, width, height);

  const radial2 = ctx.createRadialGradient(180, 1500, 50, 180, 1500, 750);
  radial2.addColorStop(0, "rgba(224, 122, 79, 0.24)");
  radial2.addColorStop(1, "rgba(224, 122, 79, 0)");
  ctx.fillStyle = radial2;
  ctx.fillRect(0, 0, width, height);

  // A map's contour lines over it, faintly
  ctx.save();
  ctx.strokeStyle = "rgba(248, 245, 236, 0.06)";
  ctx.lineWidth = 2;
  for (let i = 0; i < 9; i++) {
    ctx.beginPath();
    ctx.moveTo(-60, 260 + i * 70);
    ctx.bezierCurveTo(260 + i * 20, 80 + i * 80, 520 - i * 10, 520 - i * 14, 760 + i * 16, 300 + i * 66);
    ctx.bezierCurveTo(900 + i * 10, 200 + i * 80, 1020, 160 + i * 90, 1140, 330 + i * 60);
    ctx.stroke();
  }
  for (let i = 0; i < 6; i++) {
    ctx.beginPath();
    ctx.ellipse(820, 1560, 70 + i * 62, 42 + i * 40, -0.3 + i * 0.05, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();

  // 3. Draw Background Trip Photos Collage (sampled throughout the trip)
  if (backgroundPhotoUrls.length > 0) {
    ctx.save();
    ctx.globalAlpha = 0.42;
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
    photoOverlay.addColorStop(0, "rgba(6, 16, 11, 0.45)");
    photoOverlay.addColorStop(0.5, "rgba(11, 23, 17, 0.58)");
    photoOverlay.addColorStop(1, "rgba(8, 18, 13, 0.76)");
    ctx.fillStyle = photoOverlay;
    ctx.fillRect(0, 0, width, height);
  }

  // 4. Pre-measure content height to size and center the card container perfectly
  const cardW = width - 100; // 980px
  const cardX = 50;
  const pad = 48;
  const maxTitleW = cardW - pad * 2;

  ctx.font = `900 52px ${DISPLAY}`;
  const words = tripName.split(" ");
  let titleLinesCount = 1;
  let testLine = "";
  for (let i = 0; i < words.length; i++) {
    const test = testLine + words[i] + " ";
    if (ctx.measureText(test).width > maxTitleW && i > 0) {
      titleLinesCount++;
      testLine = words[i] + " ";
    } else {
      testLine = test;
    }
  }

  const titleBlockH = titleLinesCount * 60;
  const destH = 45;
  const personaH = travelerPersona.tagline ? 78 : 44;
  const statsH = 130;
  const spendH = spending ? 116 + 28 : 0; // the band and the gap above it
  const topLocHeaderH = topRatedLocations.length > 0 ? 36 : 0;
  const topLocRowsH = topRatedLocations.length * 78;
  const badgesHeaderH = superlatives.length > 0 ? 32 : 0;
  const badgesH = superlatives.length > 0 ? 46 : 0;
  const footerH = 36;

  // Sum of section heights + gaps + card padding (top 50 + bottom 40)
  const totalContentH =
    84 + // header branding strip & divider
    32 + // gap
    titleBlockH +
    destH +
    24 + // gap
    personaH +
    32 + // gap
    statsH +
    spendH +
    40 + // gap
    topLocHeaderH +
    topLocRowsH +
    32 + // gap
    badgesHeaderH +
    badgesH +
    40 + // gap
    footerH +
    48; // bottom padding

  const cardH = Math.min(height - 120, Math.max(1260, totalContentH));
  const cardY = Math.max(60, Math.round((height - cardH) / 2));

  // The card: a postcard, with a dashed edge inside its border
  ctx.save();
  ctx.fillStyle = "rgba(18, 41, 31, 0.9)";
  ctx.strokeStyle = "rgba(248, 245, 236, 0.3)";
  ctx.lineWidth = 2.5;
  drawRoundRect(cardX, cardY, cardW, cardH, 36);
  ctx.fill();
  ctx.stroke();
  if (typeof ctx.setLineDash === "function") ctx.setLineDash([10, 9]);
  ctx.strokeStyle = "rgba(248, 245, 236, 0.16)";
  ctx.lineWidth = 2;
  drawRoundRect(cardX + 14, cardY + 14, cardW - 28, cardH - 28, 26);
  ctx.stroke();
  if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
  ctx.restore();

  // 5. Header Branding Strip
  ctx.fillStyle = "#e8c76a";
  ctx.font = `800 24px ${DISPLAY}`;
  ctx.textAlign = "left";
  ctx.fillText("WAYPOINT • OFFICIAL WRAPPED CARD", cardX + pad, cardY + 60);

  // Waypoint's mark: a dotted route between two stops, and a pin
  const mx = cardX + cardW - pad - 92;
  const my = cardY + 52;
  ctx.save();
  ctx.strokeStyle = "#e8c76a";
  ctx.fillStyle = "#e8c76a";
  ctx.lineWidth = 3;
  ctx.lineCap = "round";
  if (typeof ctx.setLineDash === "function") ctx.setLineDash([5, 7]);
  ctx.beginPath();
  ctx.moveTo(mx, my + 8);
  ctx.bezierCurveTo(mx + 24, my - 16, mx + 40, my + 20, mx + 62, my - 2);
  ctx.stroke();
  if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
  ctx.beginPath();
  ctx.arc(mx, my + 8, 5, 0, Math.PI * 2);
  ctx.fill();
  ctx.beginPath();
  ctx.arc(mx + 82, my - 8, 9, Math.PI, 0);
  ctx.lineTo(mx + 82, my + 12);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  // Divider line
  ctx.strokeStyle = "rgba(248, 245, 236, 0.18)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cardX + pad, cardY + 84);
  ctx.lineTo(cardX + cardW - pad, cardY + 84);
  ctx.stroke();

  // 6. Trip Title & Destination
  ctx.fillStyle = "#f8f5ec";
  ctx.font = `900 52px ${DISPLAY}`;
  ctx.textAlign = "left";

  let curY = cardY + 155;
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
  ctx.fillStyle = "#e8c76a";
  ctx.font = `700 26px ${BODY}`;
  const dest = destinationSummary || "";
  ctx.fillText(dest, cardX + pad, curY);

  // 7. Persona Sticker
  curY += 32;
  const personaText = `${travelerPersona.emoji} ${travelerPersona.title.toUpperCase()}`;
  ctx.font = `900 20px ${DISPLAY}`;
  const pillW = ctx.measureText(personaText).width + 36;
  const pillH = 44;
  ctx.save();
  ctx.fillStyle = "#e07a4f";
  drawRoundRect(cardX + pad, curY, pillW, pillH, 8);
  ctx.fill();
  ctx.fillStyle = "#16291f";
  ctx.fillText(personaText, cardX + pad + 18, curY + 29);
  ctx.restore();

  if (travelerPersona.tagline) {
    ctx.fillStyle = "rgba(248, 245, 236, 0.72)";
    ctx.font = `600 18px ${BODY}`;
    ctx.fillText(travelerPersona.tagline, cardX + pad, curY + pillH + 24);
    curY += 28;
  }

  // 8. Key Stats 4-Grid
  curY += pillH + 40;
  const gridW = cardW - pad * 2;
  const colH = 130;

  // Only stats the trip has: a road distance, else the flight's, else no distance tile at all.
  const distanceStat =
    distanceKm != null && distanceKm > 0
      ? { val: `${distanceKm.toLocaleString()} km`, top: distancePercentile != null ? formatBenchmarkBadge("distance", distancePercentile) : "Driven" }
      : flownKm != null && flownKm > 0
      ? { val: `${flownKm.toLocaleString()} km`, top: "Flown" }
      : null;
  const allStats = [
    {
      label: "DURATION",
      val: `${daysCount} Days`,
      color: "#a9c98f",
      top: formatBenchmarkBadge("length", lengthPercentile),
    },
    {
      label: "STOPS",
      val: completedCount > 0 ? `${completedCount} Done` : `${totalStops} Planned`,
      color: "#8ec5bd",
      top: formatBenchmarkBadge("activities", activityPercentile),
    },
    distanceStat && { label: "DISTANCE", val: distanceStat.val, color: "#e8c76a", top: distanceStat.top },
    {
      label: "MEMORIES",
      val: `${photosCount} Photos`,
      color: "#e07a4f",
      top: "Shared Album",
    },
  ];
  const stats = allStats.filter((st): st is NonNullable<typeof st> => Boolean(st));
  const colW = (gridW - (stats.length - 1) * 16) / stats.length;

  stats.forEach((st, i) => {
    const bx = cardX + pad + i * (colW + 16);
    ctx.save();
    ctx.fillStyle = "rgba(248, 245, 236, 0.06)";
    ctx.strokeStyle = "rgba(248, 245, 236, 0.12)";
    ctx.lineWidth = 1.5;
    drawRoundRect(bx, curY, colW, colH, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "rgba(248, 245, 236, 0.5)";
    ctx.font = `900 13px ${DISPLAY}`;
    ctx.fillText(st.label, bx + 16, curY + 30);

    ctx.fillStyle = st.color;
    ctx.font = `900 24px ${DISPLAY}`;
    ctx.fillText(st.val, bx + 16, curY + 72);

    ctx.fillStyle = st.color;
    ctx.font = `700 13px ${BODY}`;
    ctx.fillText(st.top, bx + 16, curY + 105);
    ctx.restore();
  });

  // 8b. What was spent: the traveler's share, the plan's estimate, and the group's total
  curY += colH;
  if (spending) {
    curY += 28;
    const bandH = 116;
    const bandX = cardX + pad;
    ctx.save();
    ctx.fillStyle = "rgba(232, 199, 106, 0.08)";
    ctx.strokeStyle = "rgba(232, 199, 106, 0.45)";
    ctx.lineWidth = 1.5;
    drawRoundRect(bandX, curY, gridW, bandH, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#e8c76a";
    ctx.font = `900 15px ${DISPLAY}`;
    ctx.textAlign = "left";
    ctx.fillText("💸 WHAT THE TRIP COST", bandX + 20, curY + 30);
    const verdict = estimateVerdict(spending.spentUsd, spending.estimatedUsd);
    if (verdict) {
      ctx.fillStyle = spending.estimatedUsd != null && spending.spentUsd <= spending.estimatedUsd ? "#a9c98f" : "#e7a08c";
      ctx.font = `800 15px ${DISPLAY}`;
      ctx.textAlign = "right";
      ctx.fillText(verdict, bandX + gridW - 20, curY + 30);
      ctx.textAlign = "left";
    }

    const usd = (n: number) => `$${Math.round(n).toLocaleString()}`;
    const cols = [
      { label: "YOU SPENT", val: usd(spending.spentUsd), color: "#e8c76a" },
      spending.estimatedUsd != null && { label: "ESTIMATED", val: usd(spending.estimatedUsd), color: "#f8f5ec" },
      spending.travelers > 1 && { label: `GROUP TOTAL · ${spending.travelers}`, val: usd(spending.groupUsd), color: "#f8f5ec" },
    ].filter((c): c is { label: string; val: string; color: string } => Boolean(c));
    const colWidth = (gridW - 40) / cols.length;
    cols.forEach((c, i) => {
      const x = bandX + 20 + i * colWidth;
      ctx.fillStyle = "rgba(248, 245, 236, 0.5)";
      ctx.font = `900 12px ${DISPLAY}`;
      ctx.fillText(c.label, x, curY + 62);
      ctx.fillStyle = c.color;
      ctx.font = `900 28px ${DISPLAY}`;
      ctx.fillText(c.val, x, curY + 96);
    });
    ctx.restore();
    curY += bandH;
  }

  // 9. TOP RATED LOCATIONS (only places the trip's members reviewed; none, no section)
  curY += 48;
  if (topRatedLocations.length > 0) {
    ctx.fillStyle = "#a9c98f";
    ctx.font = `900 22px ${DISPLAY}`;
    ctx.fillText("⭐ TOP RATED LOCATIONS", cardX + pad, curY);

    ctx.fillStyle = "rgba(248, 245, 236, 0.5)";
    ctx.font = `700 15px ${BODY}`;
    ctx.textAlign = "right";
    ctx.fillText("As you reviewed them", cardX + cardW - pad, curY);
    ctx.textAlign = "left";
    curY += 18;
  }
  const rowH = 68;
  topRatedLocations.forEach((loc, idx) => {
    const rowY = curY + idx * (rowH + 10);
    ctx.save();
    ctx.fillStyle = "rgba(248, 245, 236, 0.05)";
    ctx.strokeStyle = "rgba(248, 245, 236, 0.1)";
    ctx.lineWidth = 1.5;
    drawRoundRect(cardX + pad, rowY, gridW, rowH, 16);
    ctx.fill();
    ctx.stroke();

    // Number Badge (green circle)
    const badgeX = cardX + pad + 28;
    const badgeY = rowY + rowH / 2;
    ctx.fillStyle = "#a9c98f";
    ctx.beginPath();
    ctx.arc(badgeX, badgeY, 15, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#16291f";
    ctx.font = `900 15px ${DISPLAY}`;
    ctx.textAlign = "center";
    ctx.fillText(String(idx + 1), badgeX, badgeY + 5);

    // Location Name
    ctx.fillStyle = "#f8f5ec";
    ctx.font = `700 20px ${BODY}`;
    ctx.textAlign = "left";
    let nameText = loc.name;
    const maxNameW = gridW - 240;
    while (ctx.measureText(nameText).width > maxNameW && nameText.length > 5) {
      nameText = nameText.slice(0, -4) + "...";
    }
    ctx.fillText(nameText, cardX + pad + 56, badgeY + 6);

    // Star Rating
    ctx.fillStyle = "#e8c76a";
    ctx.font = `900 18px ${DISPLAY}`;
    ctx.textAlign = "right";
    const starStr = `${loc.stars.toFixed(1)} ★`;
    ctx.fillText(starStr, cardX + cardW - pad - 20, badgeY + 6);
    ctx.restore();
  });

  // 10. Superlatives / Badges (only the ones earned; none, no section)
  curY += topRatedLocations.length * (rowH + 10) + 40;
  ctx.fillStyle = "#e8c76a";
  ctx.font = `900 18px ${DISPLAY}`;
  ctx.textAlign = "left";
  if (superlatives.length > 0) ctx.fillText("🏅 BADGES & SUPERLATIVES EARNED", cardX + pad, curY);

  curY += 18;
  let supX = cardX + pad;
  superlatives.slice(0, 4).forEach((sup) => {
    const badgeText = `🏅 ${sup}`;
    ctx.font = `900 16px ${DISPLAY}`;
    const bW = ctx.measureText(badgeText).width + 28;
    const bH = 38;

    if (supX + bW > cardX + cardW - pad) {
      supX = cardX + pad;
      curY += bH + 10;
    }

    ctx.save();
    ctx.fillStyle = "#e8c76a";
    drawRoundRect(supX, curY, bW, bH, 6);
    ctx.fill();
    ctx.fillStyle = "#16291f";
    ctx.fillText(badgeText, supX + 14, curY + 25);
    ctx.restore();

    supX += bW + 12;
  });

  // 11. Footer Branding
  ctx.fillStyle = "rgba(248, 245, 236, 0.45)";
  ctx.font = `700 16px ${BODY}`;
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
  journal = [],
  userTrips = [],
  spending = null,
  tripReviews = null,
  currentUserId,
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
  // The poster made for sharing, and a URL of it for the share sheet's preview (made with it, revoked with the next).
  const [share, setShare] = useState<{ blob: Blob; url: string } | null>(null);
  const shareUrl = useRef<string | null>(null);
  useEffect(() => () => {
    if (shareUrl.current) URL.revokeObjectURL(shareUrl.current);
  }, []);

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
            const actImg = act.imageUrl;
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

  const allActivities = useMemo(() => plan?.days?.flatMap((d) => d.activities ?? []) ?? [], [plan]);

  // What the plan comes to for one traveler: the plan's own total, else the trip's stored one. Null when neither is
  // known (never an estimate made up here).
  const actualCostUsd = useMemo<number | null>(() => {
    const planTotal = plan?.budget?.totalUsd;
    if (typeof planTotal === "number" && planTotal > 0) return planTotal;
    const tripCost = (trip as { costUsd?: number | null }).costUsd;
    return typeof tripCost === "number" && tripCost > 0 ? tripCost : null;
  }, [plan, trip]);

  const targetBudgetUsd = trip.preferences?.budget ?? null;
  // What was actually spent, from the expenses the group logged: the traveler's own share, and everyone's together.
  const spentUsd = spending ? spending.myShareCents / 100 : null;
  const groupSpentUsd = spending ? spending.groupCents / 100 : null;
  const posterSpending = useMemo<PosterSpending | null>(
    () => (spending && spentUsd != null && groupSpentUsd != null
      ? { estimatedUsd: actualCostUsd, spentUsd, groupUsd: groupSpentUsd, travelers: spending.travelers }
      : null),
    [spending, spentUsd, groupSpentUsd, actualCostUsd],
  );
  // The members' favorite activities: the one most of them picked, and the traveler's own pick.
  const fanFavorite = useMemo(() => mostFavorited(tripReviews), [tripReviews]);
  const myFavorite = tripReviews?.mine?.favoriteName ? tripReviews.mine : null;
  const totalStops = allActivities.length || plan?.stops?.length || trip.stops?.length || 0;
  const stopsPerDay = (totalStops / daysCount).toFixed(1);

  // The traveler's own averages across their trips (when they have more than this one)
  const userStats = useMemo(() => {
    if (!userTrips || userTrips.length <= 1) return null;
    const lengths = userTrips.map((t) =>
      Math.max(1, Math.round((new Date(t.endDate).getTime() - new Date(t.startDate).getTime()) / 86_400_000) + 1)
    );
    return {
      totalTrips: userTrips.length,
      userAvgLength: lengths.reduce((a, b) => a + b, 0) / lengths.length,
      isLongestTrip: daysCount >= Math.max(...lengths),
    };
  }, [userTrips, daysCount]);

  // Check-offs, reviews and the journal
  const checkoffs = useMemo(() => travel?.checkoffs ?? [], [travel]);
  const completedCount = checkoffs.length;
  const completionRate = totalStops > 0 ? Math.min(100, Math.round((completedCount / totalStops) * 100)) : null;
  const reviewsList = useMemo(() => reviews?.reviews ?? [], [reviews]);
  const totalReviews = reviewsList.length;
  const avgRating =
    totalReviews > 0 ? (reviewsList.reduce((sum, r) => sum + r.stars, 0) / totalReviews).toFixed(1) : null;

  // The whole drive (a round trip's way home included) and each day's share; every flight, the way home included.
  const driven = useMemo(() => drivenDistance(trip, plan, workspace.route), [trip, plan, workspace.route]);
  const distanceKm = driven?.km ?? null;
  const flown = useMemo(() => flownDistance(trip), [trip]);

  // Platform benchmarks: only ones with a real platform average to compare against
  const benchmarksMap = benchmark?.benchmarks ?? {};
  const realBench = (b: BenchmarkPercentile | undefined) => (b && b.platformAverage > 0 ? b : undefined);
  const lengthBench = realBench(benchmarksMap["length"]);
  const costBench = realBench(benchmarksMap["cost"]);
  const activityBench = realBench(benchmarksMap["activities"]);
  const distanceBench = realBench(benchmarksMap["distance"]);
  const photoBench = realBench(benchmarksMap["photos"]);

  const superlatives = useMemo(
    () =>
      (Array.isArray(benchmark?.superlatives) ? benchmark.superlatives : []).filter(
        (s): s is string => typeof s === "string" && s.trim().length > 0
      ),
    [benchmark]
  );

  // Who is on the trip, and whether it's a group trip: more than one member, or more than one person's photos,
  // check-offs or reviews. Group slides only ever show for one.
  const members = useMemo(() => trip.tripMembers ?? {}, [trip.tripMembers]);
  const myUid = currentUserId;
  const groupTrip = useMemo(() => {
    const people = new Set<string>([
      ...Object.values(members).map((m) => m.userId).filter((u): u is string => Boolean(u)),
      ...photos.map((p) => p.uploadedBy),
      ...checkoffs.map((c) => c.checkedBy),
      ...reviewsList.map((r) => r.uid),
    ].filter(Boolean));
    return people.size > 1;
  }, [members, photos, checkoffs, reviewsList]);

  // Category breakdown ("Your Top Genres"), from the plan's activities only
  const { topCategories, travelerPersona } = useMemo(() => {
    const categoryCounts: Record<string, { count: number; label: string; icon: string }> = {};
    allActivities.forEach((act) => {
      let label = "Hidden Gems";
      let icon = "✨";
      const c = (act.category || "").toLowerCase();
      if (act.isMeal || ["restaurant", "food", "cafe", "bar", "bakery", "dining"].some((k) => c.includes(k))) {
        label = "Food & Dining";
        icon = "🍜";
      } else if (["museum", "historic", "monument", "heritage", "art", "church"].some((k) => c.includes(k))) {
        label = "Culture & History";
        icon = "🏛️";
      } else if (["park", "nature", "beach", "trail", "mountain", "garden", "lake"].some((k) => c.includes(k))) {
        label = "Nature & Outdoors";
        icon = "🌲";
      } else if (["shop", "market", "mall", "bazaar"].some((k) => c.includes(k))) {
        label = "Markets & Shopping";
        icon = "🛍️";
      } else if (["view", "landmark", "attraction", "square"].some((k) => c.includes(k))) {
        label = "Landmarks & Vistas";
        icon = "📍";
      }
      categoryCounts[label] ??= { count: 0, label, icon };
      categoryCounts[label].count += 1;
    });
    const total = Math.max(1, Object.values(categoryCounts).reduce((sum, c) => sum + c.count, 0));
    const top = Object.values(categoryCounts)
      .sort((a, b) => b.count - a.count)
      .slice(0, 4)
      .map((c) => ({ ...c, percent: Math.round((c.count / total) * 100) }));

    const topCategoryLabel = top[0]?.label ?? "";
    let persona = {
      title: "The Soulful Explorer",
      emoji: "🧭",
      tagline: "Led by curiosity and wanderlust, soaking in every moment.",
    };
    if (completionRate != null && completionRate >= 85 && completedCount >= 4) {
      persona = { title: "The Completionist Cartographer", emoji: "🏆", tagline: "Precision execution — turning every planned pin into reality." };
    } else if (photos.length >= 8 || (photoBench?.percentile ?? 0) >= 75) {
      persona = { title: "The Shutterbug Storyteller", emoji: "📸", tagline: "Every golden hour framed, every sunset preserved." };
    } else if (topCategoryLabel.includes("Food")) {
      persona = { title: "The Culinary Connoisseur", emoji: "🍜", tagline: "Your tastebuds steered the journey." };
    } else if (topCategoryLabel.includes("Nature")) {
      persona = { title: "The Wilderness Seeker", emoji: "🌲", tagline: "Sunlit trails and scenic vistas called your name." };
    } else if (topCategoryLabel.includes("Culture")) {
      persona = { title: "The Heritage Collector", emoji: "🏛️", tagline: "Uncovering architecture, ancient stones, and local lore." };
    } else if (topCategoryLabel.includes("Shopping")) {
      persona = { title: "The Urban Flâneur", emoji: "🌆", tagline: "Master of the city stroll." };
    } else if (Number(stopsPerDay) >= 3.5) {
      persona = { title: "The High-Velocity Voyager", emoji: "⚡", tagline: "Full throttle from sunrise to midnight." };
    } else if (Number(stopsPerDay) <= 1.8 && daysCount >= 3 && totalStops > 0) {
      persona = { title: "The Slow Travel Purist", emoji: "☕", tagline: "Zero rushing, infinite atmosphere." };
    } else if (distanceKm != null && distanceKm > 400) {
      persona = { title: "The Open-Road Nomad", emoji: "🏎️", tagline: "Windows down, open asphalt ahead." };
    } else if (actualCostUsd != null && costBench && costBench.percentile <= 25) {
      persona = { title: "The Budget Mastermind", emoji: "🏷️", tagline: "Big experiences on a small budget." };
    }
    return { topCategories: top, travelerPersona: persona };
  }, [allActivities, totalStops, daysCount, stopsPerDay, distanceKm, completionRate, completedCount, photos.length, photoBench, actualCostUsd, costBench]);

  // Reviews: the traveler's own best and worst, and (on a group trip) what the group agreed on
  const personalReviews = useMemo(
    () => personalReviewExtremes(reviewsList, myUid, groupTrip),
    [reviewsList, myUid, groupTrip]
  );
  const groupReviews = useMemo(
    () => (groupTrip ? groupReviewExtremes(reviewsList) : { best: null, worst: null }),
    [reviewsList, groupTrip]
  );

  // A reviewed place's spot on the map and photo, from the plan (null when the plan doesn't have it)
  const placeInfo = useCallback(
    (name: string) => {
      const norm = name.trim().toLowerCase();
      const act = allActivities.find((a) => a.name?.trim().toLowerCase() === norm);
      return act ? { lat: act.location?.lat ?? null, lng: act.location?.lng ?? null, imageUrl: act.imageUrl ?? null } : null;
    },
    [allActivities]
  );
  const photoOf = useCallback(
    (name: string) => {
      const norm = name.trim().toLowerCase();
      return photos.find((p) => p.location?.name?.trim().toLowerCase() === norm) ?? null;
    },
    [photos]
  );

  const photoPlaces = useMemo(() => photographedPlaces(photos), [photos]);
  const busiestDay = useMemo(() => busiestCheckoffDay(checkoffs), [checkoffs]);
  const journalDay = useMemo(() => mostJournaledDay(journal), [journal]);
  const journalStats = useMemo(() => journalTotals(journal), [journal]);
  const diningCount = useMemo(
    () =>
      allActivities.filter((act) => {
        const c = (act.category || "").toLowerCase();
        return act.isMeal || ["restaurant", "food", "cafe", "bar", "dining"].some((k) => c.includes(k));
      }).length,
    [allActivities]
  );

  // The finale's top rated places: only ones the trip's members reviewed, with their real average
  const topRatedLocations = useMemo(
    () =>
      reviewedPlaces(reviewsList)
        .sort((a, b) => b.average - a.average || b.count - a.count)
        .slice(0, 5)
        .map((p) => ({ name: p.name, stars: p.average, count: p.count, isReviewed: true })),
    [reviewsList]
  );

  // Group boards: who did how much, from who actually did it (a board needs two or more people on it)
  const groupBoards = useMemo(() => {
    if (!groupTrip) return null;
    const photoBoard = board(photos.map((p) => ({ uid: p.uploadedBy, username: p.uploadedByUsername })), members, myUid);
    const checkoffBoard = board(checkoffs.map((c) => ({ uid: c.checkedBy, username: c.checkedByUsername })), members, myUid);
    const reviewBoard = board(reviewsList.map((r) => ({ uid: r.uid, username: r.username, stars: r.stars })), members, myUid);
    return { photos: photoBoard, checkoffs: checkoffBoard, reviews: reviewBoard };
  }, [groupTrip, photos, checkoffs, reviewsList, members, myUid]);

  // Each member's part in the trip, and what they led (the squad roles slide)
  const squad = useMemo(() => {
    if (!groupBoards) return [];
    const leaderOf = (b: BoardEntry[]) => (b.length >= 2 && b[0].count > (b[1]?.count ?? 0) ? b[0].uid : null);
    const leaders = {
      photos: leaderOf(groupBoards.photos),
      checkoffs: leaderOf(groupBoards.checkoffs),
      reviews: leaderOf(groupBoards.reviews),
    };
    const people = new Map<string, { uid: string; name: string; isMe: boolean; photos: number; checkoffs: number; reviews: number }>();
    for (const [kind, entries] of Object.entries(groupBoards) as [keyof typeof groupBoards, BoardEntry[]][]) {
      for (const e of entries) {
        const person = people.get(e.uid) ?? { uid: e.uid, name: e.name, isMe: e.isMe, photos: 0, checkoffs: 0, reviews: 0 };
        person[kind] = e.count;
        people.set(e.uid, person);
      }
    }
    return [...people.values()]
      .map((p) => ({
        ...p,
        role:
          leaders.photos === p.uid
            ? "📸 Top photographer"
            : leaders.checkoffs === p.uid
            ? "⚡ Most stops checked off"
            : leaders.reviews === p.uid
            ? "✍️ Most reviews"
            : null,
      }))
      .sort((a, b) => Number(b.isMe) - Number(a.isMe) || b.photos + b.checkoffs + b.reviews - (a.photos + a.checkoffs + a.reviews));
  }, [groupBoards]);

  // EVERY SLIDE THE TRIP HAS REAL DATA FOR, in the story's order. A slide whose data is missing or too thin isn't
  // added at all; selectSlides then picks the most interesting MAX_MIDDLE_SLIDES, a few topics at most each.
  const candidateCards: StoryCardCandidate[] = useMemo(() => {
    const list: StoryCardCandidate[] = [];

    // TRIP LENGTH, against the traveler's other trips and the platform when there's something to compare
    {
      const lenPct = lengthBench?.percentile;
      const extreme = lenPct != null && (lenPct >= 70 || lenPct <= 30);
      list.push({
        id: "duration_vs_average",
        score: (lengthBench ? 60 + (extreme ? 20 : 5) : 40) + (userStats ? 10 : 0),
        topics: ["stats"],
        theme: "from-[#13262a] via-[#24484b] to-[#0b1719]",
        render: () => (
          <SlideFrame sticker="JOURNEY LONGEVITY" stickerColor="bg-[#a9c98f]" rotate="-rotate-2" kicker="Your trip, from first day to last" kickerClass="text-[#a9c98f]">
            <BigStat value={daysCount} unit={daysCount === 1 ? "DAY" : "DAYS"} unitClass="text-[#a9c98f]" />
            {(lengthBench || userStats) && (
              <Panel borderClass="border-[#a9c98f]/40">
                <div className="flex items-center justify-between border-b border-[#f8f5ec]/10 pb-2.5">
                  <span className="text-xs font-black uppercase tracking-wider text-[#a9c98f] flex items-center gap-1.5">
                    <RouteMotif className="h-3 text-[#a9c98f]" />
                    LONGEVITY BENCHMARK
                  </span>
                  {lengthBench && (
                    <span className="rounded-full bg-[#a9c98f] text-[#16291f] font-black px-2.5 py-0.5 text-[10px] uppercase">
                      {formatBenchmarkBadge("length", lengthBench.percentile)}
                    </span>
                  )}
                </div>
                <div className={`mt-4 grid ${lengthBench && userStats ? "grid-cols-3" : "grid-cols-2"} gap-2.5 text-left`}>
                  <StatTile label="Your Trip" value={`${daysCount} Days`} valueClass="text-[#a9c98f]" />
                  {userStats && (
                    <StatTile label="Your Avg" value={`${userStats.userAvgLength.toFixed(1)} Days`} valueClass="text-[#a9c98f]" />
                  )}
                  {lengthBench && (
                    <StatTile label="Waypoint Avg" value={`${lengthBench.platformAverage.toFixed(1)} Days`} valueClass="text-[#f8f5ec]" />
                  )}
                </div>
                {lengthBench?.rankMessage && (
                  <p className="mt-4 text-xs font-bold text-[#f8f5ec] text-left">{lengthBench.rankMessage}</p>
                )}
              </Panel>
            )}
          </SlideFrame>
        ),
      });
    }

    // COST: what the plan estimated per traveler, and what was actually spent (the expenses the group logged)
    if (actualCostUsd != null || spentUsd != null) {
      const extreme = costBench != null && (costBench.percentile >= 75 || costBench.percentile <= 25);
      const usd = (n: number) => `$${Math.round(n).toLocaleString()}`;
      // The big number: what the traveler really spent when the group logged it, else the plan's estimate.
      const headline = spentUsd ?? actualCostUsd!;
      const versus = spentUsd != null && actualCostUsd != null ? spentUsd - actualCostUsd : null;
      const versusNote = versus == null ? undefined : estimateVerdict(spentUsd!, actualCostUsd) ?? undefined;
      list.push({
        id: "cost_vs_average",
        score: 65 + (extreme ? 15 : 0) + (targetBudgetUsd != null ? 5 : 0) + (spentUsd != null ? 10 : 0),
        topics: ["stats"],
        theme: "from-[#12291f] via-[#234a39] to-[#0b1711]",
        render: () => (
          <SlideFrame
            sticker={spentUsd != null && actualCostUsd != null ? "ESTIMATED VS. REAL COST" : spentUsd != null ? "WHAT YOU SPENT" : "ESTIMATED ITINERARY COST"}
            stickerColor="bg-[#e8c76a]" rotate="-rotate-1"
            kicker={spentUsd != null ? "What you really spent, from the costs the group logged" : "What your plan came to, per traveler"}
            kickerClass="text-[#e8c76a]">
            <BigStat value={usd(headline)} unitClass="text-[#e8c76a]" />
            <Panel borderClass="border-[#e8c76a]/40">
              {costBench && (
                <div className="flex items-center justify-between border-b border-[#f8f5ec]/10 pb-2.5 mb-4">
                  <span className="text-xs font-black uppercase tracking-wider text-[#e8c76a] flex items-center gap-1.5">
                    <RouteMotif className="h-3 text-[#e8c76a]" />
                    COST BENCHMARK
                  </span>
                  <span className="rounded-full bg-[#e8c76a] text-[#16291f] font-black px-2.5 py-0.5 text-[10px] uppercase">
                    {formatBenchmarkBadge("cost", costBench.percentile)}
                  </span>
                </div>
              )}
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-left">
                {actualCostUsd != null && (
                  <StatTile label="Estimated" value={usd(actualCostUsd)} valueClass={spentUsd != null ? "text-[#f8f5ec]" : "text-[#e8c76a]"}
                    note="The plan, per traveler" />
                )}
                {spentUsd != null && (
                  <StatTile label="Actually spent" value={usd(spentUsd)} valueClass="text-[#e8c76a]"
                    note={versusNote ?? `Your share of ${spending!.expenses} logged ${spending!.expenses === 1 ? "cost" : "costs"}`} />
                )}
                {groupSpentUsd != null && spending!.travelers > 1 && (
                  <StatTile label="Group total" value={usd(groupSpentUsd)} valueClass="text-[#f8f5ec]"
                    note={`${spending!.travelers} travelers`} />
                )}
                <StatTile label="Per Day" value={usd(headline / daysCount)} valueClass="text-[#e8c76a]" />
                {targetBudgetUsd != null && (
                  <StatTile
                    label="Your Budget"
                    value={usd(targetBudgetUsd)}
                    valueClass="text-[#e8c76a]"
                    note={headline <= targetBudgetUsd ? "✓ Within budget" : "Over budget"}
                  />
                )}
                {costBench && (
                  <StatTile label="Waypoint Avg" value={usd(costBench.platformAverage)} valueClass="text-[#f8f5ec]" />
                )}
              </div>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // DRIVEN: a road trip's route
    if (distanceKm != null) {
      list.push({
        id: "highway_odometer",
        score: 75 + (distanceKm > 400 ? 15 : 0),
        topics: ["distance"],
        theme: "from-[#13262a] via-[#24484b] to-[#0b1719]",
        render: () => (
          <SlideFrame sticker="HIGHWAY ODOMETER" stickerColor="bg-[#8ec5bd]" rotate="-rotate-2" kicker="Windows down, endless horizons" kickerClass="text-[#8ec5bd]">
            <BigStat value={distanceKm.toLocaleString()} unit="KM" unitClass="text-[#8ec5bd]" />
            <div className="mt-2 text-base font-black text-[#8ec5bd]">
              {Math.round(distanceKm / 1.609).toLocaleString()} miles on the road{driven?.roundTrip ? " · there and back" : ""}
            </div>
            {driven && driven.days.length > 1 && (
              <Panel borderClass="border-[#8ec5bd]/40">
                <div className="space-y-2 text-left">
                  {driven.days.slice(0, 7).map((d) => (
                    <div key={d.day} className="flex items-center justify-between gap-3 text-sm font-bold text-[#f8f5ec]">
                      <span className="min-w-0 truncate">Day {d.day} · {d.label}</span>
                      <span className="shrink-0 text-[#8ec5bd]">{d.km.toLocaleString()} km</span>
                    </div>
                  ))}
                  {driven.days.length > 7 && (
                    <p className="text-xs text-[#f8f5ec]/60">+ {driven.days.length - 7} more driving days</p>
                  )}
                </div>
              </Panel>
            )}
            {distanceBench && (
              <Panel borderClass="border-[#8ec5bd]/40">
                <div className="grid grid-cols-2 gap-3 text-left">
                  <StatTile label="Your Drive" value={`${distanceKm.toLocaleString()} KM`} valueClass="text-[#8ec5bd]" />
                  <StatTile label="Waypoint Road Avg" value={`${Math.round(distanceBench.platformAverage).toLocaleString()} KM`} valueClass="text-[#f8f5ec]" />
                </div>
                <p className="mt-3 text-xs font-bold text-[#f8f5ec] text-left">
                  {formatBenchmarkBadge("distance", distanceBench.percentile)}
                  {distanceBench.rankMessage ? ` · ${distanceBench.rankMessage}` : ""}
                </p>
              </Panel>
            )}
          </SlideFrame>
        ),
      });
    }

    // FLOWN: the trip's flight, airport to airport
    if (flown) {
      list.push({
        id: "distance_flown",
        score: 80 + (flown.km > 3000 ? 10 : 0),
        topics: ["distance"],
        theme: "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        render: () => (
          <SlideFrame sticker="✈️ AIR MILES" stickerColor="bg-[#a3c8d3]" rotate="rotate-1" kicker="You took to the skies" kickerClass="text-[#a3c8d3]">
            <BigStat value={flown.km.toLocaleString()} unit="KM" unitClass="text-[#a3c8d3]" />
            <div className="mt-2 text-base font-black text-[#a3c8d3]">
              {flown.roundTrip ? "flown there and back" : "flown"} · {Math.round(flown.km / 1.609).toLocaleString()} miles
            </div>
            <Panel borderClass="border-[#a3c8d3]/40">
              <div className="space-y-2 text-left">
                {flown.legs.slice(0, 8).map((leg, i) => (
                  <div key={i} className="flex items-center justify-between text-sm font-bold text-[#f8f5ec]">
                    <span className="font-mono">
                      {leg.from} → {leg.to}
                      <span className="ml-2 font-sans text-[10px] uppercase tracking-wider text-[#f8f5ec]/50">
                        {leg.part === "out" ? "Out" : leg.part === "home" ? "Home" : "Between stops"}
                      </span>
                    </span>
                    <span className="text-[#a3c8d3]">{leg.km.toLocaleString()} km</span>
                  </div>
                ))}
              </div>
              {flown.airline && <p className="mt-3 text-xs text-[#f8f5ec]/70 text-left">Flying {flown.airline}</p>}
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // TRAVEL DNA: what the plan was made of
    if (allActivities.length >= 3) {
      list.push({
        id: "travel_dna",
        score: 77,
        topics: ["plan"],
        theme: "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        render: () => (
          <SlideFrame sticker="YOUR TRAVEL DNA" stickerColor="bg-[#e07a4f]" rotate="rotate-1" kicker="Your trip had its own frequency" kickerClass="text-[#e07a4f]">
            <Panel borderClass="border-[#e07a4f]/50">
              <div className="flex items-center gap-3.5">
                <span className="text-5xl sm:text-6xl">{travelerPersona.emoji}</span>
                <div className="text-left">
                  <div className="text-[10px] font-black uppercase tracking-widest text-[#e07a4f]">Travel Archetype</div>
                  <h3 className="text-2xl sm:text-3xl font-black text-[#f8f5ec] leading-tight">{travelerPersona.title}</h3>
                </div>
              </div>
              <p className="mt-3 text-left text-xs sm:text-sm text-[#f8f5ec]/90 italic border-l-2 border-[#e07a4f] pl-3 py-0.5">
                &ldquo;{travelerPersona.tagline}&rdquo;
              </p>
            </Panel>
            <div className="mt-5 w-full space-y-2">
              {topCategories.map((cat, idx) => (
                <div key={cat.label} className="rounded-xl bg-[#0b1711]/80 border border-[#f8f5ec]/10 p-2.5 sm:p-3">
                  <div className="flex items-center justify-between text-xs sm:text-sm font-bold text-[#f8f5ec] mb-1.5">
                    <span className="flex items-center gap-2">
                      <span className="rounded-sm px-1.5 py-0.5 text-[10px] font-black bg-[#e07a4f] text-[#16291f]">#{idx + 1}</span>
                      <span>{cat.icon}</span>
                      <span className="font-black">{cat.label}</span>
                    </span>
                    <span className="font-black">{cat.count} · {cat.percent}%</span>
                  </div>
                  <Bar percent={cat.percent} barClass="bg-[#e07a4f]" />
                </div>
              ))}
            </div>
          </SlideFrame>
        ),
      });
    }

    // PACE: how full the plan was
    if (totalStops >= 3) {
      list.push({
        id: "pace_vs_average",
        score: 55 + (Number(stopsPerDay) >= 3 ? 15 : 0) + (activityBench ? 5 : 0),
        topics: ["plan"],
        theme: "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        render: () => (
          <SlideFrame sticker="EXPLORATION INTENSITY" stickerColor="bg-[#d6693a]" rotate="rotate-2" kicker="You didn&rsquo;t come to sit still" kickerClass="text-[#e59a62]">
            <BigStat value={totalStops} unit="STOPS" unitClass="text-[#d6693a]" />
            <div className="mt-2 text-base sm:text-lg font-black text-[#e59a62]">{stopsPerDay} planned a day</div>
            {activityBench && (
              <Panel borderClass="border-[#d6693a]/40">
                <p className="text-sm font-bold text-[#f8f5ec]/90 text-left">
                  {formatBenchmarkBadge("activities", activityBench.percentile)}: the average Waypoint trip plans{" "}
                  {activityBench.platformAverage.toFixed(1)} stops.
                </p>
              </Panel>
            )}
          </SlideFrame>
        ),
      });
    }

    // FOOD: the meals and food stops on the plan
    if (diningCount >= 2) {
      list.push({
        id: "culinary_odyssey",
        score: 55 + Math.min(15, diningCount * 2),
        topics: ["plan"],
        theme: "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        render: () => (
          <SlideFrame sticker="🍜 FLAVOR RADAR" stickerColor="bg-[#d6693a]" rotate="-rotate-2" kicker="Your appetite had its own itinerary" kickerClass="text-[#e8ae6e]">
            <BigStat value={diningCount} unit="FOOD STOPS" unitClass="text-[#d6693a]" />
            <div className="mt-2 text-base font-black text-[#e8ae6e]">
              {(diningCount / daysCount).toFixed(1)} a day on your plan
            </div>
          </SlideFrame>
        ),
      });
    }

    // CHECK-INS: stops checked off along the way
    if (completedCount > 0) {
      list.push({
        id: "field_reviews",
        score: 70 + Math.min(15, completedCount),
        topics: ["checkins"],
        theme: "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        render: () => (
          <SlideFrame sticker="FIELD CHECK-INS" stickerColor="bg-[#8ec5bd]" rotate="-rotate-1" kicker="Checked off in the wild" kickerClass="text-[#8ec5bd]">
            <BigStat value={completedCount} unit={completedCount === 1 ? "STOP" : "STOPS"} unitClass="text-[#8ec5bd]" />
            {avgRating && (
              <div className="mt-2 text-sm font-bold text-[#8ec5bd]">
                ⭐ {avgRating} average across {totalReviews} {totalReviews === 1 ? "review" : "reviews"}
              </div>
            )}
          </SlideFrame>
        ),
      });
    }

    if (completionRate != null && completedCount >= 3) {
      list.push({
        id: "checkoff_mastery",
        score: 60 + (completionRate >= 90 ? 20 : completionRate >= 70 ? 10 : 0),
        topics: ["checkins"],
        theme: "from-[#13262a] via-[#24484b] to-[#0b1719]",
        render: () => (
          <SlideFrame sticker="ITINERARY COMPLETION" stickerColor="bg-[#a9c98f]" rotate="-rotate-2" kicker="How much of the plan you lived" kickerClass="text-[#a9c98f]">
            <BigStat value={`${completionRate}%`} unitClass="text-[#a9c98f]" />
            <Panel borderClass="border-[#a9c98f]/40">
              <div className="text-sm text-[#f8f5ec]/90 text-left">
                {completedCount} of {totalStops} planned stops checked off.
              </div>
              <div className="mt-3"><Bar percent={completionRate} barClass="bg-[#a9c98f]" /></div>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    if (busiestDay) {
      list.push({
        id: "busiest_day",
        score: 72 + Math.min(10, busiestDay.names.length),
        topics: ["checkins"],
        theme: "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        render: () => (
          <SlideFrame sticker="⚡ YOUR BIGGEST DAY" stickerColor="bg-[#b9a7d8]" rotate="rotate-1" kicker={`Day ${busiestDay.day} was nonstop`} kickerClass="text-[#b9a7d8]">
            <BigStat value={busiestDay.names.length} unit="STOPS" unitClass="text-[#b9a7d8]" />
            <Panel borderClass="border-[#b9a7d8]/40">
              <ol className="space-y-1.5 text-left text-sm font-bold text-[#f8f5ec]">
                {busiestDay.names.slice(0, 6).map((n, i) => (
                  <li key={i}><span className="text-[#b9a7d8] mr-2">{i + 1}.</span>{n}</li>
                ))}
                {busiestDay.names.length > 6 && <li className="text-[#f8f5ec]/60">and {busiestDay.names.length - 6} more</li>}
              </ol>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // REVIEWS: your best and worst, and the group's
    const reviewSlide = (
      id: string,
      score: number,
      topics: string[],
      theme: string,
      sticker: string,
      kicker: string,
      good: boolean,
      name: string,
      stars: number,
      quote: { text: string; by?: string | null } | null,
      footer: string
    ) => {
      const info = placeInfo(name);
      const photo = photoOf(name);
      const accent = good ? "#e8c76a" : "#d9694f";
      list.push({
        id,
        score,
        topics,
        theme,
        render: () => (
          <SlideFrame sticker={sticker} stickerColor={good ? "bg-[#e8c76a]" : "bg-[#d9694f]"} rotate={good ? "rotate-1" : "rotate-2"} kicker={kicker} kickerClass={good ? "text-[#e8c76a]" : "text-[#d9694f]"}>
            <h2 className="mt-2 text-3xl sm:text-5xl font-black text-[#f8f5ec] leading-tight tracking-tight">{name}</h2>
            {photo ? (
              <div className="mt-4 w-full max-w-md"><WrappedPhotoPreview tripId={trip.id} photo={photo} /></div>
            ) : info ? (
              <div className="mt-4 w-full max-w-md overflow-hidden rounded-2xl border-2 border-[#f8f5ec]/20 aspect-video relative bg-[#0b1711]/50">
                <PlaceImage name={name} lat={info.lat} lng={info.lng} imageUrl={info.imageUrl} className="h-full w-full object-cover" />
              </div>
            ) : null}
            <Panel borderClass={good ? "border-[#e8c76a]/50" : "border-[#d9694f]/50"}>
              <div className="flex items-center justify-between flex-wrap gap-2 border-b border-[#f8f5ec]/10 pb-3">
                <span className="text-sm font-black" style={{ color: accent }}>
                  {"★".repeat(Math.round(stars))}{"☆".repeat(5 - Math.round(stars))}
                  <span className="ml-1.5 text-xs text-[#f8f5ec]">{stars.toFixed(1)} / 5</span>
                </span>
                <span className="text-xs text-[#f8f5ec]/70">{footer}</span>
              </div>
              {quote?.text.trim() && (
                <blockquote className="mt-4 text-base sm:text-lg font-bold text-[#f8f5ec] italic leading-relaxed text-left border-l-4 pl-4 py-1" style={{ borderColor: accent }}>
                  &ldquo;{quote.text.trim()}&rdquo;
                  {quote.by && <span className="block mt-1 not-italic text-xs text-[#f8f5ec]/60">{quote.by}</span>}
                </blockquote>
              )}
            </Panel>
          </SlideFrame>
        ),
      });
    };

    const { best, worst } = personalReviews;
    if (best) {
      reviewSlide("best_review", 90 + (best.text.trim().length > 40 ? 5 : 0), ["reviews"], "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        "⭐ YOUR TOP SPOT", "One spot stole the show", true, best.placeName, best.stars,
        { text: best.text }, best.day ? `Day ${best.day}` : "Your review");
    }
    if (worst) {
      reviewSlide("worst_review", 86, ["reviews"], "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        "😅 THE MISADVENTURE", "Every playlist has a skip", false, worst.placeName, worst.stars,
        { text: worst.text }, worst.day ? `Day ${worst.day}` : "Your review");
    }
    if (groupReviews.best) {
      const p = groupReviews.best;
      const top = [...p.reviews].sort((a, b) => b.stars - a.stars || b.text.length - a.text.length)[0];
      reviewSlide("group_best_review", 88, ["reviews", "group"], "from-[#12291f] via-[#234a39] to-[#0b1711]",
        "🏆 THE GROUP'S FAVORITE", `${p.reviewers} of you agreed`, true, p.name, p.average,
        { text: top.text, by: top.uid === myUid ? "You" : top.username ? `@${top.username}` : null },
        `${p.count} reviews`);
    }
    if (groupReviews.worst) {
      const p = groupReviews.worst;
      const low = [...p.reviews].sort((a, b) => a.stars - b.stars || b.text.length - a.text.length)[0];
      reviewSlide("group_worst_review", 84, ["reviews", "group"], "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        "👎 THE GROUP'S LETDOWN", "The group verdict is in", false, p.name, p.average,
        { text: low.text, by: low.uid === myUid ? "You" : low.username ? `@${low.username}` : null },
        `${p.count} reviews`);
    }

    // FAVORITES: the activity most of the trip picked as their favorite (and the traveler's own pick, if another)
    if (fanFavorite) {
      const pickers = fanFavorite.uids.map((u) =>
        u === myUid ? "You" : `@${tripReviews?.reviews.find((r) => r.uid === u)?.username || "traveler"}`);
      const ownOther = myFavorite && myFavorite.favoriteKey !== fanFavorite.key ? myFavorite : null;
      list.push({
        id: "fan_favorite",
        score: 86 + (fanFavorite.count > 1 ? 6 : 0),
        topics: fanFavorite.count > 1 ? ["reviews", "group"] : ["reviews"],
        theme: "from-[#2a181b] via-[#56303a] to-[#170d10]",
        render: () => (
          <SlideFrame sticker="❤️ FAN FAVORITE" stickerColor="bg-[#e07a4f]" rotate="rotate-1"
            kicker={fanFavorite.count > 1 ? `${fanFavorite.count} of you picked it as the best of the trip` : "Picked as the best of the trip"}
            kickerClass="text-[#e7a08c]">
            <div className="mt-4 text-4xl sm:text-6xl font-black tracking-tight text-[#f8f5ec] leading-tight">{fanFavorite.name}</div>
            {fanFavorite.day != null && <div className="mt-2 text-sm font-bold text-[#f8f5ec]/60">Day {fanFavorite.day}</div>}
            <Panel borderClass="border-[#e07a4f]/40">
              <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">Picked by</div>
              <div className="mt-1 text-base sm:text-lg font-extrabold text-[#e7a08c]">{pickers.join(", ")}</div>
              {ownOther && (
                <div className="mt-3 text-sm font-bold text-[#f8f5ec]/70">
                  Your own favorite: <span className="text-[#f8f5ec]">{ownOther.favoriteName}</span>
                </div>
              )}
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // PHOTOS: the album, where it was shot, and its busiest spot
    if (photos.length >= 3) {
      list.push({
        id: "photo_gallery",
        score: 75 + Math.min(15, Math.floor(photos.length / 2)),
        topics: ["photos"],
        theme: "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        render: () => (
          <SlideFrame sticker="VISUAL MEMORIES" stickerColor="bg-[#c3aedd]" rotate="rotate-2" kicker="Your trip, frame by frame" kickerClass="text-[#c3aedd]">
            <BigStat value={photos.length} unit="PHOTOS" unitClass="text-[#c3aedd]" />
            <WrappedGalleryGrid tripId={trip.id} photos={photos} />
            {photoBench?.rankMessage && (
              <div className="mt-3 text-xs text-[#c3aedd] text-center font-bold">{photoBench.rankMessage}</div>
            )}
          </SlideFrame>
        ),
      });
    }

    if (photoPlaces.length >= 3) {
      list.push({
        id: "places_photographed",
        score: 78 + Math.min(10, photoPlaces.length),
        topics: ["photos"],
        theme: "from-[#13262a] via-[#24484b] to-[#0b1719]",
        render: () => (
          <SlideFrame sticker="🗺️ PHOTO MAP" stickerColor="bg-[#8fc4b0]" rotate="-rotate-1" kicker="Everywhere your camera came along" kickerClass="text-[#8fc4b0]">
            <BigStat value={photoPlaces.length} unit="PLACES" unitClass="text-[#8fc4b0]" />
            <Panel borderClass="border-[#8fc4b0]/40">
              <ul className="space-y-1.5 text-left text-sm font-bold text-[#f8f5ec]">
                {photoPlaces.slice(0, 6).map((p) => (
                  <li key={p.name} className="flex justify-between gap-3">
                    <span className="truncate">📍 {p.name}</span>
                    <span className="shrink-0 text-[#8fc4b0]">{p.count} {p.count === 1 ? "photo" : "photos"}</span>
                  </li>
                ))}
                {photoPlaces.length > 6 && <li className="text-[#f8f5ec]/60">and {photoPlaces.length - 6} more</li>}
              </ul>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    if (photoPlaces[0] && photoPlaces[0].count >= 3) {
      const hotspot = photoPlaces[0];
      list.push({
        id: "photo_hotspot",
        score: 80 + Math.min(10, hotspot.count),
        topics: ["photos"],
        theme: "from-[#2a181b] via-[#56303a] to-[#170d10]",
        render: () => (
          <SlideFrame sticker="📸 SHUTTER MAGNET" stickerColor="bg-[#e07a4f]" rotate="-rotate-1" kicker="Your camera worked overtime here" kickerClass="text-[#e07a4f]">
            <h2 className="mt-2 text-3xl sm:text-5xl font-black text-[#f8f5ec] leading-tight tracking-tight">{hotspot.name}</h2>
            <Panel borderClass="border-[#e07a4f]/50">
              <span className="rounded-full bg-[#e07a4f] text-[#16291f] font-black px-3 py-1 text-xs uppercase tracking-wide">
                {hotspot.count} photos taken here
              </span>
              <WrappedPhotoPreview tripId={trip.id} photo={hotspot.sample} />
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // FINAL THOUGHTS: the traveler's own final journal entry about the trip
    const myFinal = journal.find((e) => e.isFinal && e.createdBy === myUid && e.text.trim());
    if (myFinal) {
      list.push({
        id: "final_thoughts",
        score: 84 + (myFinal.text.trim().length > 80 ? 4 : 0),
        topics: ["journal"],
        theme: "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        render: () => (
          <SlideFrame sticker="🖋️ FINAL THOUGHTS" stickerColor="bg-[#e2b65a]" rotate="-rotate-1"
            kicker="The last page of your journal" kickerClass="text-[#e2b65a]">
            <Panel borderClass="border-[#e2b65a]/40">
              <p className="text-base sm:text-xl font-bold italic leading-relaxed text-[#f8f5ec] whitespace-pre-line">
                &ldquo;{myFinal.text.trim()}&rdquo;
              </p>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    // JOURNAL: the day most written about, and the journal as a whole
    if (journalDay) {
      const excerpt = [...journalDay.entries].sort((a, b) => b.text.length - a.text.length)[0];
      list.push({
        id: "most_journaled_day",
        score: 85,
        topics: ["journal"],
        theme: "from-[#262012] via-[#4a3d1c] to-[#15110a]",
        render: () => (
          <SlideFrame sticker="📓 DEAR DIARY" stickerColor="bg-[#e2b65a]" rotate="rotate-1" kicker="The day you couldn&rsquo;t stop writing" kickerClass="text-[#e2b65a]">
            <BigStat value={`Day ${journalDay.day}`} unitClass="text-[#e2b65a]" />
            <div className="mt-2 text-base font-black text-[#e2b65a]">{journalDay.entries.length} journal entries</div>
            <Panel borderClass="border-[#e2b65a]/40">
              <blockquote className="text-base font-bold text-[#f8f5ec] italic leading-relaxed text-left border-l-4 border-[#e2b65a] pl-4 py-1 line-clamp-6">
                &ldquo;{excerpt.text.trim()}&rdquo;
              </blockquote>
              <div className="mt-2 text-xs text-[#f8f5ec]/60 text-left">
                {excerpt.createdBy === myUid ? "You" : excerpt.createdByUsername ? `@${excerpt.createdByUsername}` : ""}
                {excerpt.location?.name ? ` · ${excerpt.location.name}` : ""}
              </div>
            </Panel>
          </SlideFrame>
        ),
      });
    }

    if (journalStats.entries >= 3) {
      list.push({
        id: "journal_words",
        score: 70 + (journalStats.words >= 300 ? 10 : 0),
        topics: ["journal"],
        theme: "from-[#262012] via-[#4a3d1c] to-[#15110a]",
        render: () => (
          <SlideFrame sticker="✍️ THE STORYTELLER" stickerColor="bg-[#f3e8c0]" rotate="-rotate-2" kicker="Your trip, in your own words" kickerClass="text-[#f3e8c0]">
            <BigStat value={journalStats.words.toLocaleString()} unit="WORDS" unitClass="text-[#f3e8c0]" />
            <div className="mt-2 text-base font-black text-[#f3e8c0]">
              across {journalStats.entries} entries{journalStats.days > 0 ? ` on ${journalStats.days} ${journalStats.days === 1 ? "day" : "days"}` : ""}
            </div>
          </SlideFrame>
        ),
      });
    }

    // THE GROUP: who did what (only on a group trip, and only when two or more people did it)
    const leaderboardSlide = (
      id: string,
      score: number,
      topics: string[],
      theme: string,
      sticker: string,
      kicker: string,
      color: { text: string; bg: string; border: string },
      entries: BoardEntry[],
      unit: (n: number) => string,
      showStars = false
    ) => {
      const total = entries.reduce((s, e) => s + e.count, 0);
      const me = entries.find((e) => e.isMe);
      list.push({
        id,
        score,
        topics,
        theme,
        render: () => (
          <SlideFrame sticker={sticker} stickerColor={color.bg} rotate="-rotate-1" kicker={kicker} kickerClass={color.text}>
            {me && (
              <>
                <BigStat value={me.count} unit={unit(me.count).toUpperCase()} unitClass={color.text} />
                <div className={`mt-2 text-sm sm:text-base font-extrabold ${color.text}`}>
                  {Math.round((me.count / total) * 100)}% of the group&rsquo;s {unit(2)}
                </div>
              </>
            )}
            <Panel borderClass={color.border}>
              <div className="space-y-3 text-left">
                {entries.slice(0, 5).map((m, idx) => {
                  const pct = Math.round((m.count / total) * 100);
                  return (
                    <div key={m.uid} className="space-y-1">
                      <div className="flex justify-between text-xs font-bold text-[#f8f5ec]">
                        <span className={m.isMe ? color.text : "text-[#f8f5ec]/80"}>
                          {idx === 0 ? "🥇" : idx === 1 ? "🥈" : idx === 2 ? "🥉" : "•"} {m.name}
                        </span>
                        <span className="text-[#f8f5ec]/70 font-mono text-[11px]">
                          {m.count} {unit(m.count)}
                          {showStars && m.count > 0 ? ` • ${((m.starsSum ?? 0) / m.count).toFixed(1)}★` : ""} ({pct}%)
                        </span>
                      </div>
                      <Bar percent={pct} barClass={m.isMe ? color.bg : "bg-[#f8f5ec]/40"} />
                    </div>
                  );
                })}
              </div>
            </Panel>
          </SlideFrame>
        ),
      });
    };

    if (groupBoards && groupBoards.photos.length >= 2) {
      leaderboardSlide("group_photo_mvp", 82, ["group", "photos"], "from-[#1c1a2a] via-[#383250] to-[#100f19]",
        "SQUAD SHUTTERBUG", "Who filled the album", { text: "text-[#c993b8]", bg: "bg-[#c993b8]", border: "border-[#c993b8]/40" },
        groupBoards.photos, (n) => (n === 1 ? "photo" : "photos"));
    }
    if (groupBoards && groupBoards.checkoffs.length >= 2) {
      leaderboardSlide("group_checkoffs", 80, ["group", "checkins"], "from-[#13262a] via-[#24484b] to-[#0b1719]",
        "SQUAD TRAILBLAZER", "Who checked off the most", { text: "text-[#7fae7b]", bg: "bg-[#7fae7b]", border: "border-[#7fae7b]/40" },
        groupBoards.checkoffs, (n) => (n === 1 ? "stop" : "stops"));
    }
    if (groupBoards && groupBoards.reviews.length >= 2) {
      leaderboardSlide("group_reviews", 81, ["group", "reviews"], "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        "TASTE ARCHITECT", "The group's critics", { text: "text-[#d4a344]", bg: "bg-[#d4a344]", border: "border-[#d4a344]/40" },
        groupBoards.reviews, (n) => (n === 1 ? "review" : "reviews"), true);
    }
    if (squad.length >= 2 && squad.some((p) => p.role)) {
      list.push({
        id: "group_squad_archetypes",
        score: 83,
        topics: ["group"],
        theme: "from-[#2b1810] via-[#5a2e17] to-[#170c07]",
        render: () => (
          <SlideFrame sticker="SQUAD SUPERLATIVES" stickerColor="bg-[#d9b653]" rotate="-rotate-2" kicker="What everyone brought to the trip" kickerClass="text-[#d9b653]">
            <div className="mt-4 grid w-full grid-cols-1 gap-2.5 text-left">
              {squad.slice(0, 5).map((p) => (
                <div key={p.uid} className={`rounded-xl border p-3 ${p.isMe ? "border-[#d9b653]/50 bg-[#d9b653]/10" : "border-[#f8f5ec]/10 bg-[#f8f5ec]/5"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className={`text-sm font-black ${p.isMe ? "text-[#d9b653]" : "text-[#f8f5ec]"}`}>{p.name}</span>
                    {p.role && (
                      <span className="text-[10px] font-bold uppercase rounded bg-[#d9b653] text-[#16291f] px-1.5 py-0.5">{p.role}</span>
                    )}
                  </div>
                  <div className="mt-1 text-[11px] text-[#f8f5ec]/70">
                    {p.photos} photos · {p.checkoffs} stops checked off · {p.reviews} reviews
                  </div>
                </div>
              ))}
            </div>
          </SlideFrame>
        ),
      });
    }

    return list;
  }, [
    daysCount, lengthBench, userStats, actualCostUsd, spentUsd, groupSpentUsd, spending, costBench, targetBudgetUsd, distanceKm, driven, distanceBench, flown,
    allActivities.length, travelerPersona, topCategories, totalStops, stopsPerDay, activityBench, diningCount,
    completedCount, avgRating, totalReviews, completionRate, busiestDay, personalReviews, groupReviews, placeInfo,
    photoOf, trip.id, myUid, photos, photoBench, photoPlaces, journalDay, journalStats, groupBoards, squad,
    fanFavorite, myFavorite, tripReviews, journal,
  ]);

  // The intro and finale always show; between them, the best MAX_MIDDLE_SLIDES the trip has data for.
  const selectedUniqueCards = useMemo(() => selectSlides(candidateCards), [candidateCards]);

  const uniqueSlidesCount = selectedUniqueCards.length;
  // Total slides = 1 (Intro) + uniqueSlidesCount + 1 (Finale)
  const totalSlides = 1 + uniqueSlidesCount + 1;
  const finaleSlideIndex = totalSlides - 1;

  // Slide themes matching the active slide
  const slideThemes = useMemo(() => {
    const introTheme = "from-[#12291f] via-[#234a39] to-[#0b1711]";
    const finaleTheme = "from-[#12291f] via-[#234a39] to-[#0b1711]";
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
      flownKm: flown?.km ?? null,
      photosCount: photos.length,
      lengthPercentile: lengthBench?.percentile,
      activityPercentile: activityBench?.percentile,
      distancePercentile: distanceBench?.percentile,
      superlatives,
      topRatedLocations,
      backgroundPhotoUrls,
      spending: posterSpending,
    });
  }, [
    posterSpending,
    trip.name,
    trip.destinationSummary,
    travelerPersona,
    daysCount,
    totalStops,
    completedCount,
    distanceKm,
    flown,
    photos.length,
    lengthBench,
    activityBench,
    distanceBench,
    superlatives,
    topRatedLocations,
    backgroundPhotoUrls,
  ]);

  const handleSharePhoto = async () => {
    try {
      setIsGeneratingPhoto(true);
      let blob = await getPosterBlob();
      if (!blob) {
        blob = new Blob(["wrapped-poster"], { type: "image/png" });
      }
      if (shareUrl.current) URL.revokeObjectURL(shareUrl.current);
      const url = URL.createObjectURL(blob);
      shareUrl.current = url;
      setShare({ blob, url });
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
      className="wp-wrapped fixed inset-0 z-50 flex flex-col justify-between overflow-hidden bg-[#0b1711] select-none"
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
            /* Waypoint's type: Figtree for the words, Bricolage Grotesque for titles and big figures. */
            .wp-wrapped { font-family: var(--font-body); }
            .wp-wrapped h1, .wp-wrapped h2, .wp-wrapped h3, .wp-wrapped .wp-wrapped-display,
            .wp-wrapped .text-4xl, .wp-wrapped .text-5xl, .wp-wrapped .text-6xl, .wp-wrapped .text-7xl,
            .wp-wrapped .text-8xl, .wp-wrapped .text-9xl { font-family: var(--font-display); letter-spacing: -0.02em; }
            @keyframes wpWrappedRoute { to { stroke-dashoffset: -11; } }
            .wp-wrapped-route { animation: wpWrappedRoute 1.6s linear infinite; }
            @media (prefers-reduced-motion: reduce) {
              .wrapped-slide-transition, .wp-wrapped-route { animation: none; }
            }
          `,
        }}
      />

      {/* Full screen background canvas */}
      <div
        className={`relative flex h-full w-full flex-col justify-between overflow-hidden bg-gradient-to-b ${slideThemes[activeSlide] ?? slideThemes[0]} text-[#f8f5ec] transition-colors duration-700`}
      >
        {/* A map's contour lines, and warm light: the sun up one corner, terracotta low in the other */}
        <ContourTexture />
        <div className="pointer-events-none absolute -top-48 -right-40 h-[520px] w-[520px] rounded-full bg-[#e8c76a]/[0.13] blur-3xl" />
        <div className="pointer-events-none absolute -bottom-48 -left-40 h-[520px] w-[520px] rounded-full bg-[#e07a4f]/[0.12] blur-3xl" />

        {/* Full screen website background collage on the finale slide */}
        {activeSlide >= totalSlides - 1 && backgroundPhotoUrls.length > 0 && (
          <div className="pointer-events-none absolute inset-0 z-0 overflow-hidden transition-opacity duration-1000">
            <div
              className={`grid h-full w-full opacity-40 sm:opacity-50 contrast-110 saturate-110 gap-1.5 p-1.5 ${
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
                <div key={idx} className="relative h-full w-full min-h-[60px] overflow-hidden rounded-lg bg-[#f8f5ec]/5">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={url}
                    alt=""
                    className="h-full w-full object-cover transform scale-105"
                  />
                </div>
              ))}
            </div>
            {/* Dark gradient overlay over full screen background photos for contrast */}
            <div className="absolute inset-0 bg-gradient-to-b from-[#0b1711]/60 via-[#0b1711]/75 to-[#0b1711]/90 backdrop-blur-[2px]" />
          </div>
        )}

        {/* TOP CONTROLS: Segmented Progress Bars & Header */}
        <div className="relative z-20 flex flex-col gap-3 p-4 sm:p-6 w-full max-w-4xl mx-auto">
          {/* Multi-segment story progress indicators */}
          <div className="flex gap-1.5">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#f8f5ec]/20 backdrop-blur-xs cursor-pointer hover:bg-[#f8f5ec]/30 transition-colors"
                onClick={(e) => {
                  e.stopPropagation();
                  goToSlide(idx);
                }}
              >
                <div
                  className="h-full bg-[#e8c76a] transition-all duration-75"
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
          <div className="flex items-center justify-between text-xs text-[#f8f5ec]/70">
            <div className="flex items-center gap-2">
              <RouteMotif className="h-3.5 text-[#e8c76a]" />
              <span className="wp-wrapped-display text-sm font-bold tracking-tight text-[#f8f5ec]">
                Waypoint <span className="text-[#e8c76a]">Wrapped</span>
              </span>
              <span>•</span>
              <span className="truncate max-w-[200px] sm:max-w-md text-[#f8f5ec]/90 font-semibold">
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
                className="rounded-full bg-[#f8f5ec]/15 px-2.5 py-1 text-[11px] font-bold text-[#f8f5ec] hover:bg-[#f8f5ec]/25 transition-colors"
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
                className="flex h-7 w-7 items-center justify-center rounded-full bg-[#f8f5ec]/15 text-[#f8f5ec]/90 hover:bg-[#f8f5ec]/30 transition-colors font-bold text-xs"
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
            {/* SLIDE 0: THE COVER, a boarding pass for the trip */}
            {activeSlide === 0 && (
              <div className="flex flex-col items-center text-center w-full">
                <WrappedSticker color="bg-[#e8c76a]" rotate="-rotate-2" className="mb-6">
                  <span>Your Year in Journeys</span>
                </WrappedSticker>

                <h1 className="text-5xl sm:text-7xl lg:text-8xl font-bold tracking-tight leading-[0.95] text-[#f8f5ec]">
                  {trip.name}
                </h1>
                {trip.destinationSummary && (
                  <p className="mt-4 text-lg sm:text-2xl font-semibold text-[#e8c76a]">{trip.destinationSummary}</p>
                )}

                {/* The pass: paper, ink, a perforated tear-off */}
                <div className="relative mt-9 w-full max-w-lg overflow-hidden rounded-2xl bg-[#f3eedf] text-left text-[#16291f] shadow-[0_24px_60px_rgba(6,16,11,0.55)]">
                  <div className="flex items-center justify-between bg-[#234a39] px-5 py-2.5 text-[#f8f5ec]">
                    <span className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em]">
                      <RouteMotif className="h-3 text-[#e8c76a]" /> Boarding pass
                    </span>
                    <span className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#f8f5ec]/70">
                      {trip.tripType === "road_trip" ? "Road trip" : "Destination"}
                    </span>
                  </div>
                  <div className="grid grid-cols-[1fr_auto_1fr] items-end gap-3 px-5 pt-4 pb-5">
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#55645a]">Departed</div>
                      <div className="wp-wrapped-display text-2xl font-bold">{passDate(trip.startDate)}</div>
                    </div>
                    <div className="pb-1.5 text-[#b95a2b]">
                      <RouteMotif className="h-4" />
                    </div>
                    <div className="text-right">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#55645a]">Returned</div>
                      <div className="wp-wrapped-display text-2xl font-bold">{passDate(trip.endDate)}</div>
                    </div>
                  </div>
                  {/* the perforation: notches each side and a dashed line between */}
                  <div className="relative mx-5 border-t-2 border-dashed border-[#cdc9b3]" aria-hidden="true">
                    <span className="absolute -left-8 -top-3 h-6 w-6 rounded-full bg-[#12291f]" />
                    <span className="absolute -right-8 -top-3 h-6 w-6 rounded-full bg-[#12291f]" />
                  </div>
                  <div className="grid grid-cols-3 gap-3 px-5 py-4">
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#55645a]">Length</div>
                      <div className="wp-wrapped-display text-lg font-bold">{daysCount} Days</div>
                    </div>
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#55645a]">Stops</div>
                      <div className="wp-wrapped-display text-lg font-bold">{totalStops}</div>
                    </div>
                    <div className="text-right">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#55645a]">Memories</div>
                      <div className="wp-wrapped-display text-lg font-bold">{photos.length} photos</div>
                    </div>
                  </div>
                </div>

                <div className="mt-12 inline-flex items-center gap-2 text-xs sm:text-sm font-semibold text-[#f8f5ec]/70 uppercase tracking-[0.2em] animate-pulse">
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
                <div className="relative w-full rounded-3xl border border-[#f8f5ec]/25 bg-[#12291f]/90 p-5 sm:p-7 backdrop-blur-2xl shadow-[0_30px_80px_rgba(6,16,11,0.6)] overflow-hidden">
                  {/* A postcard's edge: a dashed border inside, and a stamp in the corner */}
                  <span className="pointer-events-none absolute inset-2 rounded-[1.25rem] border border-dashed border-[#f8f5ec]/[0.18]" aria-hidden="true" />
                  <div className="pointer-events-none absolute right-5 top-14 hidden sm:flex h-20 w-16 rotate-6 flex-col items-center justify-center gap-1 rounded-sm border-2 border-dashed border-[#e8c76a]/60 bg-[#e8c76a]/10 text-[#e8c76a]" aria-hidden="true">
                    <RouteMotif className="h-4" />
                    <span className="text-[9px] font-bold uppercase tracking-[0.2em]">Waypoint</span>
                  </div>
                  {/* FOREGROUND POSTER CONTENT */}
                  <div className="relative z-10 flex flex-col w-full">
                    {/* Top Branding Strip */}
                    <div className="flex items-center justify-between border-b border-[#f8f5ec]/15 pb-3">
                      <div className="flex items-center gap-2">
                        <RouteMotif className="h-3.5 text-[#a9c98f]" />
                        <span className="text-[11px] sm:text-xs font-black tracking-widest uppercase text-[#a9c98f]">
                          Waypoint • Official Wrapped Card
                        </span>
                      </div>
                      <span className="rounded-full border border-[#e8c76a]/60 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-[#e8c76a]">
                        Verified Recap
                      </span>
                    </div>

                    <h2 className="mt-4 text-3xl sm:text-5xl font-black text-[#f8f5ec] tracking-tight leading-tight">
                      {trip.name || "Your Journey"}
                    </h2>
                    {typeof trip.destinationSummary === "string" && trip.destinationSummary && (
                      <p className="mt-1 text-sm sm:text-base font-bold text-[#e8c76a]">{trip.destinationSummary}</p>
                    )}

                    {/* Persona Pill */}
                    <div className="mt-4 flex justify-center">
                      <WrappedSticker color="bg-[#e07a4f]" rotate="-rotate-1">
                        <span>{travelerPersona?.emoji ?? "🧭"}</span>
                        <span>{travelerPersona?.title ?? "The Soulful Explorer"}</span>
                      </WrappedSticker>
                    </div>

                    {/* Key Stat Badges Grid */}
                    <div className={`mt-5 grid grid-cols-2 ${distanceKm != null || flown ? "sm:grid-cols-4" : "sm:grid-cols-3"} gap-2.5 text-left`}>
                      <div className="rounded-xl bg-[#f8f5ec]/5 p-3 border border-[#f8f5ec]/10 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">
                          Duration
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#a9c98f]">
                          {daysCount || 1} Days
                        </div>
                        <div className="text-[10px] text-[#a9c98f]/90 font-bold">
                          {formatBenchmarkBadge("length", lengthBench?.percentile)}
                        </div>
                      </div>

                      <div className="rounded-xl bg-[#f8f5ec]/5 p-3 border border-[#f8f5ec]/10 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">
                          Stops
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#8ec5bd]">
                          {completedCount > 0 ? `${completedCount} Done` : `${totalStops} Planned`}
                        </div>
                        <div className="text-[10px] text-[#8ec5bd]/90 font-bold">
                          {formatBenchmarkBadge("activities", activityBench?.percentile)}
                        </div>
                      </div>

                      {(distanceKm != null || flown) && (
                        <div className="rounded-xl bg-[#f8f5ec]/5 p-3 border border-[#f8f5ec]/10 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
                          <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">
                            Distance
                          </div>
                          <div className="text-xl sm:text-2xl font-black text-[#e8c76a]">
                            {`${(distanceKm ?? flown?.km ?? 0).toLocaleString()} km`}
                          </div>
                          <div className="text-[10px] text-[#e8c76a]/90 font-bold">
                            {distanceKm != null
                              ? formatBenchmarkBadge("distance", distanceBench?.percentile) || "Driven"
                              : flown?.roundTrip ? "Flown, there and back" : "Flown"}
                          </div>
                        </div>
                      )}

                      <div className="rounded-xl bg-[#f8f5ec]/5 p-3 border border-[#f8f5ec]/10 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
                        <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">
                          Memories
                        </div>
                        <div className="text-xl sm:text-2xl font-black text-[#e07a4f]">
                          {photos?.length || 0} Photos
                        </div>
                        <div className="text-[10px] text-[#e07a4f]/90 font-bold">Shared Album</div>
                      </div>
                    </div>

                    {/* What was spent, when the group logged its costs (on the share image too) */}
                    {posterSpending && (
                      <div className="mt-3 rounded-xl bg-[#e8c76a]/10 p-3 border border-[#e8c76a]/40 text-left shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[10px] uppercase font-black tracking-wider text-[#e8c76a]">💸 What the trip cost</span>
                          {estimateVerdict(posterSpending.spentUsd, posterSpending.estimatedUsd) && (
                            <span className="text-[10px] font-black text-[#f8f5ec]/80">
                              {estimateVerdict(posterSpending.spentUsd, posterSpending.estimatedUsd)}
                            </span>
                          )}
                        </div>
                        <div className="mt-1.5 flex flex-wrap gap-x-6 gap-y-1">
                          <div>
                            <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">You spent</div>
                            <div className="text-xl font-black text-[#e8c76a]">${Math.round(posterSpending.spentUsd).toLocaleString()}</div>
                          </div>
                          {posterSpending.estimatedUsd != null && (
                            <div>
                              <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">Estimated</div>
                              <div className="text-xl font-black text-[#f8f5ec]">${Math.round(posterSpending.estimatedUsd).toLocaleString()}</div>
                            </div>
                          )}
                          {posterSpending.travelers > 1 && (
                            <div>
                              <div className="text-[10px] uppercase font-black tracking-wider text-[#f8f5ec]/50">Group total</div>
                              <div className="text-xl font-black text-[#f8f5ec]">${Math.round(posterSpending.groupUsd).toLocaleString()}</div>
                            </div>
                          )}
                        </div>
                      </div>
                    )}

                    {/* TOP RATED LOCATIONS: only places the trip's members reviewed */}
                    {topRatedLocations.length > 0 && (
                      <div className="mt-5 text-left">
                        <div className="text-[10px] sm:text-xs font-black uppercase tracking-wider text-[#a9c98f] mb-2.5 flex items-center justify-between">
                          <div className="flex items-center gap-1.5">
                            <RouteMotif className="h-2.5 text-[#a9c98f]" />
                            <span>Top Rated Locations</span>
                          </div>
                          <span className="text-[#f8f5ec]/50 text-[10px] font-bold">As you reviewed them</span>
                        </div>

                        <div className="flex flex-col gap-1.5">
                          {topRatedLocations.map((loc, idx) => (
                            <div
                              key={loc.name}
                              className="flex items-center justify-between rounded-xl bg-[#f8f5ec]/5 border border-[#f8f5ec]/10 px-3.5 py-2 transition-all hover:bg-[#f8f5ec]/10 hover:border-[#a9c98f]/40"
                            >
                              <div className="flex items-center gap-3 min-w-0">
                                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#a9c98f] text-[#16291f] font-black text-[11px]">
                                  {idx + 1}
                                </span>
                                <span className="truncate text-xs sm:text-sm font-bold text-[#f8f5ec]">{loc.name}</span>
                              </div>
                              <div className="flex items-center gap-1 shrink-0 ml-2">
                                <span className="text-xs font-black text-[#e8c76a]">{loc.stars.toFixed(1)}</span>
                                <span className="text-xs text-[#e8c76a]">★</span>
                                <span className="hidden sm:inline text-[9px] uppercase font-bold text-[#f8f5ec]/40 ml-1">
                                  {loc.count} {loc.count === 1 ? "review" : "reviews"}
                                </span>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Superlative titles the trip earned (none: no section) */}
                    {superlatives.length > 0 && (
                      <div className="mt-4 text-left">
                        <div className="text-[10px] font-black uppercase tracking-wider text-[#e8c76a] mb-2 flex items-center gap-1.5">
                          <RouteMotif className="h-2.5 text-[#e8c76a]" />
                          Badges & Superlatives Earned:
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {superlatives.map((sup) => (
                            <span
                              key={sup}
                              className="inline-flex items-center gap-1 rounded-sm bg-[#e8c76a] text-[#16291f] px-2.5 py-1 text-xs font-black uppercase tracking-wider shadow-[0_10px_30px_rgba(6,16,11,0.45)]"
                            >
                              🏅 {sup}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Finale Action Buttons */}
                <div className="mt-5 flex w-full flex-col gap-2.5">
                  <div className="flex flex-col sm:flex-row gap-2.5">
                    <button
                      type="button"
                      onClick={handleSharePhoto}
                      disabled={isGeneratingPhoto}
                      className="flex-1 rounded-full bg-[#a9c98f] py-4 text-sm font-black text-[#16291f] uppercase tracking-wider shadow-[0_0_30px_rgba(169,201,143,0.35)] hover:bg-[#bcd8a4] hover:scale-[1.01] active:scale-95 transition-all cursor-pointer flex items-center justify-center gap-2 disabled:opacity-70"
                    >
                      {isGeneratingPhoto ? (
                        <>
                          <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#16291f] border-t-transparent" />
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
                      onClick={(e) => {
                        e.stopPropagation();
                        if (onClose) onClose();
                        else router.push(`/trip-album?id=${encodeURIComponent(trip.id)}`);
                      }}
                      className="rounded-full bg-[#f8f5ec]/10 hover:bg-[#f8f5ec]/20 py-4 px-6 text-xs sm:text-sm font-black text-[#f8f5ec] uppercase tracking-wider border border-[#f8f5ec]/15 transition-all cursor-pointer flex items-center justify-center gap-1.5"
                      title="Leave Wrapped and return to the trip"
                    >
                      <span aria-hidden="true">←</span>
                      <span>Exit Wrapped</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* BOTTOM CONTROLS & SLIDE DOTS */}
        <div className="relative z-20 flex items-center justify-between p-4 sm:p-6 w-full max-w-4xl mx-auto text-xs text-[#f8f5ec]/60">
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
                ? "font-bold text-[#a9c98f] hover:bg-[#7fae7b]/10"
                : "hover:bg-[#f8f5ec]/10 disabled:opacity-30 disabled:pointer-events-none"
            }`}
          >
            {activeSlide === finaleSlideIndex ? "← Back to Trip Hub" : "← Back"}
          </button>

          <div className="flex gap-1.5">
            {Array.from({ length: totalSlides }).map((_, idx) => (
              <div
                key={idx}
                className={`h-1.5 rounded-full transition-all duration-300 ${
                  idx === activeSlide ? "w-6 bg-[#f8f5ec]" : "w-1.5 bg-[#f8f5ec]/30"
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
            className="flex items-center gap-1 rounded-lg px-2.5 py-1 hover:bg-[#f8f5ec]/10 transition-colors font-bold text-[#f8f5ec]/90"
          >
            {activeSlide < totalSlides - 1 ? "Next →" : "Replay ↻"}
          </button>
        </div>

        {/* SHARE TO INSTAGRAM & SOCIAL SERVICES MODAL */}
        <WrappedShareModal
          isOpen={isShareModalOpen}
          onClose={() => setIsShareModalOpen(false)}
          blob={share?.blob ?? null}
          previewUrl={share?.url ?? null}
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
      <div className="mt-4 rounded-xl bg-[#f8f5ec]/5 border border-[#f8f5ec]/10 p-8 text-center text-sm font-bold text-[#f8f5ec]/80 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
        📷 Shared group photos preserved forever in your album
      </div>
    );
  }

  return (
    <div className="mt-4 overflow-hidden rounded-xl border-2 border-[#f8f5ec]/20 shadow-[0_10px_30px_rgba(6,16,11,0.45)] aspect-video relative transform hover:scale-[1.01] transition-transform">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={photo.caption || "Trip moment"} className="h-full w-full object-cover" />
      {photo.caption && (
        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-[#0b1711]/90 via-[#0b1711]/60 to-transparent p-3 text-xs text-[#f8f5ec] truncate font-bold">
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
      <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#f8f5ec]/5 border border-[#f8f5ec]/10 flex items-center justify-center text-xs text-[#f8f5ec]/50 animate-pulse">
        📷
      </div>
    );
  }

  return (
    <div className="group relative aspect-square w-full overflow-hidden rounded-xl border border-[#f8f5ec]/20 bg-[#0b1711]/40 shadow-[0_10px_30px_rgba(6,16,11,0.45)] transition-transform hover:scale-[1.03]">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt={photo.caption || photo.location?.name || "Trip photo"}
        className="h-full w-full object-cover"
        loading="lazy"
      />
      {photo.caption && (
        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-[#0b1711]/90 via-[#0b1711]/50 to-transparent p-1.5 text-[10px] text-[#f8f5ec] truncate font-bold opacity-0 group-hover:opacity-100 transition-opacity">
          &ldquo;{photo.caption}&rdquo;
        </div>
      )}
    </div>
  );
}

function WrappedGalleryGrid({ tripId, photos }: { tripId: string; photos: AlbumPhoto[] }) {
  if (photos.length === 0) {
    return (
      <div className="mt-4 rounded-xl bg-[#f8f5ec]/5 border border-[#f8f5ec]/10 p-8 text-center text-sm font-bold text-[#f8f5ec]/80 shadow-[0_10px_30px_rgba(6,16,11,0.45)]">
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
        className={`grid ${gridColsClass} gap-2.5 w-full max-h-[380px] overflow-y-auto p-1.5 rounded-2xl border border-[#f8f5ec]/10 bg-[#0b1711]/40 backdrop-blur-sm shadow-[0_10px_30px_rgba(6,16,11,0.45)]`}
      >
        {photos.map((photo) => (
          <WrappedGalleryItem key={photo.id} tripId={tripId} photo={photo} />
        ))}
      </div>
      <div className="mt-2 text-[10px] font-bold text-[#f8f5ec]/50 uppercase tracking-wider">
        Showing all {photos.length} captured memories
      </div>
    </div>
  );
}

interface WrappedShareModalProps {
  isOpen: boolean;
  onClose: () => void;
  blob: Blob | null;
  /** A URL of `blob`, owned (and revoked) by the story. */
  previewUrl: string | null;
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
  previewUrl,
  tripName,
  daysCount,
  totalStops,
  onDownloaded,
  onMessage,
}: WrappedShareModalProps) {
  const [copyStatus, setCopyStatus] = useState<string | null>(null);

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
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[#0b1711]/85 backdrop-blur-md animate-fadeIn"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full max-w-lg rounded-3xl border-2 border-[#a9c98f]/60 bg-[#12291f] p-5 sm:p-7 shadow-[0_0_50px_rgba(169,201,143,0.3)] text-[#f8f5ec]">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#f8f5ec]/10 pb-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#a9c98f] text-[#16291f] font-black text-sm">
              📤
            </span>
            <div>
              <h3 className="text-base sm:text-lg font-black tracking-tight text-[#f8f5ec] leading-tight">
                Share Trip Wrapped
              </h3>
              <p className="text-[11px] font-bold text-[#a9c98f] uppercase tracking-wider">
                Post to Instagram, Stories & Chats
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-full bg-[#f8f5ec]/10 text-[#f8f5ec]/80 hover:bg-[#f8f5ec]/20 hover:text-[#f8f5ec] transition-colors font-bold text-sm cursor-pointer"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {/* Thumbnail Preview Banner */}
        {previewUrl && (
          <div className="mt-4 flex items-center gap-3.5 rounded-2xl bg-[#f8f5ec]/5 border border-[#f8f5ec]/10 p-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={previewUrl}
              alt="Wrapped Preview"
              className="h-20 w-12 object-cover rounded-lg border border-[#f8f5ec]/20 shadow-md shrink-0"
            />
            <div className="min-w-0 flex-1 text-left">
              <div className="text-sm font-black text-[#f8f5ec] truncate">{tripName}</div>
              <div className="text-xs text-[#f8f5ec]/60 font-bold mt-0.5">
                {daysCount} Days • {totalStops} Stops
              </div>
              <div className="text-[10px] text-[#a9c98f] font-black uppercase tracking-wider mt-1">
                ✓ 1080 × 1920 HD Story Card Ready
              </div>
            </div>
          </div>
        )}

        {/* Status Toast */}
        {copyStatus && (
          <div className="mt-3 rounded-xl bg-[#a9c98f]/20 border border-[#a9c98f] p-2.5 text-center text-xs font-black text-[#a9c98f] animate-pulse">
            {copyStatus}
          </div>
        )}

        {/* Share Options Grid */}
        <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-left">
          {/* 1. Instagram */}
          <button
            type="button"
            onClick={handleInstagram}
            className="sm:col-span-2 group flex items-center justify-between rounded-2xl bg-gradient-to-r from-[#2b1810] via-[#5a2e17] to-[#170c07] p-3.5 text-[#f8f5ec] font-black shadow-md hover:scale-[1.01] transition-transform cursor-pointer"
          >
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#f8f5ec]/20 text-lg">
                📸
              </span>
              <div>
                <div className="text-sm font-black flex items-center gap-1.5">
                  <span>Instagram Story & Feed</span>
                  <span className="rounded-full bg-[#f8f5ec]/30 text-[9px] px-2 py-0.5 uppercase tracking-wider">
                    Stories Ready
                  </span>
                </div>
                <div className="text-[10px] text-[#f8f5ec]/80 font-bold">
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
            className="flex items-center gap-2.5 rounded-2xl bg-[#f8f5ec]/10 hover:bg-[#f8f5ec]/15 border border-[#f8f5ec]/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">📲</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-[#f8f5ec]">System Share</div>
              <div className="text-[10px] text-[#f8f5ec]/60 font-bold truncate">AirDrop, Apps, Messages</div>
            </div>
          </button>

          {/* 3. Copy Image */}
          <button
            type="button"
            onClick={handleCopy}
            className="flex items-center gap-2.5 rounded-2xl bg-[#f8f5ec]/10 hover:bg-[#f8f5ec]/15 border border-[#f8f5ec]/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">📋</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-[#f8f5ec]">Copy Photo</div>
              <div className="text-[10px] text-[#f8f5ec]/60 font-bold truncate">Paste to DMs or chats</div>
            </div>
          </button>

          {/* 4. Download Image */}
          <button
            type="button"
            onClick={handleDownload}
            className="flex items-center gap-2.5 rounded-2xl bg-[#f8f5ec]/10 hover:bg-[#f8f5ec]/15 border border-[#f8f5ec]/10 p-3 transition-colors cursor-pointer"
          >
            <span className="text-xl">💾</span>
            <div className="min-w-0">
              <div className="text-xs font-black text-[#f8f5ec]">Save Image</div>
              <div className="text-[10px] text-[#f8f5ec]/60 font-bold truncate">Download HD PNG file</div>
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
              <div className="text-[10px] text-[#f8f5ec]/60 font-bold truncate">Send recap to chat</div>
            </div>
          </button>

          {/* 6. X (Twitter) */}
          <button
            type="button"
            onClick={handleTwitter}
            className="sm:col-span-2 flex items-center justify-between rounded-2xl bg-[#f8f5ec]/5 hover:bg-[#f8f5ec]/10 border border-[#f8f5ec]/10 p-3 transition-colors cursor-pointer"
          >
            <div className="flex items-center gap-2.5">
              <span className="text-base font-black">𝕏</span>
              <div className="text-xs font-black text-[#f8f5ec]">Post on X (Twitter)</div>
            </div>
            <span className="text-xs font-bold text-[#f8f5ec]/40">Share highlights →</span>
          </button>
        </div>
      </div>
    </div>
  );
}
