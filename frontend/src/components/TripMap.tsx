"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import type { Feature, FeatureCollection, LineString, Polygon } from "geojson";
import mapboxgl, { type LineLayerSpecification, type LinePaint } from "mapbox-gl";
import type { TripLocation } from "@/app/trip-planning/page";
import type { SwapSuggestion } from "@/components/planning/types";
import {
  generateRouteCacheKey,
  getCachedRoute,
  getMapViewport,
  getNormalizedCoords,
  saveMapViewport,
  setCachedRouteData,
} from "@/lib/mapCache";
import {
  computeDrivingRoute,
  searchPlaces,
  type MemberLocation,
  type FlightRouteResult,
  type HotelOption,
  type SideTripFlights,
  type AlbumPhoto,
  type JournalEntry,
} from "@/lib/api";
import { albumImage, photosForLocation, entriesForLocation } from "@/lib/albumPhoto";
import { getRoadTripClusters, mergeClustersOnScreen, type ClusteredStop } from "@/lib/mapClustering";
import { SELF_COLOR, formatAgo, isStale, memberColor } from "@/lib/memberDisplay";
import LocationsPanel from "@/components/LocationsPanel";
import type { FlightLegView } from "@/lib/flightLegs";
import { buildDaySequence, coversEnds, haversineKm, sliceRouteByKm, usesRouteAsDriven, withHotelEnds } from "@/lib/dayRoute";

const WEBGL_MESSAGE =
  "This browser won't give the map WebGL right now. Fully quit and reopen the browser; if it persists, check WebGL in chrome://gpu (or your browser's equivalent).";

/** Whether the browser can give the map a WebGL context (what Mapbox GL needs to draw). Browsers can refuse one even
 * with hardware acceleration on: after the GPU process crashes or a page loses its context, Chrome blocks WebGL for
 * the rest of the session, and some GPUs/drivers are on its blocklist. */
function webglAvailable(): boolean {
  try {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl");
    // Hand the probe's context back right away: browsers allow only a handful at once (the map needs one of them).
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
    return gl !== null;
  } catch {
    return false;
  }
}

export type TripMapProps = {
  locations: TripLocation[];
  selectedLocation?: TripLocation | null;
  onSelectLocation?: (location: TripLocation) => void;
  selectedDay?: number | null;
  tripId?: string;
  className?: string;
  /** Photos uploaded by travelers to preview as cards on location pins. */
  albumPhotos?: AlbumPhoto[];
  /** Journal entries to show as notebook paper pages in the card hand. */
  journalEntries?: JournalEntry[];
  /** Callback when user clicks on a photo in the expanded cards. */
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  /** Callback when user clicks on a journal page in the expanded cards. */
  onOpenJournal?: (entry: JournalEntry) => void;
  /** A suggested city or park picked from the Locations tab: a pin there, and the map zoomed to its area. */
  focusPlace?: { id: string; name: string; lat: number; lng: number } | null;
  /** A road trip's route is still on its way: no line is drawn (not a guess through the pins), and the map stays
   * covered until it arrives. */
  routePending?: boolean;
  routePoints?: { lat: number; lng: number }[] | null;
  routeDistance?: string | null;
  routeDuration?: string | null;
  tripType?: "destination" | "road_trip" | string;
  startCityName?: string | null;
  destinationCityName?: string | null;
  preferredAirline?: string | null;
  startCoords?: { lat: number; lng: number } | null;
  destinationCoords?: { lat: number; lng: number } | null;
  previewLocation?: TripLocation | SwapSuggestion | null;
  onDismissPreview?: () => void;
  onSelectPreviewLocation?: (location: TripLocation | SwapSuggestion) => void;
  /** The viewer's own live position while they share it (story 38), drawn as a "you are here" dot. */
  selfPosition?: { lat: number; lng: number; accuracy: number } | null;
  /** Other members' last shared positions (story 39), one pin each. */
  memberLocations?: MemberLocation[];
  startDate?: string | null;
  endDate?: string | null;
  selectedFlight?: FlightRouteResult | null;
  /** False while the day's hotels are still being looked up: a picked day's route waits for them (up to a limit)
   * rather than being drawn once without them and again with. Unset: nothing to wait for. */
  dayDataReady?: boolean;
  /** How the additional destinations are reached: flown legs are not drawn as a road on a day's route. */
  sideTripFlights?: SideTripFlights | null;
  /** A destination trip's flights, city to city, each drawn as an arc (see lib/flightLegs). */
  flightLegs?: FlightLegView[];
  /** Index in `flightLegs` of the flight picked in the day bar: only it is highlighted. */
  activeFlightLeg?: number | null;
  hotel?: HotelOption | null;
  onSelectHotel?: (hotel: HotelOption) => void;
  /** Road trips: the picked day's stretch of the route, in km from the trip's start out of totalKm for the whole
   * drive. With it, only that stretch is drawn while the day is picked (not the rest of the route). */
  dayRouteSpan?: { fromKm: number; toKm: number; totalKm: number } | null;
  /** Hotel options for the night the picked day ends in, drawn as a pin each besides the chosen `hotel`. */
  dayHotelOptions?: HotelOption[];
  /** Where the picked day starts, when known: the hotel the night before. Road trips start the first day at the
   * origin city, and a day with no hotel before it at its first pin. */
  dayStartHotel?: HotelOption | null;
  /** Previewing an assistant change (Story 9): how each stop differs from the plan, by location id. Changed stops
   * are drawn individually: added in green, moved or retimed in sun yellow, removed faded. */
  diffs?: Record<string, MapDiff> | null;
};

export type MapDiff = "added" | "removed" | "moved" | "retimed";

const DIFF_PIN: Record<MapDiff, { fill: string; opacity: number; zIndex: number }> = {
  added: { fill: "#4d7a52", opacity: 1, zIndex: 60 },
  moved: { fill: "#c58a12", opacity: 1, zIndex: 55 },
  retimed: { fill: "#c58a12", opacity: 1, zIndex: 55 },
  removed: { fill: "#94a3b8", opacity: 0.55, zIndex: 5 },
};

type LatLng = { lat: number; lng: number };

// Mapbox GL JS with Mapbox's own styles. The browser needs a public token (pk.*): NEXT_PUBLIC_MAPBOX_TOKEN,
// ideally its own token restricted to the site's URLs, separate from the backend's routing key.
// NEXT_PUBLIC_MAPBOX_STYLE_URL picks another style (e.g. mapbox://styles/mapbox/streets-v12).
const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN || "";
const MAP_STYLE_URL = process.env.NEXT_PUBLIC_MAPBOX_STYLE_URL || "mapbox://styles/mapbox/standard";
// Mapbox Standard draws added layers into "slots"; routes go in the middle one, under the place labels.
const ROUTE_SLOT = MAP_STYLE_URL.includes("/standard") ? "middle" : undefined;

import { lookupKnownAirportOrCityCoords, geocodeViaBackend, nearestKnownAirport } from "@/lib/cityCoords";
import { iconSvg, type IconName } from "@/lib/icons";

/** Points along the great circle from a to b, so a flight path curves the way a real one does. */
function greatCirclePoints(a: LatLng, b: LatLng, steps = 64): LatLng[] {
  const toRad = (d: number) => (d * Math.PI) / 180;
  const toDeg = (r: number) => (r * 180) / Math.PI;
  const [lat1, lng1, lat2, lng2] = [toRad(a.lat), toRad(a.lng), toRad(b.lat), toRad(b.lng)];
  const d =
    2 *
    Math.asin(
      Math.sqrt(
        Math.sin((lat2 - lat1) / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin((lng2 - lng1) / 2) ** 2
      )
    );
  if (d === 0) return [a, b];
  const points: LatLng[] = [];
  for (let i = 0; i <= steps; i++) {
    const f = i / steps;
    const A = Math.sin((1 - f) * d) / Math.sin(d);
    const B = Math.sin(f * d) / Math.sin(d);
    const x = A * Math.cos(lat1) * Math.cos(lng1) + B * Math.cos(lat2) * Math.cos(lng2);
    const y = A * Math.cos(lat1) * Math.sin(lng1) + B * Math.cos(lat2) * Math.sin(lng2);
    const z = A * Math.sin(lat1) + B * Math.sin(lat2);
    points.push({ lat: toDeg(Math.atan2(z, Math.sqrt(x * x + y * y))), lng: toDeg(Math.atan2(y, x)) });
  }
  // Keep longitudes continuous across the antimeridian so the line doesn't wrap the globe.
  for (let i = 1; i < points.length; i++) {
    while (points[i].lng - points[i - 1].lng > 180) points[i].lng -= 360;
    while (points[i].lng - points[i - 1].lng < -180) points[i].lng += 360;
  }
  return points;
}

const PIN_PATH =
  "M12 0C7.03 0 3 4.03 3 9c0 5.25 7.15 13.9 8.21 15.16a1 1 0 0 0 1.58 0C13.85 22.9 21 14.25 21 9c0-4.97-4.03-9-9-9Z";

type PinStyle = {
  fill: string;
  fillOpacity: number;
  stroke: string;
  strokeWidth: number;
  scale: number;
  zIndex: number;
  label: string;
  /** A line icon in the pin's head instead of the label (an airport's plane). */
  icon?: IconName;
  labelColor: string;
  fontSize: string;
  title: string;
};

/** A pin's head: its icon (white, sized to the pin), or its label as text. */
function fillPinHead(span: HTMLSpanElement, style: PinStyle, size: number): void {
  if (style.icon) {
    span.style.display = "flex";
    span.style.justifyContent = "center";
    span.innerHTML = iconSvg(style.icon, { size: Math.round(size * 0.42), color: style.labelColor, strokeWidth: 2.25 });
  } else {
    span.textContent = style.label;
  }
}

/** Builds a hand-of-cards badge displaying preview cards for photos and journal entries at a location. */
function createCardHandElement(
  tripId: string | undefined,
  photos: AlbumPhoto[],
  entries: JournalEntry[] = [],
  onHandClick?: () => void,
): HTMLDivElement {
  const hand = document.createElement("div");
  hand.className = "wp-map-card-hand";
  const totalCount = photos.length + entries.length;
  hand.setAttribute("data-count", String(Math.min(totalCount, 3)));
  hand.setAttribute(
    "title",
    `${photos.length > 0 ? `${photos.length} photo${photos.length === 1 ? "" : "s"}` : ""}${
      photos.length > 0 && entries.length > 0 ? " and " : ""
    }${entries.length > 0 ? `${entries.length} journal note${entries.length === 1 ? "" : "s"}` : ""} here. Click to expand hand.`
  );

  let displayed = 0;
  // If there's a journal note, render a lined notebook paper page card
  if (entries.length > 0) {
    const journalCard = document.createElement("div");
    journalCard.className = "wp-map-card wp-map-card--journal";
    journalCard.innerHTML = `
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="margin:auto">
        <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1-2.5-2.5Z"></path>
        <path d="M6 6h10"></path>
        <path d="M6 10h10"></path>
      </svg>
      <span class="wp-map-card-journal-mini-tag">NOTE</span>
    `;
    hand.appendChild(journalCard);
    displayed++;
  }

  // Add photos up to 3 cards total
  for (const p of photos) {
    if (displayed >= 3) break;
    const card = document.createElement("div");
    card.className = "wp-map-card";
    const img = document.createElement("img");
    img.alt = "";
    img.loading = "lazy";
    if (tripId) {
      albumImage(tripId, p.id, "thumb")
        .then((url) => {
          img.src = url;
        })
        .catch(() => {});
    }
    card.appendChild(img);
    hand.appendChild(card);
    displayed++;
  }

  if (totalCount > 3) {
    const chip = document.createElement("span");
    chip.className = "wp-map-card-count";
    chip.textContent = `+${totalCount - 2}`;
    hand.appendChild(chip);
  }

  if (onHandClick) {
    hand.addEventListener("click", (e) => {
      e.stopPropagation();
      onHandClick();
    });
  }

  return hand;
}

function updatePinPhotoCards(
  el: HTMLDivElement,
  tripId: string | undefined,
  photos: AlbumPhoto[],
  entries: JournalEntry[] = [],
  onHandClick?: () => void,
): void {
  const container = el.querySelector<HTMLDivElement>(":scope > div");
  if (!container) return;
  const existingHand = container.querySelector(".wp-map-card-hand");
  if (photos.length === 0 && entries.length === 0) {
    existingHand?.remove();
    return;
  }
  const newHand = createCardHandElement(tripId, photos, entries, onHandClick);
  if (existingHand) {
    existingHand.replaceWith(newHand);
  } else {
    container.insertBefore(newHand, container.firstChild);
  }
}

/** A teardrop pin with a label inside its head, anchored at its tip. If uploaded photos or journal entries exist at this stop,
 * attaches a fanned hand-of-cards preview. */
function createPinElement(
  style: PinStyle,
  tripId?: string,
  photos?: AlbumPhoto[],
  entries?: JournalEntry[],
  onHandClick?: () => void,
): HTMLDivElement {
  const size = 24 * style.scale;
  const el = document.createElement("div");
  el.setAttribute("aria-label", style.title); // named for screen readers; no hover tooltip
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.cursor = "pointer";
  el.style.zIndex = String(style.zIndex);
  el.innerHTML = `
    <div style="position:relative;width:100%;height:100%">
      <svg width="${size}" height="${size}" viewBox="-1 -1 26 26" style="display:block;overflow:visible">
        <path d="${PIN_PATH}" fill="${style.fill}" fill-opacity="${style.fillOpacity}"
              stroke="${style.stroke}" stroke-width="${style.strokeWidth / style.scale}" />
      </svg>
      <span style="position:absolute;left:0;right:0;top:${size * 0.18}px;text-align:center;color:${style.labelColor};
                   font-weight:700;font-size:${style.fontSize};line-height:1;pointer-events:none;font-family:inherit"></span>
    </div>`;
  const span = el.querySelector("span");
  if (span) fillPinHead(span, style, size);
  if ((photos && photos.length > 0) || (entries && entries.length > 0)) {
    updatePinPhotoCards(el, tripId, photos ?? [], entries ?? [], onHandClick);
  }
  return el;
}

function updatePinElement(
  el: HTMLDivElement,
  style: PinStyle,
  tripId?: string,
  photos?: AlbumPhoto[],
  entries?: JournalEntry[],
  onHandClick?: () => void,
): void {
  const size = 24 * style.scale;
  el.setAttribute("aria-label", style.title); // named for screen readers; no hover tooltip
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.zIndex = String(style.zIndex);
  const svg = el.querySelector("svg");
  if (svg) {
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
  }
  const path = el.querySelector("path");
  if (path) {
    path.setAttribute("fill", style.fill);
    path.setAttribute("fill-opacity", String(style.fillOpacity));
    path.setAttribute("stroke", style.stroke);
    path.setAttribute("stroke-width", String(style.strokeWidth / style.scale));
  }
  const span = el.querySelector("span");
  if (span) {
    span.style.top = `${size * 0.18}px`;
    span.style.color = style.labelColor;
    span.style.fontSize = style.fontSize;
    fillPinHead(span, style, size);
  }
  updatePinPhotoCards(el, tripId, photos ?? [], entries ?? [], onHandClick);
}

/** A standout preview pin for an additional activity being inspected, with a pulsing radar beacon and title tag. */
function createPreviewPinElement(opts: { title: string }): HTMLDivElement {
  const size = 36;
  const el = document.createElement("div");
  el.setAttribute("aria-label", opts.title);
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.cursor = "pointer";
  el.style.zIndex = "250";
  el.innerHTML = `
    <div style="position:relative;width:100%;height:100%">
      <!-- Pulsing radar ring centered on pin tip -->
      <div style="position:absolute;left:50%;bottom:0;width:32px;height:32px;margin-left:-16px;margin-bottom:-16px;border-radius:9999px;background:rgba(245,158,11,0.45);animation:map-pin-pulse 1.8s infinite ease-out;pointer-events:none"></div>
      
      <!-- Teardrop Pin -->
      <svg width="${size}" height="${size}" viewBox="-1 -1 26 26" style="display:block;overflow:visible;filter:drop-shadow(0 4px 6px rgba(0,0,0,0.35))">
        <path d="${PIN_PATH}" fill="#f59e0b" fill-opacity="1" stroke="#ffffff" stroke-width="2.2" />
      </svg>
      <span style="position:absolute;left:0;right:0;top:${size * 0.17}px;display:flex;justify-content:center;
                   pointer-events:none">${iconSvg("sparkles", { size: 15, color: "#ffffff", strokeWidth: 2.25 })}</span>
      
      <!-- Floating name label above pin -->
      <div style="position:absolute;bottom:${size + 4}px;left:50%;transform:translateX(-50%);background:#0f172a;color:#ffffff;
                  padding:3px 8px;border-radius:6px;font-size:11px;font-weight:700;white-space:nowrap;line-height:1.2;
                  box-shadow:0 3px 8px rgba(0,0,0,0.35);pointer-events:none;border:1px solid rgba(255,255,255,0.2)">
        <span class="preview-pin-name"></span>
      </div>
    </div>`;
  const nameSpan = el.querySelector(".preview-pin-name");
  if (nameSpan) nameSpan.textContent = opts.title.split(",")[0];
  return el;
}

/** Standout pin for a selected hotel accommodation */
function createHotelPinElement(opts: { name: string; price?: string | null }): HTMLDivElement {
  const size = 36;
  const el = document.createElement("div");
  el.setAttribute("aria-label", opts.name);
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.cursor = "pointer";
  el.style.zIndex = "240";
  el.innerHTML = `
    <div style="position:relative;width:100%;height:100%">
      <!-- Teardrop Pin in rich indigo/blue -->
      <svg width="${size}" height="${size}" viewBox="-1 -1 26 26" style="display:block;overflow:visible;filter:drop-shadow(0 4px 6px rgba(0,0,0,0.35))">
        <path d="${PIN_PATH}" fill="#4f46e5" fill-opacity="1" stroke="#ffffff" stroke-width="2.2" />
      </svg>
      <span style="position:absolute;left:0;right:0;top:${size * 0.15}px;display:flex;justify-content:center;
                   pointer-events:none">${iconSvg("hotel", { size: 15, color: "#ffffff", strokeWidth: 2.25 })}</span>
    </div>`;
  return el;
}

/** A circular count badge (no teardrop pin) used for overview clusters to show the number of stops inside. */
function createCircleBadgeElement(opts: {
  countText: string;
  isSelected: boolean;
  /** Read out by screen readers. No hover tooltip: a list of every place in the group was too much to show. */
  label: string;
}): HTMLDivElement {
  const size = opts.isSelected ? 44 : 38;
  const fill = opts.isSelected ? "#d97706" : "#f59e0b";
  const el = document.createElement("div");
  el.setAttribute("role", "button");
  el.setAttribute("aria-label", opts.label);
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.cursor = "pointer";
  el.style.zIndex = String(opts.isSelected ? 120 : 40);
  el.innerHTML = `
    <div style="width:100%;height:100%;border-radius:9999px;background:${fill};border:3.5px solid #ffffff;
                box-shadow:0 2px 8px rgba(0,0,0,0.22);display:flex;align-items:center;justify-content:center;
                color:#ffffff;font-weight:700;font-size:13px;line-height:1;font-family:inherit;user-select:none"></div>`;
  const inner = el.firstElementChild as HTMLDivElement | null;
  if (inner) inner.textContent = opts.countText;
  return el;
}

// ---- Pins and bubbles moving: groups merging as the map zooms out, and splitting as it zooms in -----------------

/** How long a pin or bubble takes to glide to its new place, and to grow in or fade out. */
const MARKER_MOTION_MS = 380;
const MARKER_EASE = "cubic-bezier(0.22, 1, 0.36, 1)"; // ease-out: quick to start, settles gently

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

const glides = new WeakMap<mapboxgl.Marker, { frame: number; to: [number, number] }>();

/** Move a marker smoothly to `to`, from where it is now (or `from`). Replaces any glide it was already on. */
function glideMarker(marker: mapboxgl.Marker, to: [number, number], from?: [number, number], onDone?: () => void): void {
  const running = glides.get(marker);
  if (running) cancelAnimationFrame(running.frame);
  const start = from ?? (marker.getLngLat().toArray() as [number, number]);
  if (prefersReducedMotion() || (start[0] === to[0] && start[1] === to[1])) {
    glides.delete(marker);
    marker.setLngLat(to);
    onDone?.();
    return;
  }
  marker.setLngLat(start);
  const began = performance.now();
  const step = (now: number) => {
    const t = Math.min(1, (now - began) / MARKER_MOTION_MS);
    const k = 1 - (1 - t) ** 3;
    marker.setLngLat([start[0] + (to[0] - start[0]) * k, start[1] + (to[1] - start[1]) * k]);
    if (t < 1) {
      glides.set(marker, { frame: requestAnimationFrame(step), to });
    } else {
      glides.delete(marker);
      onDone?.();
    }
  };
  glides.set(marker, { frame: requestAnimationFrame(step), to });
}

/** Where a marker is headed: its glide's end, or where it is. */
function markerTarget(marker: mapboxgl.Marker): [number, number] {
  return glides.get(marker)?.to ?? (marker.getLngLat().toArray() as [number, number]);
}

/** Grow a new pin or bubble in (its inner element: Mapbox positions the outer one with a transform of its own). */
function growIn(el: HTMLElement, origin: "center" | "bottom"): void {
  const inner = el.firstElementChild as HTMLElement | null;
  if (!inner || prefersReducedMotion()) return;
  inner.style.transformOrigin = origin === "bottom" ? "50% 100%" : "50% 50%";
  inner.style.transition = "none";
  inner.style.opacity = "0";
  inner.style.transform = "scale(0.5)";
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      inner.style.transition = `opacity ${MARKER_MOTION_MS * 0.7}ms ease-out, transform ${MARKER_MOTION_MS}ms ${MARKER_EASE}`;
      inner.style.opacity = "1";
      inner.style.transform = "scale(1)";
    })
  );
}

/** Shrink and fade a pin or bubble out; it can't be clicked meanwhile. */
function shrinkOut(el: HTMLElement): void {
  el.style.pointerEvents = "none";
  const inner = el.firstElementChild as HTMLElement | null;
  if (!inner || prefersReducedMotion()) return;
  inner.style.transition = `opacity ${MARKER_MOTION_MS * 0.8}ms ease-in, transform ${MARKER_MOTION_MS}ms ${MARKER_EASE}`;
  inner.style.opacity = "0";
  inner.style.transform = "scale(0.5)";
}

/** The middle of the points known for these stops, or null when none is. */
function averagePosition(stopIds: readonly string[], positions: Map<string, [number, number]>): [number, number] | null {
  let lng = 0;
  let lat = 0;
  let n = 0;
  for (const id of stopIds) {
    const pos = positions.get(id);
    if (pos) {
      lng += pos[0];
      lat += pos[1];
      n += 1;
    }
  }
  return n > 0 ? [lng / n, lat / n] : null;
}

/** A small marker for where a trip starts (home), beside the airport it flies from. */
function createStartElement(title: string, grayed: boolean): HTMLDivElement {
  const el = document.createElement("div");
  el.setAttribute("aria-label", title);
  el.style.width = "16px";
  el.style.height = "16px";
  el.style.zIndex = "117";
  el.innerHTML = `<div style="width:100%;height:100%;border-radius:9999px;background:${grayed ? "#94a3b8" : "#1f2937"};
    border:3px solid #ffffff;box-shadow:0 1px 4px rgba(0,0,0,0.3)"></div>`;
  return el;
}

/** Approximate a geographic circle around `center` of `radiusMeters` as a GeoJSON Polygon. */
function createCirclePolygon(
  center: LatLng,
  radiusMeters: number,
  properties: Record<string, unknown>,
  steps = 48
): Feature<Polygon> {
  const coords: [number, number][] = [];
  const latRad = (center.lat * Math.PI) / 180;
  const dLat = radiusMeters / 111320;
  const dLng = radiusMeters / (111320 * Math.max(0.01, Math.cos(latRad)));
  for (let i = 0; i <= steps; i++) {
    const angle = (i / steps) * 2 * Math.PI;
    coords.push([center.lng + dLng * Math.cos(angle), center.lat + dLat * Math.sin(angle)]);
  }
  return {
    type: "Feature",
    properties,
    geometry: {
      type: "Polygon",
      coordinates: [coords],
    },
  };
}

/** Add or update the destination density circle polygons on the Mapbox map. */
function setDensityCircles(map: mapboxgl.Map, features: Feature<Polygon>[]): void {
  const data: FeatureCollection<Polygon> = {
    type: "FeatureCollection",
    features,
  };
  const sourceId = "density-circles";
  const fillLayerId = "density-circles-fill";
  const strokeLayerId = "density-circles-stroke";

  const existing = map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
  if (existing) {
    existing.setData(data);
    return;
  }
  if (features.length === 0) return;

  map.addSource(sourceId, { type: "geojson", data });
  map.addLayer({
    id: fillLayerId,
    type: "fill",
    source: sourceId,
    paint: {
      "fill-color": ["coalesce", ["get", "fillColor"], "#f59e0b"],
      "fill-opacity": ["coalesce", ["get", "fillOpacity"], 0.2],
    },
    ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
  });
  map.addLayer({
    id: strokeLayerId,
    type: "line",
    source: sourceId,
    paint: {
      "line-color": ["coalesce", ["get", "strokeColor"], "#d97706"],
      "line-opacity": ["coalesce", ["get", "strokeOpacity"], 0.75],
      "line-width": ["coalesce", ["get", "strokeWidth"], 2],
    },
    ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
  });
}

const SELF_ACCURACY_SOURCE = "self-accuracy";
const MEMBER_ACCURACY_SOURCE = "member-accuracy";

type AccuracyCircle = { center: LatLng; radiusMeters: number; color: string; faded?: boolean };

/** The shaded circles around shared positions: how far off the browser said each fix may be. One source
 * per group (you, the other members); an empty list clears it. */
function setAccuracyCircles(map: mapboxgl.Map, sourceId: string, circles: AccuracyCircle[]): void {
  const data: FeatureCollection<Polygon> = {
    type: "FeatureCollection",
    features: circles.map((c) =>
      createCirclePolygon(c.center, Math.max(c.radiusMeters, 5), { color: c.color, faded: Boolean(c.faded) }, 64),
    ),
  };
  const existing = map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
  if (existing) {
    existing.setData(data);
    return;
  }
  if (circles.length === 0) return;

  map.addSource(sourceId, { type: "geojson", data });
  map.addLayer({
    id: `${sourceId}-fill`,
    type: "fill",
    source: sourceId,
    paint: { "fill-color": ["get", "color"], "fill-opacity": ["case", ["get", "faded"], 0.06, 0.12] },
    ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
  });
  map.addLayer({
    id: `${sourceId}-stroke`,
    type: "line",
    source: sourceId,
    paint: {
      "line-color": ["get", "color"],
      "line-opacity": ["case", ["get", "faded"], 0.2, 0.45],
      "line-width": 1,
    },
    ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
  });
}

/** A shared position's marker: a dot in the person's color with a white ring. Only your own pulses, so the
 * one live, on-this-device position stands out from the others. */
function createLocationDot(color: string, label: string, { pulse }: { pulse: boolean }): HTMLDivElement {
  const el = document.createElement("div");
  el.className = "relative flex h-4 w-4 cursor-pointer";
  el.style.zIndex = "5"; // above the itinerary pins
  el.style.transition = "opacity 200ms";
  el.setAttribute("aria-label", label);
  if (pulse) {
    const halo = document.createElement("span");
    halo.className = "absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping";
    halo.style.background = color;
    el.append(halo);
  }
  const dot = document.createElement("span");
  dot.className = "relative inline-flex h-4 w-4 rounded-full border-2 border-white shadow-md";
  dot.style.background = color;
  el.append(dot);
  return el;
}

/** Frame a position's accuracy circle (at least 50 m across), so a rough fix zooms out far enough to show
 * the whole area it may be in. */
function focusOnPosition(map: mapboxgl.Map, pos: LatLng, accuracy: number | null | undefined): void {
  const ring = createCirclePolygon(pos, Math.max(accuracy ?? 0, 50), {}).geometry.coordinates[0];
  const bounds = ring.reduce(
    (b, [lng, lat]) => b.extend([lng, lat]),
    new mapboxgl.LngLatBounds([pos.lng, pos.lat], [pos.lng, pos.lat]),
  );
  map.fitBounds(bounds, { padding: 80, maxZoom: 16, duration: 800 });
}

function openPopup(marker: mapboxgl.Marker): void {
  if (!marker.getPopup()?.isOpen()) marker.togglePopup();
}

type MemberPin = { marker: mapboxgl.Marker; el: HTMLDivElement; popupText: HTMLDivElement };

function createMemberPin(map: mapboxgl.Map, loc: MemberLocation): MemberPin {
  const name = loc.username || "Trip member";
  const el = createLocationDot(memberColor(loc.userId), `${name}'s location`, { pulse: false });

  const popupContent = document.createElement("div");
  const title = document.createElement("div");
  title.style.cssText = "font-size: 12px; font-weight: 600;";
  title.textContent = name; // text only: usernames are user input
  const popupText = document.createElement("div");
  popupText.style.cssText = "font-size: 11px; color: #64748b; margin-top: 2px;";
  popupContent.append(title, popupText);

  const marker = new mapboxgl.Marker({ element: el, anchor: "center" })
    .setLngLat([loc.longitude, loc.latitude])
    .setPopup(new mapboxgl.Popup({ offset: 12, closeButton: false }).setDOMContent(popupContent))
    .addTo(map);
  return { marker, el, popupText };
}

function updateMemberPin(pin: MemberPin, loc: MemberLocation, now: number): void {
  pin.marker.setLngLat([loc.longitude, loc.latitude]);
  pin.el.style.opacity = isStale(loc.updatedAt, now) ? "0.55" : "1";
  pin.popupText.textContent = `Updated ${formatAgo(loc.updatedAt, now)}`;
}

/** Add a line (route, flight path) or replace its data if it's already on the map. */
const pendingLineRequests = new WeakMap<mapboxgl.Map, Map<string, { points: LatLng[] | null; paint: LineLayerSpecification["paint"] }>>();
function pendingLines(map: mapboxgl.Map) {
  let pending = pendingLineRequests.get(map);
  if (!pending) {
    pending = new Map();
    pendingLineRequests.set(map, pending);
  }
  return pending;
}

function setLine(
  map: mapboxgl.Map,
  id: string,
  points: LatLng[] | null,
  paint: LineLayerSpecification["paint"]
): void {
  try {
    const validCoords = (points ?? [])
      .filter((p) => p && Number.isFinite(p.lat) && Number.isFinite(p.lng))
      .map((p) => [p.lng, p.lat]);

    const data: Feature<LineString> = {
      type: "Feature",
      properties: {},
      geometry: { type: "LineString", coordinates: validCoords },
    };
    const source = map.getSource(id) as mapboxgl.GeoJSONSource | undefined;
    if (source) {
      source.setData(data);
      if (paint) {
        for (const key of Object.keys(paint) as (keyof LinePaint)[]) {
          try {
            map.setPaintProperty(id, key, paint[key]);
          } catch {
            // Ignore property update failure during style transitions
          }
        }
      }
      return;
    }
    // `isStyleLoaded()` is false whenever any source is still loading tiles, which is most of the time just after the
    // map moves: waiting for the next "styledata" could mean never (the line was missing until the next click). Adding
    // the line works as soon as the style itself exists, so try it, and only when that fails wait for the map to be idle.
    // The wait draws the latest request for this line, not the one that began it.
    pendingLines(map).set(id, { points, paint });
    if (!map.isStyleLoaded()) {
      try {
        map.addSource(id, { type: "geojson", data });
      } catch {
        map.once("idle", () => {
          try {
            const latest = pendingLines(map).get(id);
            if (map && !map._removed && latest) setLine(map, id, latest.points, latest.paint);
          } catch {
            // ignore
          }
        });
        return;
      }
      pendingLines(map).delete(id);
      map.addLayer({
        id,
        type: "line",
        source: id,
        layout: { "line-cap": "round", "line-join": "round" },
        paint,
        ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
      });
      return;
    }
    pendingLines(map).delete(id);
    map.addSource(id, { type: "geojson", data });
    map.addLayer({
      id,
      type: "line",
      source: id,
      layout: { "line-cap": "round", "line-join": "round" },
      paint,
      ...(ROUTE_SLOT ? { slot: ROUTE_SLOT } : {}),
    });
  } catch (err) {
    console.warn(`Mapbox: Failed to update line layer '${id}':`, err);
  }
}

const ROUTE_PAINT_SOLID: LineLayerSpecification["paint"] = {
  "line-color": "#f59e0b", // Amber brand color
  "line-opacity": 0.85,
  "line-width": 5,
  "line-dasharray": [1, 0],
};
const ROUTE_PAINT_DOTTED: LineLayerSpecification["paint"] = {
  "line-color": "#f59e0b",
  "line-opacity": 1,
  "line-width": 5,
  "line-dasharray": [0.1, 2.5],
};
const ROUTE_PAINT_GRAY: LineLayerSpecification["paint"] = {
  "line-color": "#94a3b8", // Grayed-out route for other days
  "line-opacity": 0.6,
  "line-width": 4,
  "line-dasharray": [1, 0],
};
const ROUTE_PAINT_GRAY_DOTTED: LineLayerSpecification["paint"] = {
  "line-color": "#94a3b8",
  "line-opacity": 0.65,
  "line-width": 4,
  "line-dasharray": [0.1, 2.5],
};
const ROUTE_PAINT_DAY_HIGHLIGHT: LineLayerSpecification["paint"] = {
  "line-color": "#d97706", // Highlighted route for the selected day
  "line-opacity": 0.95,
  "line-width": 5.5,
  "line-dasharray": [1, 0],
};
const ROUTE_PAINT_DAY_DOTTED: LineLayerSpecification["paint"] = {
  "line-color": "#d97706",
  "line-opacity": 1,
  "line-width": 5.5,
  "line-dasharray": [0.1, 2.5],
};
/** The dashed line on the ground from where a trip starts to the airport it flies from. */
const GROUND_PAINT: LineLayerSpecification["paint"] = {
  "line-color": "#475569",
  "line-opacity": 0.8,
  "line-width": 2,
  "line-dasharray": [1.5, 1.5],
};
/** A trip's start this far from its airport gets a marker of its own, joined to the airport (nearer, the pin is enough). */
const START_APART_KM = 15;

const FLIGHT_PAINT: LineLayerSpecification["paint"] = {
  "line-color": "#0284c7", // Sky Blue
  "line-opacity": 1,
  "line-width": 4,
  "line-dasharray": [0.1, 2.5],
};

/** Hotel and pin farther apart than this are in different cities (the leg between them is a flight). */
const FLOWN_CITY_APART_KM = 100;

/** How long a day switch waits for its props to settle before the routes are drawn. */
const ROUTE_SETTLE_MS = 150;
/** How long a picked day's route waits for its hotels to be looked up before it is drawn without them. */
const DATA_WAIT_MS = 4000;
/** The same wait before the camera moves to a newly picked day. */
const FRAME_SETTLE_MS = 150;
// The route cover's fade (delay-500, then duration-300): pins come back only once it has gone.
const PIN_REVEAL_MS = 800;

const DEFAULT_CENTER = { lat: 39.8283, lng: -98.5795 }; // Geographic center of USA

/** The zoom grouped pins are merged at: to the half step, so the groups are worked out again only that often. */
function roundClusterZoom(zoom: number): number {
  return Math.round(zoom * 2) / 2;
}
// Road-trip pins combine into clusters only when zoomed far out (< 7.5); destination city clusters only below zoom 10.
const OVERVIEW_ZOOM_THRESHOLD = 7.5;
const DESTINATION_OVERVIEW_ZOOM_THRESHOLD = 10;
const FIT_PADDING = { top: 60, bottom: 90, left: 60, right: 60 };
// A day frames no closer than this: the closest zooms need the most map detail, which is what arrives last (blank map).
const DAY_MAX_ZOOM = 13.5;
const GLIDE_MS = 1100;
/** How close a suggested city or park is shown: its area, with the roads in and around it. */
const FOCUS_PLACE_ZOOM = 10.5; // camera moves the traveler asked for (a day, back to all stops) glide rather than jump

/** The pins to frame: the picked day's, else every stop's. Null when none has coordinates. */
function pinBounds(
  locations: TripLocation[],
  selectedDay: number | null | undefined,
  hotel?: HotelOption | null
): mapboxgl.LngLatBounds | null {
  const dayPins = selectedDay != null ? locations.filter((loc) => (loc.dayNumber ?? 1) === selectedDay) : [];
  const bounds = new mapboxgl.LngLatBounds();
  let any = false;
  for (const loc of dayPins.length > 0 ? dayPins : locations) {
    const coords = getNormalizedCoords(loc);
    if (coords) {
      bounds.extend([coords.lng, coords.lat]);
      any = true;
    }
  }
  if (selectedDay != null && hotel && hotel.location && hotel.location.latitude && hotel.location.longitude) {
    bounds.extend([hotel.location.longitude, hotel.location.latitude]);
    any = true;
  }
  return any ? bounds : null;
}

function ExpandedDeckThumb({ tripId, photo }: { tripId?: string; photo: AlbumPhoto }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!tripId) return;
    let live = true;
    albumImage(tripId, photo.id, "thumb")
      .then((url) => live && setSrc(url))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [tripId, photo.id]);

  if (!src) return <div className="w-full h-[132px] wp-skeleton" />;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={photo.caption || photo.location?.name || "Photo"} />
  );
}

function ExpandedCardDeck({
  tripId,
  deck,
  onClose,
  onOpenPhoto,
  onOpenJournal,
  onSelectLocation,
}: {
  tripId?: string;
  deck: { loc: TripLocation; photos: AlbumPhoto[]; entries: JournalEntry[] };
  onClose: () => void;
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  onOpenJournal?: (entry: JournalEntry) => void;
  onSelectLocation?: (loc: TripLocation) => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  type DeckItem =
    | { kind: "journal"; entry: JournalEntry; id: string }
    | { kind: "photo"; photo: AlbumPhoto; id: string };

  const items: DeckItem[] = [
    ...deck.entries.map((e) => ({ kind: "journal" as const, entry: e, id: `j-${e.id}` })),
    ...deck.photos.map((p) => ({ kind: "photo" as const, photo: p, id: `p-${p.id}` })),
  ];

  const totalCards = items.length;
  const getFanStyle = (index: number) => {
    if (totalCards <= 1) {
      return {
        "--card-x": "0px",
        "--card-y": "0px",
        "--card-angle": "0deg",
        "--card-z": 10,
      } as React.CSSProperties;
    }
    const maxSpreadAngle = Math.min(28, (totalCards - 1) * 7);
    const angleStep = maxSpreadAngle / (totalCards - 1);
    const startAngle = -maxSpreadAngle / 2;
    const angle = Math.round((startAngle + index * angleStep) * 10) / 10;

    const maxSpreadX = Math.min(240, (totalCards - 1) * 48);
    const xStep = maxSpreadX / (totalCards - 1);
    const startX = -maxSpreadX / 2;
    const x = Math.round(startX + index * xStep);

    const normPos = (index - (totalCards - 1) / 2) / ((totalCards - 1) / 2 || 1);
    const y = Math.round(Math.pow(normPos, 2) * 8);

    return {
      "--card-x": `${x}px`,
      "--card-y": `${y}px`,
      "--card-angle": `${angle}deg`,
      "--card-z": index + 10,
    } as React.CSSProperties;
  };

  return (
    <div
      className="wp-expanded-deck-backdrop"
      onClick={(e) => e.target === e.currentTarget && onClose()}
      role="dialog"
      aria-modal="true"
      aria-label={`Photos and journal notes at ${deck.loc.name}`}
    >
      <div className="wp-expanded-deck-box">
        <div className="wp-expanded-deck-header">
          <h3 className="wp-expanded-deck-title">{deck.loc.name}</h3>
          <p className="wp-expanded-deck-subtitle">
            {[
              deck.loc.dayNumber != null ? `Day ${deck.loc.dayNumber}` : null,
              deck.photos.length > 0 ? `${deck.photos.length} photo${deck.photos.length === 1 ? "" : "s"}` : null,
              deck.entries.length > 0 ? `${deck.entries.length} journal note${deck.entries.length === 1 ? "" : "s"}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
            {" · Click any card to inspect"}
          </p>
          <button
            type="button"
            className="wp-expanded-deck-close"
            onClick={onClose}
            aria-label="Close photo hand"
          >
            ✕
          </button>
        </div>

        <div className="wp-expanded-deck-hand" aria-label="Fanned hand of cards">
          {items.map((item, idx) => {
            if (item.kind === "photo") {
              const p = item.photo;
              return (
                <div
                  key={item.id}
                  className="wp-expanded-card-slot"
                  style={getFanStyle(idx)}
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenPhoto?.(p);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenPhoto?.(p);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                  aria-label={`Open photo${p.caption ? `: ${p.caption}` : ""}`}
                >
                  <div className="wp-expanded-card wp-expanded-card--photo">
                    <ExpandedDeckThumb tripId={tripId} photo={p} />
                    <div className="wp-expanded-card-photo-meta">
                      {p.caption || (p.uploadedByUsername ? `@${p.uploadedByUsername}` : "Photo")}
                    </div>
                  </div>
                </div>
              );
            }
            const e = item.entry;
            return (
              <div
                key={item.id}
                className="wp-expanded-card-slot"
                style={getFanStyle(idx)}
                onClick={(ev) => {
                  ev.stopPropagation();
                  onOpenJournal?.(e);
                }}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter" || ev.key === " ") {
                    ev.preventDefault();
                    onOpenJournal?.(e);
                  }
                }}
                role="button"
                tabIndex={0}
                aria-label={`Open journal entry by @${e.createdByUsername || "member"}`}
              >
                <div className="wp-expanded-card wp-expanded-card--journal">
                  <div>
                    <div className="wp-expanded-card-journal-tag flex items-center gap-1">
                      <svg
                        width="10"
                        height="10"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1-2.5-2.5Z" />
                        <path d="M6 6h10" />
                        <path d="M6 10h10" />
                      </svg>
                      {e.isShared === false ? "Personal Entry" : "Journal Entry"}
                    </div>
                    <p className="wp-expanded-card-journal-text">{e.text}</p>
                  </div>
                  {e.createdByUsername && (
                    <div className="wp-expanded-card-journal-by">— @{e.createdByUsername}</div>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="wp-expanded-deck-actions">
          <button
            type="button"
            className="wp-expanded-action-btn wp-expanded-action-btn--primary"
            onClick={() => {
              onClose();
              onSelectLocation?.(deck.loc);
            }}
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
              <circle cx="12" cy="10" r="3" />
            </svg>
            View location details & directions →
          </button>
          <button
            type="button"
            className="wp-expanded-action-btn wp-expanded-action-btn--close"
            onClick={onClose}
            aria-label="Close photo hand"
          >
            <svg
              width="12"
              height="12"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

export default function TripMap({
  locations,
  selectedLocation,
  onSelectLocation,
  selectedDay,
  tripId = "default-trip",
  className = "w-full h-full",
  albumPhotos,
  journalEntries,
  onOpenPhoto,
  onOpenJournal,
  focusPlace = null,
  routePending = false,
  routePoints,
  routeDistance,
  routeDuration,
  tripType = "road_trip",
  startCityName,
  destinationCityName,
  startCoords,
  destinationCoords,
  previewLocation,
  onDismissPreview,
  onSelectPreviewLocation,
  selfPosition,
  memberLocations,
  diffs,
  selectedFlight,
  dayDataReady,
  sideTripFlights,
  flightLegs,
  activeFlightLeg,
  hotel,
  onSelectHotel,
  dayRouteSpan,
  dayHotelOptions,
  dayStartHotel,
}: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markersRef = useRef<mapboxgl.Marker[]>([]);
  const previewMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const hotelMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const dayHotelMarkersRef = useRef<mapboxgl.Marker[]>([]);
  const beforePreviewRef = useRef<{ center: mapboxgl.LngLat; zoom: number } | null>(null);
  const prevPreviewIdRef = useRef<string | null>(null);
  const movedWhilePreviewRef = useRef(false);
  const previewLocationRef = useRef(previewLocation);
  useEffect(() => {
    previewLocationRef.current = previewLocation;
  }, [previewLocation]);
  const currentRoutePointsRef = useRef<LatLng[] | null>(null);
  const currentDayRoutePointsRef = useRef<LatLng[] | null>(null);
  const flightMarkersRef = useRef<mapboxgl.Marker[]>([]);
  const flightLineIdsRef = useRef<string[]>([]);
  const activeFlightLegRef = useRef(activeFlightLeg);
  useEffect(() => {
    activeFlightLegRef.current = activeFlightLeg;
  }, [activeFlightLeg]);
  const selfMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const memberPinsRef = useRef<Map<string, MemberPin>>(new Map());

  const [expandedDeck, setExpandedDeck] = useState<{
    loc: TripLocation;
    photos: AlbumPhoto[];
    entries: JournalEntry[];
  } | null>(null);

  const overviewThreshold =
    tripType === "destination" ? DESTINATION_OVERVIEW_ZOOM_THRESHOLD : OVERVIEW_ZOOM_THRESHOLD;

  const [isOverview, setIsOverview] = useState<boolean>(() => {
    const saved = getMapViewport(tripId);
    return (saved?.zoom ?? 5) < overviewThreshold;
  });

  // The zoom, in half steps: groups that would overlap on screen at it are merged (below), so it only needs to change
  // as often as that can.
  const [clusterZoom, setClusterZoom] = useState<number>(() => roundClusterZoom(getMapViewport(tripId)?.zoom ?? 5));

  // Calculate connected-component pin clusters dynamically scaled by road trip span
  const { isRoadTrip, clusters: baseClusters } = React.useMemo(() => {
    return getRoadTripClusters(locations, tripType, routeDistance);
  }, [locations, tripType, routeDistance]);
  // Zoomed out, groups a few miles apart sit on top of each other: merge those that would overlap at this zoom, so a
  // continent or world view shows a few bubbles rather than a pile of them. Up close the groups stay as they are.
  const clusters = React.useMemo(
    () => (isOverview ? mergeClustersOnScreen(baseClusters, clusterZoom) : baseClusters),
    [baseClusters, isOverview, clusterZoom]
  );

  // While a road trip's route loads the map is covered, and its pins (markers sit above that cover) and grouped pins
  // stay hidden until the cover has gone (its fade: PIN_REVEAL_MS), so nothing shows before the route it belongs to.
  const routeCovered = tripType !== "destination" && routePending;
  const [revealedFor, setRevealedFor] = useState<boolean>(!routeCovered); // pins shown after the last cover went
  const [wasCovered, setWasCovered] = useState(routeCovered);
  if (wasCovered !== routeCovered) {
    setWasCovered(routeCovered);
    if (routeCovered) setRevealedFor(false);
  }
  useEffect(() => {
    if (routeCovered || revealedFor) return;
    const timer = window.setTimeout(() => setRevealedFor(true), PIN_REVEAL_MS);
    return () => window.clearTimeout(timer);
  }, [routeCovered, revealedFor]);
  const pinsHidden = routeCovered || !revealedFor;

  const hasMapData =
    locations.length > 0 ||
    Boolean(startCityName || destinationCityName || startCoords || destinationCoords);

  // React state for the initialized map instance ensures effects run immediately once the style is loaded
  const [mapInstance, setMapInstance] = useState<mapboxgl.Map | null>(null);
  // The map a step may draw on: the one this component holds now. Switching trips removes the old map and makes a new
  // one in the same render, so effects that still see the old one (removed: no canvas to add markers to) skip it.
  const isLiveMap = (map: mapboxgl.Map | null): map is mapboxgl.Map => map !== null && map === mapRef.current;
  const [loading, setLoading] = useState(hasMapData);
  const [error, setError] = useState<string | null>(null);
  const [isFromCache, setIsFromCache] = useState(false);
  const [routeInfo, setRouteInfo] = useState<{ distance?: string; duration?: string } | null>(null);

  // Framing: the map frames the whole trip when its data loads or changes (and when a stop is deselected),
  // never in response to the traveler's own zooming or panning. Once they move the map themselves, late
  // arrivals (the route line, the flight path, a layout re-check) don't snap it back either.
  const locationsRef = useRef(locations);
  const selectedRef = useRef(selectedLocation);
  const selectedDayRef = useRef(selectedDay);
  const hotelRef = useRef(hotel);
  const userMovedRef = useRef(false);
  const fitTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fitFrameRef = useRef<number | null>(null);
  const pendingFitOptionsRef = useRef<{ extraRoutePoints?: LatLng[]; onlyIfUntouched?: boolean; animate?: boolean } | null>(null);
  const markerMapRef = useRef<Map<string, { marker: mapboxgl.Marker; el: HTMLDivElement; stopIds: string[] }>>(new Map());
  // Where each stop was last shown (its pin, or the bubble it was in): a new bubble grows from where its stops were,
  // and a bubble or pin going away glides to where its stops went, so groups merge and split instead of popping.
  const stopPositionsRef = useRef<Map<string, [number, number]>>(new Map());
  useEffect(() => {
    locationsRef.current = locations;
    selectedRef.current = selectedLocation;
    selectedDayRef.current = selectedDay;
    hotelRef.current = hotel;
  }, [locations, selectedLocation, selectedDay, hotel]);

  // Changes only when the stops or day filter change (not on every render), so it's safe to frame on.
  const hotelKey = hotel ? `${hotel.id || hotel.name}@${hotel.location?.latitude},${hotel.location?.longitude}` : "nohotel";
  const framingKey = React.useMemo(
    () =>
      `${selectedDay ?? "all"}${activeFlightLeg != null ? "-flight" : ""}::${hotelKey}::` +
      locations
        .map((loc) => {
          const c = getNormalizedCoords(loc);
          return `${loc.id}@${c ? `${c.lat.toFixed(5)},${c.lng.toFixed(5)}` : "-"}`;
        })
        .join("|"),
    [locations, selectedDay, activeFlightLeg, hotelKey]
  );

  // Everything the routes drawn on the map depend on, as one value: a draw happens when this changes, not when a prop
  // merely arrives again unchanged (see the route effect).
  const routeKey = React.useMemo(() => {
    const hotelPoint = (h: HotelOption | null | undefined) =>
      h ? `${h.id || h.name}@${h.location?.latitude},${h.location?.longitude}` : "-";
    return [
      tripType,
      selectedDay ?? "all",
      locations
        .map((loc) => {
          const c = getNormalizedCoords(loc);
          return `${loc.id}:${loc.dayNumber ?? 1}@${c ? `${c.lat.toFixed(5)},${c.lng.toFixed(5)}` : "-"}`;
        })
        .join("|"),
      routePoints && routePoints.length > 0
        ? `${routePoints.length}:${routePoints[0].lat},${routePoints[0].lng}:${routePoints[routePoints.length - 1].lat},${routePoints[routePoints.length - 1].lng}`
        : "noroute",
      routeDistance ?? "",
      routePending ? "route-pending" : "",
      hotelPoint(hotel),
      hotelPoint(dayStartHotel),
      dayRouteSpan ? `${dayRouteSpan.fromKm}-${dayRouteSpan.toKm}/${dayRouteSpan.totalKm}` : "nospan",
      sideTripFlights?.mode ?? "",
      previewLocation?.id ?? "",
      startCityName ?? "",
    ].join("::");
  }, [tripType, selectedDay, locations, routePoints, routeDistance, routePending, hotel, dayStartHotel, dayRouteSpan, sideTripFlights?.mode, previewLocation?.id, startCityName]);
  // The route draw in progress or done, by the inputs it was made for, and how to stop it.
  const routeJobRef = useRef<{ key: string; cancel: () => void } | null>(null);
  useEffect(
    () => () => {
      routeJobRef.current?.cancel();
      routeJobRef.current = null;
    },
    [mapInstance],
  );
  const framingKeyRef = useRef(framingKey);
  useEffect(() => {
    framingKeyRef.current = framingKey;
  }, [framingKey]);
  // The map opened where the traveler left it on this trip (same stops, same day): it isn't re-framed on open.
  const restoredViewRef = useRef(false);
  // The view before a stop was opened, to glide back to when it's closed (if the map wasn't moved meanwhile).
  const beforeSelectRef = useRef<{ center: mapboxgl.LngLat; zoom: number; framing: string } | null>(null);
  const movedWhileSelectedRef = useRef(false);

  /** Frames the trip's pins and route (the day's, when a day is picked). Not the flight path: framing Dallas
   * and Sydney together centers the map on the far side of the world, nowhere near the trip. `onlyIfUntouched`:
   * skip it if the traveler has moved the map (for things that arrive late, like the route line). `animate`:
   * glide there (a change the traveler made) instead of jumping (the first view). */
  const fitMapToRouteAndPins = useCallback(
    (options: { extraRoutePoints?: LatLng[]; onlyIfUntouched?: boolean; animate?: boolean } = {}) => {
      const map = mapRef.current;
      if (!map || selectedRef.current) return;
      if (options.onlyIfUntouched && userMovedRef.current) return;

      if (pendingFitOptionsRef.current) {
        pendingFitOptionsRef.current = {
          extraRoutePoints: options.extraRoutePoints ?? pendingFitOptionsRef.current.extraRoutePoints,
          onlyIfUntouched: options.onlyIfUntouched ?? pendingFitOptionsRef.current.onlyIfUntouched,
          animate: options.animate ?? pendingFitOptionsRef.current.animate,
        };
      } else {
        pendingFitOptionsRef.current = { ...options };
      }

      if (fitFrameRef.current != null) {
        window.cancelAnimationFrame(fitFrameRef.current);
      }

      fitFrameRef.current = window.requestAnimationFrame(() => {
        fitFrameRef.current = null;
        const currentOptions = pendingFitOptionsRef.current || {};
        pendingFitOptionsRef.current = null;

        const currentMap = mapRef.current;
        if (!currentMap || selectedRef.current) return;
        if (currentOptions.onlyIfUntouched && userMovedRef.current) return;

        const bounds = new mapboxgl.LngLatBounds();
        let hasCoordinates = false;
        const extend = (p: LatLng) => {
          bounds.extend([p.lng, p.lat]);
          hasCoordinates = true;
        };

        const isDayFiltered = selectedDayRef.current != null;
        const activeDay = selectedDayRef.current;

        // 1. Include stop pin positions: when a specific day is selected, move the map to frame
        // all the pins of that day instead of all pins across the whole trip.
        const dayLocations = isDayFiltered
          ? locationsRef.current.filter((loc) => (loc.dayNumber ?? 1) === activeDay)
          : [];
        const stopsToFrame = isDayFiltered && dayLocations.length > 0 ? dayLocations : locationsRef.current;
        stopsToFrame.forEach((loc) => {
          const coords = getNormalizedCoords(loc);
          if (coords) extend(coords);
        });

        if (isDayFiltered && hotelRef.current?.location?.latitude && hotelRef.current?.location?.longitude) {
          const at = { lat: hotelRef.current.location.latitude, lng: hotelRef.current.location.longitude };
          // The night's hotel is framed with the day only when it's in the day's city: one in another (a side trip's
          // first night back at the main destination, a hotel kept from before the plan changed) would zoom the day
          // out to both cities.
          const dayPins = dayLocations.map((loc) => getNormalizedCoords(loc)).filter((c): c is LatLng => c != null);
          if (dayPins.length === 0 || dayPins.some((p) => haversineKm(p, at) <= FLOWN_CITY_APART_KM)) extend(at);
        }

        // 2. Include driving route polyline points (full trip route when viewing all days, or day route when viewing a specific day)
        const pointsToInclude = isDayFiltered
          ? (currentOptions.extraRoutePoints ?? currentDayRoutePointsRef.current)
          : (currentOptions.extraRoutePoints ?? currentRoutePointsRef.current);
        if (pointsToInclude && pointsToInclude.length > 0) {
          const step = Math.max(1, Math.floor(pointsToInclude.length / 40));
          for (let i = 0; i < pointsToInclude.length; i += step) {
            extend(pointsToInclude[i]);
          }
          extend(pointsToInclude[pointsToInclude.length - 1]);
        }

        if (!hasCoordinates) return;

        // Generous padding so pins & routes clear header, floating route badges, and breadcrumb bar
        currentMap.fitBounds(bounds, {
          padding: FIT_PADDING,
          maxZoom: isDayFiltered ? DAY_MAX_ZOOM : 15,
          duration: currentOptions.animate ? GLIDE_MS : 0,
        });

        // Re-check once layout has settled (the panel can still be sizing itself), unless the traveler
        // has started moving the map by then. Not after a glide: jumping to the end would cut it short.
        if (fitTimerRef.current) clearTimeout(fitTimerRef.current);
        if (currentOptions.animate) return;
        fitTimerRef.current = setTimeout(() => {
          const m = mapRef.current;
          if (m && !selectedRef.current && !userMovedRef.current) {
            m.resize();
            m.fitBounds(bounds, { padding: FIT_PADDING, maxZoom: 15, duration: 0 });
          }
        }, 100);
      });
    },
    []
  );

  // 1. Initialize the Mapbox map (flat 2D: no tilt or rotation, no fullscreen button in top-right)
  useEffect(() => {
    if (!hasMapData || !containerRef.current || mapRef.current) return;

    let isMounted = true;
    // Open where the traveler left this trip if its stops and day are the same; otherwise already framed on the
    // trip (not a default view that then jumps across the world).
    // A trip always opens on the whole trip, zoomed out to show all of it, not where it was last left.
    restoredViewRef.current = false;
    userMovedRef.current = false;
    const initialBounds = pinBounds(locationsRef.current, selectedDayRef.current, hotelRef.current);
    const center = DEFAULT_CENTER;
    const zoom = 5;

    if (!MAPBOX_TOKEN) {
      queueMicrotask(() => {
        setError("The map needs a Mapbox public token: set NEXT_PUBLIC_MAPBOX_TOKEN in the repo-root .env.");
        setLoading(false);
      });
      return;
    }

    // Without WebGL (hardware acceleration off, or the GPU blocklisted) Mapbox throws and leaves a half-made canvas
    // in the container; say so up front instead of constructing a map that can't draw.
    if (!webglAvailable()) {
      queueMicrotask(() => {
        setError(WEBGL_MESSAGE);
        setLoading(false);
      });
      return;
    }

    let map: mapboxgl.Map;
    try {
      map = new mapboxgl.Map({
        container: containerRef.current,
        accessToken: MAPBOX_TOKEN,
        style: MAP_STYLE_URL,
        ...(initialBounds
          ? { bounds: initialBounds, fitBoundsOptions: { padding: FIT_PADDING, maxZoom: 15 } }
          : { center: [center.lng, center.lat] as [number, number], zoom }),
        pitchWithRotate: false,
        dragRotate: false,
        maxPitch: 0,
        // Keep more tiles (the default holds a few dozen), so going between days (and back to all days) reuses what was already loaded.
        maxTileCacheSize: 200,
        // Picking a day swaps a lot of the page in the same frame; without this the canvas can be shown empty for a frame
        // while the browser recomposites. Keeping the drawn frame in its buffer avoids that blank.
        preserveDrawingBuffer: true,
      });
    } catch (err) {
      // Mapbox leaves its canvas behind, so the next try (React re-runs effects) would start in a non-empty container.
      containerRef.current?.replaceChildren();
      queueMicrotask(() => {
        setError(err instanceof Error && !/WebGL/i.test(err.message) ? err.message : WEBGL_MESSAGE);
        setLoading(false);
      });
      return;
    }
    map.touchZoomRotate.disableRotation();
    // Omit FullscreenControl in top-right so it doesn't overlap with the Suggested Swaps overlay
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new mapboxgl.ScaleControl({ unit: "imperial" }), "bottom-right");
    mapRef.current = map;

    let initialStyleLoaded = false;
    map.on("load", () => {
      if (!isMounted) return;
      initialStyleLoaded = true;
      // The map is flat (no tilt), so the Standard style's 3D buildings add load time and nothing to see.
      try {
        map.setConfigProperty("basemap", "show3dObjects", false);
      } catch {
        // another style: no such setting
      }
      setMapInstance(map);
      setLoading(false);
    });
    const updateOverviewState = () => {
      const thresh =
        tripType === "destination" ? DESTINATION_OVERVIEW_ZOOM_THRESHOLD : OVERVIEW_ZOOM_THRESHOLD;
      const nextOverview = map.getZoom() < thresh;
      setIsOverview((prev) => (prev === nextOverview ? prev : nextOverview));
      // Half a zoom step of slack either way, so pinching back and forth around one level doesn't flicker the
      // groups between merged and split.
      const zoom = map.getZoom();
      setClusterZoom((prev) => (Math.abs(zoom - prev) < 0.5 ? prev : roundClusterZoom(zoom)));
    };
    map.on("load", updateOverviewState);
    map.on("zoom", updateOverviewState);
    map.on("zoomend", updateOverviewState);
    // Scroll, pinch, drag, double-click or the +/- buttons: from now on the traveler decides the view.
    map.on("movestart", (event) => {
      if ("originalEvent" in event && event.originalEvent) {
        userMovedRef.current = true;
        movedWhileSelectedRef.current = true;
        movedWhilePreviewRef.current = true;
      }
    });
    map.on("error", (event) => {
      // Once the map has successfully mounted and loaded its initial style, any subsequent
      // tile hiccups (failed tile decode, 404 tile, image decode error, sprite load)
      // are non-fatal warnings that Mapbox recovers from internally.
      if (!isMounted || initialStyleLoaded) {
        console.warn("Mapbox non-fatal background event:", event.error?.message || event);
        return;
      }

      const msg = event.error?.message || "";
      // Asset/tile decode errors during initialization should also not crash the map
      if (
        msg.toLowerCase().includes("image could not be decoded") ||
        msg.toLowerCase().includes("tile") ||
        msg.toLowerCase().includes("sprite")
      ) {
        console.warn("Mapbox non-fatal asset decode issue:", msg);
        return;
      }

      setError(msg || "Failed to load the map style.");
      setLoading(false);
    });

    // While the sidebar is dragged or animates, the container changes size many times a frame: resize the map's
    // canvas once per frame at most, so it follows smoothly instead of redrawing on every change.
    // Resizing clears the canvas until the next frame draws, which shows as a flash of blank map, so it is only done
    // when the container's size really changed (the observer also fires for layout changes that leave it as it was).
    let resizeFrame: number | null = null;
    let lastSize = "";
    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            if (resizeFrame != null) return;
            resizeFrame = window.requestAnimationFrame(() => {
              resizeFrame = null;
              const box = containerRef.current;
              if (!box || !isMounted || !mapRef.current) return;
              const size = `${Math.round(box.clientWidth)}x${Math.round(box.clientHeight)}`;
              if (size === lastSize) return;
              lastSize = size;
              mapRef.current.resize();
            });
          })
        : null;
    if (resizeObserver && containerRef.current) {
      resizeObserver.observe(containerRef.current);
    }

    return () => {
      isMounted = false;
      resizeObserver?.disconnect();
      if (resizeFrame != null) window.cancelAnimationFrame(resizeFrame);
      if (fitFrameRef.current != null) window.cancelAnimationFrame(fitFrameRef.current);
      if (fitTimerRef.current) clearTimeout(fitTimerRef.current);
      try {
        if (map && !map._removed) {
          const c = map.getCenter();
          if (tripId && c) {
            saveMapViewport(tripId, { lat: c.lat, lng: c.lng }, map.getZoom(), framingKeyRef.current);
          }
        }
      } catch {
        // Map may be unmounting
      }
      try {
        markerMapRef.current.forEach(({ marker }) => {
          try { marker.remove(); } catch {}
        });
        markerMapRef.current.clear();
        markersRef.current.forEach((m) => {
          try { m.remove(); } catch {}
        });
        flightMarkersRef.current.forEach((m) => {
          try { m.remove(); } catch {}
        });
        if (previewMarkerRef.current) {
          previewMarkerRef.current.remove();
          previewMarkerRef.current = null;
        }
        if (hotelMarkerRef.current) {
          hotelMarkerRef.current.remove();
          hotelMarkerRef.current = null;
        }
      } catch {
        // Ignore marker cleanup errors
      }
      markersRef.current = [];
      flightMarkersRef.current = [];
      try {
        if (map && !map._removed) {
          map.remove();
        }
      } catch {
        // Ignore map removal errors
      }
      mapRef.current = null;
      setMapInstance(null);
    };
  }, [tripId, hasMapData, tripType]);

  // 2. Render Custom Numbered Markers, Density Circles & Combined Clusters
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;

    const isDestination = tripType === "destination";
    const isDayFiltered = selectedDay != null;
    // A picked flight grays the pins out the way a previewed activity does.
    const hasPreview = Boolean(previewLocation) || activeFlightLeg != null;
    const hasDiffs = Boolean(diffs && Object.keys(diffs).length > 0);
    const circleFeatures: Feature<Polygon>[] = [];
    const activeMarkerKeys = new Set<string>();
    const previousPositions = stopPositionsRef.current;
    const nextPositions = new Map<string, [number, number]>();

    /** Show a new pin or bubble: it grows in, gliding from where its stops were shown before (if anywhere else). */
    const addMarker = (
      key: string,
      el: HTMLDivElement,
      at: [number, number],
      anchor: "center" | "bottom",
      stopIds: string[]
    ) => {
      const marker = new mapboxgl.Marker({ element: el, anchor }).setLngLat(at).addTo(map);
      markerMapRef.current.set(key, { marker, el, stopIds });
      growIn(el, anchor);
      const from = averagePosition(stopIds, previousPositions);
      if (from) glideMarker(marker, at, from);
    };

    const renderIndividualStops = (stops: ClusteredStop[]) => {
      stops.forEach((stopItem) => {
        const pos = stopItem.coords;
        const loc = stopItem.loc;
        const originalIndex = stopItem.originalIndex;

        const hasSelection = Boolean(selectedLocation);
        const isSelected = selectedLocation?.id === loc.id;
        const isOnSelectedDay = isDayFiltered && (loc.dayNumber ?? 1) === selectedDay;

        let pinFillColor = "#f59e0b";
        let pinFillOpacity = 1;
        let pinStrokeColor = "#ffffff";
        let pinStrokeWeight = 2;
        let pinScale = 1.3;
        let pinZIndex = 10;
        let labelColor = "#ffffff";
        let fontSize = "11px";

        if (hasPreview) {
          // Gray out all regular itinerary pins when previewing an additional activity
          pinFillColor = "#94a3b8";
          pinFillOpacity = 0.65;
          pinStrokeColor = "#cbd5e1";
          pinStrokeWeight = 1.5;
          pinScale = 1.1;
          pinZIndex = 1;
          labelColor = "#f8fafc";
        } else if (hasSelection) {
          if (isSelected) {
            pinFillColor = "#d97706";
            pinStrokeWeight = 2.5;
            pinScale = 1.6;
            pinZIndex = 100;
            fontSize = "13px";
          } else {
            pinFillColor = "#94a3b8";
            pinFillOpacity = 0.75;
            pinStrokeColor = "#e2e8f0";
            pinStrokeWeight = 1.5;
            pinScale = 1.15;
            pinZIndex = 1;
            labelColor = "#f8fafc";
          }
        } else if (isDayFiltered) {
          if (isOnSelectedDay) {
            pinFillColor = "#d97706";
            pinFillOpacity = 1;
            pinStrokeColor = "#ffffff";
            pinStrokeWeight = 2.5;
            pinScale = 1.5;
            pinZIndex = 50;
            labelColor = "#ffffff";
            fontSize = "12px";
          } else {
            pinFillColor = "#94a3b8";
            pinFillOpacity = 0.75;
            pinStrokeColor = "#e2e8f0";
            pinStrokeWeight = 1.5;
            pinScale = 1.1;
            pinZIndex = 1;
            labelColor = "#f8fafc";
          }
        }

        const diff = diffs?.[loc.id];
        if (diff) {
          pinFillColor = DIFF_PIN[diff].fill;
          pinFillOpacity = DIFF_PIN[diff].opacity;
          pinZIndex = DIFF_PIN[diff].zIndex;
          pinScale = diff === "removed" ? 1.1 : 1.45;
          labelColor = "#ffffff";
        }

        const pinStyle: PinStyle = {
          fill: pinFillColor,
          fillOpacity: pinFillOpacity,
          stroke: pinStrokeColor,
          strokeWidth: pinStrokeWeight,
          scale: pinScale,
          zIndex: pinZIndex,
          label: String(originalIndex + 1),
          labelColor,
          fontSize,
          title: loc.name,
        };

        const stopKey = `stop-${loc.id}`;
        activeMarkerKeys.add(stopKey);
        const at: [number, number] = [pos.lng, pos.lat];
        nextPositions.set(loc.id, at);

        const stopPhotos = photosForLocation(albumPhotos, loc);
        const stopEntries = entriesForLocation(journalEntries, loc);
        const onHandClick = () => {
          setExpandedDeck({ loc, photos: stopPhotos, entries: stopEntries });
        };
        const existing = markerMapRef.current.get(stopKey);
        if (existing) {
          updatePinElement(existing.el, pinStyle, tripId, stopPhotos, stopEntries, onHandClick);
          const target = markerTarget(existing.marker);
          if (target[0] !== at[0] || target[1] !== at[1]) existing.marker.setLngLat(at);
        } else {
          const el = createPinElement(pinStyle, tripId, stopPhotos, stopEntries, onHandClick);
          el.addEventListener("click", (event) => {
            event.stopPropagation();
            onSelectLocation?.(loc);
          });
          addMarker(stopKey, el, at, "bottom", [loc.id]);
        }
      });
    };

    clusters.forEach((cluster) => {
      // When previewing an activity, viewing a specific day, or viewing a selected activity, show individual pins directly
      if (hasPreview || isDayFiltered || Boolean(selectedLocation) || hasDiffs) {
        renderIndividualStops(cluster.stops);
        return;
      }

      // 1. Destination trip cluster in overview: show a circular count badge when zoomed out,
      // or individual pins without location circles when zoomed in
      if (isDestination && cluster.isCluster) {
        if (isOverview) {
          // A group merged only because it overlaps on screen can span cities: no circle around its midpoint.
          if (!cluster.id.startsWith("merged-")) circleFeatures.push(
            createCirclePolygon(cluster.centroid, cluster.radiusMeters || 600, {
              fillColor: "#f59e0b",
              fillOpacity: 0.2,
              strokeColor: "#d97706",
              strokeOpacity: 0.75,
              strokeWidth: 2,
            })
          );

          const clusterKey = `cluster-dest-${cluster.centroid.lng.toFixed(4)},${cluster.centroid.lat.toFixed(4)}`;
          activeMarkerKeys.add(clusterKey);
          cluster.stops.forEach((st) => nextPositions.set(st.loc.id, [cluster.centroid.lng, cluster.centroid.lat]));
          if (!markerMapRef.current.has(clusterKey)) {
            const el = createCircleBadgeElement({
              countText: String(cluster.stops.length),
              isSelected: false,
              label: `${cluster.stops.length} locations here. Click to zoom in.`,
            });
            el.addEventListener("click", (event) => {
              event.stopPropagation();
              const clusterBounds = new mapboxgl.LngLatBounds();
              cluster.stops.forEach((s) => clusterBounds.extend([s.coords.lng, s.coords.lat]));
              map.fitBounds(clusterBounds, { padding: 60, maxZoom: 15 });
              onSelectLocation?.(cluster.stops[0].loc);
            });

            addMarker(clusterKey, el, [cluster.centroid.lng, cluster.centroid.lat], "center",
              cluster.stops.map((s) => s.loc.id));
          }
        } else {
          renderIndividualStops(cluster.stops);
        }
      } else if (isRoadTrip && cluster.isCluster && isOverview) {
        // 2. Road trip cluster in overview: circular count badge showing number of pins
        const isAnyInClusterSelected = selectedLocation
          ? cluster.stops.some((s) => s.loc.id === selectedLocation.id)
          : false;

        const clusterKey = `cluster-road-${cluster.centroid.lng.toFixed(4)},${cluster.centroid.lat.toFixed(4)}`;
        activeMarkerKeys.add(clusterKey);
        cluster.stops.forEach((st) => nextPositions.set(st.loc.id, [cluster.centroid.lng, cluster.centroid.lat]));
        if (!markerMapRef.current.has(clusterKey)) {
          const el = createCircleBadgeElement({
            countText: String(cluster.stops.length),
            isSelected: isAnyInClusterSelected,
            label: `${cluster.stops.length} locations here. Click to zoom in.`,
          });
          el.addEventListener("click", (event) => {
            event.stopPropagation();
            const clusterBounds = new mapboxgl.LngLatBounds();
            cluster.stops.forEach((s) => clusterBounds.extend([s.coords.lng, s.coords.lat]));
            map.fitBounds(clusterBounds, { padding: 60, maxZoom: 15 });
            onSelectLocation?.(cluster.stops[0].loc);
          });

          addMarker(clusterKey, el, [cluster.centroid.lng, cluster.centroid.lat], "center",
            cluster.stops.map((s) => s.loc.id));
        }
      } else {
        // 3. Individual pins (single stop or unclustered when zoomed in)
        renderIndividualStops(cluster.stops);
      }
    });

    // Remove markers that are no longer active: each glides to where its stops are shown now (the bubble they merged
    // into, or the pins they split into) while it fades out, then goes.
    markerMapRef.current.forEach((val, key) => {
      if (!activeMarkerKeys.has(key)) {
        markerMapRef.current.delete(key);
        const remove = () => {
          try {
            val.marker.remove();
          } catch {
            // the map may be gone
          }
        };
        if (prefersReducedMotion()) {
          remove();
          return;
        }
        shrinkOut(val.el);
        const to = averagePosition(val.stopIds, nextPositions);
        if (to) glideMarker(val.marker, to);
        window.setTimeout(remove, MARKER_MOTION_MS);
      }
    });
    stopPositionsRef.current = nextPositions;
    markersRef.current = Array.from(markerMapRef.current.values()).map((v) => v.marker);

    setDensityCircles(map, hasPreview ? [] : circleFeatures);
  }, [mapInstance, clusters, isRoadTrip, isOverview, selectedLocation, previewLocation, onSelectLocation, tripType, selectedDay, diffs, activeFlightLeg, albumPhotos, journalEntries, tripId]);

  // 2b. Frame the trip when the map is ready and whenever the stops or selected day change.
  // Deliberately not on zoom or selection changes: re-framing then is what undid the traveler's zooming.
  // The first time, the map already opened framed (or where the traveler left it); later changes glide.
  const framedOnceRef = useRef(false);
  useEffect(() => {
    if (!isLiveMap(mapInstance)) return;
    const first = !framedOnceRef.current;
    framedOnceRef.current = true;
    if (first && restoredViewRef.current) return;
    userMovedRef.current = false;
    if (activeFlightLegRef.current != null) return; // the picked flight frames itself (flight effect)
    // The previous day's route is still held here until the new day's is drawn. Framing with it would fit the whole
    // of that drive, the day after a long one most of all, and the new day's short route would then be skipped as
    // "already in view" and leave the map zoomed out.
    currentDayRoutePointsRef.current = null;
    if (first) {
      fitMapToRouteAndPins({ animate: false });
      return;
    }
    // Clicks in quick succession would each start a glide that the next one cuts off, the camera sweeping over map
    // that hasn't loaded (blank) on the way: only the day the clicking stops on is framed.
    const timer = setTimeout(() => {
      if (activeFlightLegRef.current == null) fitMapToRouteAndPins({ animate: true });
    }, FRAME_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [mapInstance, framingKey, fitMapToRouteAndPins]);

  // 3. Pan and zoom in to selected location when clicked, or re-frame the trip when going back to all stops
  const prevSelectedIdRef = useRef<string | null>(selectedLocation?.id ?? null);
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    const prevId = prevSelectedIdRef.current;
    prevSelectedIdRef.current = selectedLocation?.id ?? null;

    if (selectedLocation) {
      if (!prevId) {
        beforeSelectRef.current = { center: map.getCenter(), zoom: map.getZoom(), framing: framingKeyRef.current };
        movedWhileSelectedRef.current = false;
      }
      const coords = getNormalizedCoords(selectedLocation);
      if (coords) {
        map.easeTo({ center: [coords.lng, coords.lat], zoom: Math.max(map.getZoom(), 15), duration: GLIDE_MS });
      }
    } else if (prevId) {
      // Closing a stop: back to the view it was opened from, unless the day or stops changed meanwhile (then
      // the map has already framed those) or the traveler moved the map (then show the whole trip again).
      const before = beforeSelectRef.current;
      beforeSelectRef.current = null;
      if (before && before.framing !== framingKeyRef.current) return;
      if (before && !movedWhileSelectedRef.current) {
        map.easeTo({ center: before.center, zoom: before.zoom, duration: GLIDE_MS });
      } else {
        fitMapToRouteAndPins({ animate: true });
      }
    }
  }, [mapInstance, selectedLocation, fitMapToRouteAndPins]);

  // 3a-2. A suggested city or park picked from the Locations tab: a standout pin on it, and the camera on its area
  // (a city's worth of map, not a street). Picking none glides back to where the map was, unless it was moved since.
  const focusMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const beforeFocusRef = useRef<{ center: mapboxgl.LngLat; zoom: number } | null>(null);
  const focusId = focusPlace?.id ?? null;
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    focusMarkerRef.current?.remove();
    focusMarkerRef.current = null;
    if (focusPlace) {
      if (!beforeFocusRef.current) {
        beforeFocusRef.current = { center: map.getCenter(), zoom: map.getZoom() };
        movedWhilePreviewRef.current = false;
      }
      focusMarkerRef.current = new mapboxgl.Marker({ element: createPreviewPinElement({ title: focusPlace.name }),
        anchor: "bottom" })
        .setLngLat([focusPlace.lng, focusPlace.lat])
        .addTo(map);
      map.easeTo({ center: [focusPlace.lng, focusPlace.lat], zoom: FOCUS_PLACE_ZOOM, duration: GLIDE_MS });
      return;
    }
    const before = beforeFocusRef.current;
    beforeFocusRef.current = null;
    if (before && !movedWhilePreviewRef.current) {
      map.easeTo({ center: before.center, zoom: before.zoom, duration: GLIDE_MS });
    }
    // The pin and the place it stands for change together: the id is enough to know which.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mapInstance, focusId]);
  useEffect(
    () => () => {
      focusMarkerRef.current?.remove();
      focusMarkerRef.current = null;
    },
    [mapInstance],
  );

  // 3b. Preview Pin for Additional Activities: draws a standout pin and glides camera to it
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;

    const currentPreviewId = previewLocation?.id ?? (previewLocation?.name ? `preview-${previewLocation.name}` : null);
    const prevPreviewId = prevPreviewIdRef.current;
    prevPreviewIdRef.current = currentPreviewId;

    if (previewMarkerRef.current) {
      previewMarkerRef.current.remove();
      previewMarkerRef.current = null;
    }

    if (previewLocation) {
      const coords = getNormalizedCoords(previewLocation);
      if (coords) {
        if (!prevPreviewId) {
          beforePreviewRef.current = {
            center: map.getCenter(),
            zoom: map.getZoom(),
          };
          movedWhilePreviewRef.current = false;
        }

        const el = createPreviewPinElement({
          title: previewLocation.name,
        });

        el.addEventListener("click", (e) => {
          e.stopPropagation();
          onSelectPreviewLocation?.(previewLocation);
        });

        const marker = new mapboxgl.Marker({ element: el, anchor: "bottom" })
          .setLngLat([coords.lng, coords.lat])
          .addTo(map);

        previewMarkerRef.current = marker;

        map.easeTo({
          center: [coords.lng, coords.lat],
          zoom: Math.max(map.getZoom(), 14.5),
          duration: GLIDE_MS,
        });
      }
    } else if (prevPreviewId) {
      const before = beforePreviewRef.current;
      beforePreviewRef.current = null;
      if (before && !movedWhilePreviewRef.current) {
        map.easeTo({ center: before.center, zoom: before.zoom, duration: GLIDE_MS });
      } else {
        fitMapToRouteAndPins({ animate: true });
      }
    }
  }, [mapInstance, previewLocation, onSelectPreviewLocation, fitMapToRouteAndPins]);

  // 3b-2. Hotel Marker Pin: displays the selected accommodation on the map, on a picked day only (the whole trip's
  // view shows its stops and route, not one night's hotel)
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;

    if (hotelMarkerRef.current) {
      hotelMarkerRef.current.remove();
      hotelMarkerRef.current = null;
    }

    if (selectedDay != null && hotel && hotel.location?.latitude && hotel.location?.longitude) {
      const lat = hotel.location.latitude;
      const lng = hotel.location.longitude;
      const el = createHotelPinElement({
        name: hotel.name,
        price: hotel.priceFormatted,
      });

      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onSelectHotel?.(hotel);
      });

      const marker = new mapboxgl.Marker({ element: el, anchor: "bottom" })
        .setLngLat([lng, lat])
        .addTo(map);

      hotelMarkerRef.current = marker;
    }
  }, [mapInstance, hotel, onSelectHotel, selectedDay]);

  // 3b-3. The picked day's other hotel pins: the hotel it starts from (dimmer) and, only while the night has no
  // chosen hotel, the options for it (a chosen hotel is the main hotel pin above)
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    dayHotelMarkersRef.current.forEach((m) => m.remove());
    dayHotelMarkersRef.current = [];
    const shown = new Set<string>();
    if (hotel) shown.add(hotel.id || hotel.name);
    const add = (option: HotelOption, dim: boolean) => {
      const key = option.id || option.name;
      const lat = option.location?.latitude;
      const lng = option.location?.longitude;
      if (!lat || !lng || shown.has(key)) return;
      shown.add(key);
      const el = createHotelPinElement({ name: option.name, price: option.priceFormatted });
      if (dim) el.style.opacity = "0.55";
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onSelectHotel?.(option);
      });
      dayHotelMarkersRef.current.push(new mapboxgl.Marker({ element: el, anchor: "bottom" }).setLngLat([lng, lat]).addTo(map));
    };
    // Only the hotel the traveler has (or was given) is pinned; the other options are for choosing from the day's
    // accommodation bar, and show here only while the night has no hotel yet.
    if (!hotel && selectedDay != null) for (const option of dayHotelOptions ?? []) add(option, false);
    if (dayStartHotel && selectedDay != null) add(dayStartHotel, true);
    return () => {
      dayHotelMarkersRef.current.forEach((m) => m.remove());
      dayHotelMarkersRef.current = [];
    };
  }, [mapInstance, dayHotelOptions, dayStartHotel, hotel, selectedDay, onSelectHotel]);

  // 3c. Dynamically gray out routes and flight paths when an additional activity is previewed
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    const hasPreview = Boolean(previewLocation);

    if (map.getLayer("route")) {
      try {
        const isDayFiltered = selectedDay != null;
        const color = hasPreview || isDayFiltered ? "#94a3b8" : "#f59e0b";
        const opacity = hasPreview ? 0.35 : isDayFiltered ? 0.6 : 0.85;
        map.setPaintProperty("route", "line-color", color);
        map.setPaintProperty("route", "line-opacity", opacity);
      } catch {
        // Guard against style transitions
      }
    }

    if (map.getLayer("route-day")) {
      try {
        const color = hasPreview ? "#94a3b8" : "#d97706";
        const opacity = hasPreview ? 0.35 : 0.95;
        map.setPaintProperty("route-day", "line-color", color);
        map.setPaintProperty("route-day", "line-opacity", opacity);
      } catch {
        // Guard against style transitions
      }
    }

    if (map.getLayer("flight")) {
      try {
        const color = hasPreview ? "#94a3b8" : "#0284c7";
        const opacity = hasPreview ? 0.35 : 1;
        map.setPaintProperty("flight", "line-color", color);
        map.setPaintProperty("flight", "line-opacity", opacity);
      } catch {
        // Guard against style transitions
      }
    }

    if (map.getLayer("flight-ground-origin")) {
      try {
        const color = hasPreview ? "#94a3b8" : "#f59e0b";
        const opacity = hasPreview ? 0.35 : 0.95;
        map.setPaintProperty("flight-ground-origin", "line-color", color);
        map.setPaintProperty("flight-ground-origin", "line-opacity", opacity);
      } catch {
        // Guard against style transitions
      }
    }

    if (map.getLayer("flight-ground-dest")) {
      try {
        const color = hasPreview ? "#94a3b8" : "#f59e0b";
        const opacity = hasPreview ? 0.35 : 0.95;
        map.setPaintProperty("flight-ground-dest", "line-color", color);
        map.setPaintProperty("flight-ground-dest", "line-opacity", opacity);
      } catch {
        // Guard against style transitions
      }
    }
  }, [mapInstance, previewLocation, selectedDay]);

  // 4. Driving route: from props, the session cache, or the backend (Mapbox Directions), drawn as a line layer.
  // When a specific day is selected, the full trip route is grayed out and the selected day's route is highlighted on top.
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;

    // A route is drawn once for what it depends on (the day, its hotels, its stretch of the route, the stops). The
    // props that make it up arrive one after another when a day is picked, so drawing waits for the hotels to be
    // looked up (at most DATA_WAIT_MS) and for the rest to settle, and a draw whose inputs are the same as the one
    // already drawn (or under way) is skipped.
    const waitingForHotels = selectedDay != null && dayDataReady === false;
    const timer = setTimeout(() => {
      if (routeJobRef.current?.key === routeKey) return;
      routeJobRef.current?.cancel();
      const cancel = drawRoutes(map);
      routeJobRef.current = { key: routeKey, cancel: typeof cancel === "function" ? cancel : () => {} };
    }, waitingForHotels ? DATA_WAIT_MS : ROUTE_SETTLE_MS);
    return () => clearTimeout(timer);

    function drawRoutes(map: mapboxgl.Map): void | (() => void) {
    // Filter valid stops with coordinates
    const validStops = locations
      .map((loc) => ({ loc, coords: getNormalizedCoords(loc) }))
      .filter(
        (item): item is { loc: TripLocation; coords: LatLng } =>
          item.coords !== null
      );

    const isDayFiltered = selectedDay != null;
    let isCancelled = false;

    // Helper: Render full route line (amber when viewing all days, grayed-out when viewing a specific day or previewing)
    const renderFullPolyline = (points: LatLng[], isDirectFallback = false) => {
      currentRoutePointsRef.current = points;
      const isPreview = Boolean(previewLocationRef.current);
      const paint = isPreview
        ? isDirectFallback
          ? ROUTE_PAINT_GRAY_DOTTED
          : ROUTE_PAINT_GRAY
        : isDayFiltered
          ? isDirectFallback
            ? ROUTE_PAINT_GRAY_DOTTED
            : ROUTE_PAINT_GRAY
          : isDirectFallback
            ? ROUTE_PAINT_DOTTED
            : ROUTE_PAINT_SOLID;
      setLine(map, "route", points, paint);

      if (!isDayFiltered) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        if (!isPreview) {
          fitMapToRouteAndPins({ extraRoutePoints: points, onlyIfUntouched: true, animate: framedOnceRef.current });
        }
      }
    };

    // Helper: Render the highlighted route for the selected day
    const renderDayPolyline = (points: LatLng[], isDirectFallback = false) => {
      currentDayRoutePointsRef.current = points;
      const isPreview = Boolean(previewLocationRef.current);
      setLine(
        map,
        "route-day",
        points,
        isPreview
          ? isDirectFallback
            ? ROUTE_PAINT_GRAY_DOTTED
            : ROUTE_PAINT_GRAY
          : isDirectFallback
            ? ROUTE_PAINT_DAY_DOTTED
            : ROUTE_PAINT_DAY_HIGHLIGHT
      );
      if (!isPreview) {
        // The day's pins (and hotel) were framed when the day was picked. A route that stays inside that frame needs
        // no second camera move: moving again mid-glide is what had the map blank out while its tiles reloaded.
        const framed = new mapboxgl.LngLatBounds();
        for (const s of validStops) if ((s.loc.dayNumber ?? 1) === selectedDay) framed.extend([s.coords.lng, s.coords.lat]);
        const h = toPoint(hotel);
        if (h) framed.extend([h.lng, h.lat]);
        const inside =
          !framed.isEmpty() &&
          points.every((p) => {
            const padLng = (framed.getEast() - framed.getWest()) * 0.15;
            const padLat = (framed.getNorth() - framed.getSouth()) * 0.15;
            return (
              p.lng >= framed.getWest() - padLng && p.lng <= framed.getEast() + padLng &&
              p.lat >= framed.getSouth() - padLat && p.lat <= framed.getNorth() + padLat
            );
          });
        if (!inside) fitMapToRouteAndPins({ extraRoutePoints: points, onlyIfUntouched: true, animate: true });
      }
    };

    // The picked day's route, the same for every trip type. It starts where the traveler wakes up (the hotel the night
    // before; a road trip's first day starts at the origin city; a destination trip at the day's own hotel; with no
    // hotel, at the day's first pin), goes through the day's pins in order, and ends at the hotel for the night. It
    // follows real roads: the planner's own stretch of the route is shown at once on a road trip, then replaced by
    // the routed path, and only a failed lookup falls back to a dotted line between the points.
    const toPoint = (h: HotelOption | null | undefined): LatLng | null =>
      h?.location?.latitude && h.location.longitude ? { lat: h.location.latitude, lng: h.location.longitude } : null;
    const buildSequence = (fullPoints: LatLng[] | null, useHotels = true): LatLng[] => {
      const days = validStops.map((s) => s.loc.dayNumber ?? 1);
      const route = fullPoints ?? routePoints ?? null;
      const pins = validStops.filter((s) => (s.loc.dayNumber ?? 1) === selectedDay).map((s) => s.coords);
      // A destination trip's day is spent in one city. One that begins or ends at a hotel in another (the morning
      // flight to an additional destination, the one back, or hotels from before the plan was regenerated) leaves
      // that hotel out, so no road is drawn between the cities. A day with no pins of its own (a driven travel day)
      // keeps its hotels: that drive is the day.
      const flownBetweenCities = tripType === "destination" && pins.length > 0;
      const sameCity = (h: LatLng | null, pin: LatLng | undefined) =>
        !flownBetweenCities || !h || !pin || haversineKm(h, pin) <= FLOWN_CITY_APART_KM;
      const before = useHotels ? toPoint(dayStartHotel) : null;
      const after = useHotels ? toPoint(hotel) : null;
      return buildDaySequence({
        pins,
        hotelBefore: sameCity(before, pins[0]) ? before : null,
        hotelAfter: sameCity(after, pins[pins.length - 1]) ? after : null,
        span: tripType === "destination" ? null : dayRouteSpan,
        route,
        origin: startCoords ?? route?.[0] ?? (startCityName ? lookupKnownAirportOrCityCoords(startCityName) : null),
        isFirstDay: selectedDay === Math.min(...days),
        destinationTrip: tripType === "destination",
      });
    };

    const drawDayRoute = (fullPoints: LatLng[] | null) => {
      // No hotel at either end of a driving day: show the route actually taken that day, not a line routed afresh.
      const route = fullPoints ?? routePoints ?? null;
      if (
        dayRouteSpan && route &&
        usesRouteAsDriven({
          hotelBefore: toPoint(dayStartHotel), hotelAfter: toPoint(hotel), span: dayRouteSpan, route,
          destinationTrip: tripType === "destination",
        })
      ) {
        const driven = sliceRouteByKm(route, dayRouteSpan.fromKm, dayRouteSpan.toKm, dayRouteSpan.totalKm);
        if (driven.length >= 2) {
          renderDayPolyline(driven, false);
          const miles = (dayRouteSpan.toKm - dayRouteSpan.fromKm) * 0.621371;
          queueMicrotask(() => {
            setIsFromCache(true);
            setRouteInfo({ distance: `${miles.toFixed(1)} mi`, duration: undefined });
          });
          return;
        }
      }

      const seq = buildSequence(fullPoints);
      if (seq.length < 2) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        queueMicrotask(() => {
          setIsFromCache(false);
          setRouteInfo(null);
        });
        return;
      }

      let shownQuick = false;
      if (fullPoints && tripType !== "destination" && dayRouteSpan) {
        // A driving day: its own stretch of the route, joined to its hotels, at once, until the routed line
        // replaces it.
        const stretch = sliceRouteByKm(fullPoints, dayRouteSpan.fromKm, dayRouteSpan.toKm, dayRouteSpan.totalKm);
        const quick = withHotelEnds(stretch, toPoint(dayStartHotel), toPoint(hotel));
        if (quick.length >= 2) {
          renderDayPolyline(quick, false);
          shownQuick = true;
        }
      }

      const dayCacheKey = `day-${selectedDay}::${seq.map((p) => `${p.lat.toFixed(4)},${p.lng.toFixed(4)}`).join("|")}`;
      const cachedDayRoute = getCachedRoute(dayCacheKey);
      // A kept line is only used if it covers the day: earlier versions kept lines with an end cut off.
      if (cachedDayRoute && cachedDayRoute.points.length > 0 && coversEnds(cachedDayRoute.points, seq)) {
        renderDayPolyline(cachedDayRoute.points, false);
        queueMicrotask(() => {
          setIsFromCache(true);
          setRouteInfo({ distance: cachedDayRoute.totalDistance, duration: cachedDayRoute.totalDuration });
        });
        return;
      }

      // The whole day first; if that can't be routed, the same day with the route's own ends in place of the hotels
      // (a hotel off the road is the usual reason). Never a shorter day: a line that does not start and end where
      // the day does would leave this day ending, or the next one starting, far from where the road was left.
      const candidates: LatLng[][] = [seq];
      const withoutHotels = buildSequence(fullPoints, false);
      if (withoutHotels.length >= 2 && JSON.stringify(withoutHotels) !== JSON.stringify(seq)) {
        candidates.push(withoutHotels);
      }
      queueMicrotask(() => setIsFromCache(false));
      (async () => {
        for (const cand of candidates) {
          try {
            const dayData = await computeDrivingRoute(cand.map((p) => ({ latitude: p.lat, longitude: p.lng })));
            if (isCancelled) return;
            if (dayData && dayData.points && dayData.points.length > 0 && coversEnds(dayData.points, cand)) {
              // Routed without the hotels (they couldn't be routed to): still joined up to them, so the day
              // reaches tonight's hotel area.
              if (cand === withoutHotels && tripType !== "destination") {
                dayData.points = withHotelEnds(dayData.points, toPoint(dayStartHotel), toPoint(hotel));
              }
              setCachedRouteData(dayCacheKey, {
                points: dayData.points,
                overviewPolyline: dayData.overviewPolyline,
                totalDistance: dayData.distanceText,
                totalDuration: dayData.durationText,
              });
              renderDayPolyline(dayData.points, false);
              setRouteInfo({ distance: dayData.distanceText, duration: dayData.durationText });
              return;
            }
          } catch {
            // try the next way of asking
          }
        }
        // Nothing could be routed: a driving day keeps its stretch of the route (drawn above); any other day is
        // drawn straight through all its points, dotted, rather than cut short.
        if (!isCancelled && !shownQuick) renderDayPolyline(seq, true);
      })();
    };

    // Case 1: Destination Trips
    // Paths only show up when a user presses on a specific day; no routes shown when viewing all days.
    if (tripType === "destination") {
      if (map.getSource("route")) setLine(map, "route", null, ROUTE_PAINT_SOLID);
      currentRoutePointsRef.current = null;

      if (!isDayFiltered) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        queueMicrotask(() => {
          setIsFromCache(false);
          setRouteInfo(null);
        });
        return;
      }

      drawDayRoute(null);
      return () => {
        isCancelled = true;
      };
    }

    // Case 2: Road Trips (requires at least 2 stops for the corridor route)
    if (routePending && !(routePoints && routePoints.length > 0)) return; // drawn once the planner's route is here
    if (validStops.length < 2) {
      if (map.getSource("route")) setLine(map, "route", null, ROUTE_PAINT_SOLID);
      if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
      currentRoutePointsRef.current = null;
      currentDayRoutePointsRef.current = null;
      queueMicrotask(() => {
        setIsFromCache(false);
        setRouteInfo(null);
      });
      return;
    }

    const fullCacheKey = generateRouteCacheKey(locations);

    // 1. Resolve & draw the full trip route first (so other days are always visible in gray when a day is selected)
    const applyDayHighlight = (fullPoints: LatLng[]) => {
      if (isDayFiltered) drawDayRoute(fullPoints);
    };

    // Step A: Explicit route points provided via props (e.g. from backend two-tier response)
    if (routePoints && routePoints.length > 0) {
      renderFullPolyline(routePoints, false);
      if (!isDayFiltered) {
        queueMicrotask(() => {
          setIsFromCache(true);
          setRouteInfo({
            distance: routeDistance || undefined,
            duration: routeDuration || undefined,
          });
        });
      } else {
        applyDayHighlight(routePoints);
      }
      return () => {
        isCancelled = true;
      };
    }

    // Step B: Check Cache First! (Zero network requests)
    const cachedRoute = getCachedRoute(fullCacheKey);
    if (cachedRoute && cachedRoute.points.length > 0) {
      renderFullPolyline(cachedRoute.points, false);
      if (!isDayFiltered) {
        queueMicrotask(() => {
          setIsFromCache(true);
          setRouteInfo({
            distance: cachedRoute.totalDistance,
            duration: cachedRoute.totalDuration,
          });
        });
      } else {
        applyDayHighlight(cachedRoute.points);
      }
      return () => {
        isCancelled = true;
      };
    }

    // Step C: Cache miss -> Request driving route from the backend (routing keys stay server-side)
    queueMicrotask(() => setIsFromCache(false));

    computeDrivingRoute(validStops.map((s) => ({ latitude: s.coords.lat, longitude: s.coords.lng })))
      .then((data) => {
        if (isCancelled) return;
        if (data && data.points && data.points.length > 0) {
          setCachedRouteData(fullCacheKey, {
            points: data.points,
            overviewPolyline: data.overviewPolyline,
            totalDistance: data.distanceText,
            totalDuration: data.durationText,
          });
          renderFullPolyline(data.points, false);
          if (!isDayFiltered) {
            setRouteInfo({
              distance: data.distanceText,
              duration: data.durationText,
            });
          } else {
            applyDayHighlight(data.points);
          }
        } else {
          // Direct fallback connecting stops if backend returned no points (dotted line)
          const fallbackPts = validStops.map((s) => s.coords);
          renderFullPolyline(fallbackPts, true);
          if (isDayFiltered) applyDayHighlight(fallbackPts);
        }
      })
      .catch(() => {
        if (isCancelled) return;
        // Direct fallback connecting stops (dotted line)
        const fallbackPts = validStops.map((s) => s.coords);
        renderFullPolyline(fallbackPts, true);
        if (isDayFiltered) applyDayHighlight(fallbackPts);
      });

    return () => {
      isCancelled = true;
    };
    }

  }, [mapInstance, locations, fitMapToRouteAndPins, routePoints, routeDistance, routeDuration, tripType, routeKey, dayDataReady]);

  // 5. The trip's flights, drawn city to city (see lib/flightLegs): one arc per flight. They don't wait for, or depend
  // on, any flight having been found. On the all-days view every arc is highlighted; with one flight picked in the day
  // bar only it is, the others and the pins grayed out. A single itinerary day shows none.
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    const clear = () => {
      try {
        for (const id of flightLineIdsRef.current) {
          if (map.getSource(id)) setLine(map, id, null, FLIGHT_PAINT);
        }
      } catch {
        // Map is tearing down
      }
      flightLineIdsRef.current = [];
      flightMarkersRef.current.forEach((m) => {
        try { m.remove(); } catch {}
      });
      flightMarkersRef.current = [];
    };
    clear();
    const legs = flightLegs ?? [];
    if (tripType !== "destination" || selectedDay != null || legs.length === 0) return clear;

    let isCancelled = false;
    const picked = activeFlightLeg != null ? legs[activeFlightLeg] : null;
    // A flight and its return are one route: picking either one highlights both, and everything else is grayed.
    const onPickedRoute = (leg: FlightLegView) =>
      picked != null &&
      ((picked.from === leg.from && picked.to === leg.to) || (picked.from === leg.to && picked.to === leg.from));

    // Cities are needed only where a flight's airport isn't known (the airport nearest the city stands in), and for
    // where the trip starts (shown beside the airport it flies from). The cities already known (the trip's own, the
    // built-in list, the places looked up before) are drawn at once, as the map opens; any others are looked up and
    // added when found.
    const fromPlan = new Map<string, LatLng>();
    for (const leg of legs) {
      if (leg.fromCoords) fromPlan.set(leg.from, leg.fromCoords);
      if (leg.toCoords) fromPlan.set(leg.to, leg.toCoords);
    }
    const known = (name: string): LatLng | null => {
      const planned = fromPlan.get(name);
      if (planned) return planned;
      if (startCityName && name === startCityName && startCoords) return startCoords;
      if (destinationCityName && name === destinationCityName && destinationCoords) return destinationCoords;
      return lookupKnownAirportOrCityCoords(name);
    };
    const outLeg = legs.find((leg) => leg.kind === "out") ?? null;
    const needed = new Set<string>();
    for (const leg of legs) {
      if (!leg.fromAirport) needed.add(leg.from);
      if (!leg.toAirport) needed.add(leg.to);
    }
    if (outLeg) needed.add(outLeg.from);
    const cities = new Map<string, LatLng | null>([...needed].map((name) => [name, known(name)]));

    type FlightEnd = { key: string; at: LatLng; title: string; isAirport: boolean };
    /** Where a flight leaves from or lands: its airport, else the known airport nearest its city, else the city. */
    const endOf = (leg: FlightLegView, side: "from" | "to"): FlightEnd | null => {
      const airport = side === "from" ? leg.fromAirport : leg.toAirport;
      const name = side === "from" ? leg.from : leg.to;
      if (airport) {
        return { key: airport.iata || `${airport.lat},${airport.lng}`, at: { lat: airport.lat, lng: airport.lng },
          title: airport.iata ? `${airport.iata} · ${airport.name}` : airport.name, isAirport: true };
      }
      const cityAt = cities.get(name);
      if (!cityAt) return null;
      const near = nearestKnownAirport(cityAt);
      if (near) {
        return { key: near.code, at: { lat: near.lat, lng: near.lng },
          title: `${near.code} · the airport nearest ${name.split(",")[0]}`, isAirport: true };
      }
      return { key: `city:${name}`, at: cityAt, title: name.split(",")[0], isAirport: false };
    };

    /** The trip's starting place and the airport it flies from, when they're far enough apart to show both. */
    const startAndAirport = (): { start: LatLng; airport: FlightEnd; name: string } | null => {
      if (!outLeg) return null;
      const start = cities.get(outLeg.from);
      const airport = endOf(outLeg, "from");
      if (!start || !airport || !airport.isAirport) return null;
      return haversineKm(start, airport.at) > START_APART_KM ? { start, airport, name: outLeg.from.split(",")[0] } : null;
    };

    const draw = () => {
      clear();
      // One pin per airport the flights use (grayed when the picked flight doesn't touch it).
      const pins = new Map<string, FlightEnd & { onPicked: boolean }>();
      legs.forEach((leg, i) => {
        const from = endOf(leg, "from");
        const to = endOf(leg, "to");
        if (!from || !to) return;
        const id = `flight-leg-${i}`;
        flightLineIdsRef.current.push(id);
        const grayed = picked != null && !onPickedRoute(leg);
        setLine(
          map,
          id,
          greatCirclePoints(from.at, to.at, 48),
          grayed ? { ...FLIGHT_PAINT, "line-color": "#94a3b8", "line-opacity": 0.35 } : FLIGHT_PAINT,
        );
        for (const end of [from, to]) {
          const seen = pins.get(end.key);
          pins.set(end.key, { ...end, onPicked: Boolean(seen?.onPicked) || onPickedRoute(leg) });
        }
      });
      // The picked route is drawn above the rest.
      if (picked) {
        legs.forEach((leg, i) => {
          try {
            if (onPickedRoute(leg) && map.getLayer(`flight-leg-${i}`)) map.moveLayer(`flight-leg-${i}`);
          } catch {
            // style still changing
          }
        });
      }

      // Where the trip starts, joined to the airport it flies from by a short dashed line on the ground.
      const startLeg = startAndAirport();
      if (startLeg) {
        const grayed = picked != null && picked.kind !== "out" && picked.kind !== "back";
        flightLineIdsRef.current.push("flight-ground-start");
        setLine(map, "flight-ground-start", [startLeg.start, startLeg.airport.at], {
          ...GROUND_PAINT,
          ...(grayed ? { "line-opacity": 0.35 } : {}),
        });
        const el = createStartElement(`${startLeg.name}: where the trip starts (it flies from ${startLeg.airport.key})`, grayed);
        flightMarkersRef.current.push(
          new mapboxgl.Marker({ element: el, anchor: "center" }).setLngLat([startLeg.start.lng, startLeg.start.lat]).addTo(map),
        );
      }

      for (const pin of pins.values()) {
        const grayed = picked != null && !pin.onPicked;
        const el = createPinElement({
          fill: grayed ? "#94a3b8" : "#0284c7",
          fillOpacity: grayed ? 0.65 : 1,
          stroke: grayed ? "#cbd5e1" : "#ffffff",
          strokeWidth: 2,
          scale: 1.2,
          zIndex: 118,
          label: "",
          icon: "plane",
          labelColor: "#ffffff",
          fontSize: "12px",
          title: pin.title,
        });
        flightMarkersRef.current.push(
          new mapboxgl.Marker({ element: el, anchor: "bottom" }).setLngLat([pin.at.lng, pin.at.lat]).addTo(map),
        );
      }
    };

    // The picked flight fills the view.
    const frame = () => {
      const from = picked ? endOf(picked, "from") : null;
      const to = picked ? endOf(picked, "to") : null;
      if (!from || !to) return;
      const bounds = new mapboxgl.LngLatBounds();
      for (const p of greatCirclePoints(from.at, to.at, 12)) bounds.extend([p.lng, p.lat]);
      map.fitBounds(bounds, { padding: FIT_PADDING, maxZoom: 8, duration: GLIDE_MS });
    };

    // With no flight picked, the all-days view shows the whole trip: its pins, every airport and where it starts.
    const frameWholeTrip = () => {
      if (picked) return;
      const points: LatLng[] = [];
      for (const leg of legs) {
        for (const end of [endOf(leg, "from"), endOf(leg, "to")]) if (end) points.push(end.at);
      }
      const startLeg = startAndAirport();
      if (startLeg) points.push(startLeg.start);
      if (points.length > 0) fitMapToRouteAndPins({ extraRoutePoints: points, onlyIfUntouched: true, animate: false });
    };

    draw();
    frame();
    frameWholeTrip();

    const missing = [...cities.keys()].filter((name) => !cities.get(name));
    if (missing.length > 0) {
      (async () => {
        await Promise.all(
          missing.map(async (name) => {
            try {
              cities.set(name, (await geocodeViaBackend(name)) ?? null);
            } catch {
              cities.set(name, null);
            }
            if (!cities.get(name)) console.warn(`Flight arc skipped: couldn't locate ${name}`);
          }),
        );
        if (isCancelled) return;
        draw();
        frame();
        frameWholeTrip();
      })();
    }

    return () => {
      isCancelled = true;
      clear();
    };
  }, [mapInstance, tripType, selectedDay, flightLegs, activeFlightLeg, startCityName, destinationCityName, startCoords, destinationCoords, fitMapToRouteAndPins]);

  // 6. The viewer's own position while sharing: one marker, created when a fix first arrives and moved on
  // later ones. The map doesn't pan to it, since the traveler may be far from the trip while planning.
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    setAccuracyCircles(
      map,
      SELF_ACCURACY_SOURCE,
      selfPosition ? [{ center: selfPosition, radiusMeters: selfPosition.accuracy, color: SELF_COLOR }] : [],
    );
    if (!selfPosition) {
      selfMarkerRef.current?.remove();
      selfMarkerRef.current = null;
      return;
    }
    if (selfMarkerRef.current) {
      selfMarkerRef.current.setLngLat([selfPosition.lng, selfPosition.lat]);
      return;
    }

    const el = createLocationDot(SELF_COLOR, "Your location", { pulse: true });

    const popupContent = document.createElement("div");
    popupContent.style.cssText = "font-size: 12px; font-weight: 600;";
    popupContent.textContent = "You are here";

    selfMarkerRef.current = new mapboxgl.Marker({ element: el, anchor: "center" })
      .setLngLat([selfPosition.lng, selfPosition.lat])
      .setPopup(new mapboxgl.Popup({ offset: 12, closeButton: false }).setDOMContent(popupContent))
      .addTo(map);
  }, [mapInstance, selfPosition]);

  // The marker belongs to one map instance: drop it when the map is replaced or unmounted.
  useEffect(
    () => () => {
      selfMarkerRef.current?.remove();
      selfMarkerRef.current = null;
    },
    [mapInstance],
  );

  // 7. Other members sharing their location: one pin each, moved in place on every poll, removed when they
  // stop sharing. Clicking a pin shows who it is and when the position was sent.
  useEffect(() => {
    const map = mapInstance;
    if (!isLiveMap(map)) return;
    const pins = memberPinsRef.current;
    const now = Date.now();
    const current = new Set<string>();
    for (const loc of memberLocations ?? []) {
      current.add(loc.userId);
      let pin = pins.get(loc.userId);
      if (!pin) {
        pin = createMemberPin(map, loc);
        pins.set(loc.userId, pin);
      }
      updateMemberPin(pin, loc, now);
    }
    for (const [userId, pin] of pins) {
      if (current.has(userId)) continue;
      pin.marker.remove();
      pins.delete(userId);
    }
    setAccuracyCircles(
      map,
      MEMBER_ACCURACY_SOURCE,
      (memberLocations ?? [])
        .filter((loc) => loc.accuracy != null)
        .map((loc) => ({
          center: { lat: loc.latitude, lng: loc.longitude },
          radiusMeters: loc.accuracy ?? 0,
          color: memberColor(loc.userId),
          faded: isStale(loc.updatedAt, now),
        })),
    );
  }, [mapInstance, memberLocations]);

  // Member pins belong to one map instance: drop them when the map is replaced or unmounted.
  useEffect(() => {
    const pins = memberPinsRef.current;
    return () => {
      for (const pin of pins.values()) {
        try {
          pin.marker.remove();
        } catch {
          // ignore
        }
      }
      pins.clear();
    };
  }, [mapInstance]);

  // The locations panel: center on someone (null is you) and open their pin's popup.
  const focusOnPerson = useCallback(
    (userId: string | null) => {
      const map = mapInstance;
      if (!isLiveMap(map)) return;
      if (userId === null) {
        if (!selfPosition) return;
        focusOnPosition(map, selfPosition, selfPosition.accuracy);
        if (selfMarkerRef.current) openPopup(selfMarkerRef.current);
        return;
      }
      const loc = memberLocations?.find((m) => m.userId === userId);
      if (!loc) return;
      focusOnPosition(map, { lat: loc.latitude, lng: loc.longitude }, loc.accuracy);
      const pin = memberPinsRef.current.get(userId);
      if (pin) openPopup(pin.marker);
    },
    [mapInstance, selfPosition, memberLocations],
  );

  if (!hasMapData) {
    return (
      <div className={`flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none ${className}`}>
        <div className="w-12 h-12 rounded-full bg-border/40 flex items-center justify-center mb-3 text-muted">
          <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" />
          </svg>
        </div>
        <p className="text-sm font-semibold text-ink">No map data</p>
        <p className="text-xs text-muted mt-1 max-w-xs">
          Your route and stop locations will appear here once loaded.
        </p>
      </div>
    );
  }

  return (
    // `isolate`: the pins' z-indexes (up to 120, to stack them among themselves) stay inside the map, so
    // the page's overlays on top of it (route bar, suggested stops) are never covered by a pin.
    <div
      className={`relative isolate w-full h-full ${className} ${
        pinsHidden ? "[&_.mapboxgl-marker]:invisible" : ""
      }`}
    >
      {/* Map Canvas */}
      <div ref={containerRef} className="w-full h-full" />

      {/* Expanded Hand of Cards Overlay */}
      {expandedDeck && (
        <ExpandedCardDeck
          tripId={tripId}
          deck={expandedDeck}
          onClose={() => setExpandedDeck(null)}
          onOpenPhoto={onOpenPhoto}
          onOpenJournal={onOpenJournal}
          onSelectLocation={onSelectLocation}
        />
      )}

      {/* A road trip's route on its way: the map stays covered rather than drawing a guess and correcting it, and
          uncovers a moment after the route arrives, once the line has been drawn. */}
      {!loading && !error && tripType !== "destination" && (
        <div
          aria-hidden={!routePending}
          className={`absolute inset-0 z-10 flex items-center justify-center bg-surface transition-opacity duration-300 ${
            routePending ? "opacity-100" : "pointer-events-none opacity-0 delay-500"
          }`}
        >
          <div className="flex items-center gap-3 bg-panel border border-border px-4 py-2.5 rounded-xl shadow-md">
            <div className="w-4 h-4 rounded-full border-2 border-amber border-t-transparent animate-spin" />
            <span className="text-xs font-medium text-ink">Loading route…</span>
          </div>
        </div>
      )}

      {/* Loading Spinner */}
      {loading && (
        <div className="absolute inset-0 bg-surface/80 flex items-center justify-center backdrop-blur-sm z-10">
          <div className="flex items-center gap-3 bg-panel border border-border px-4 py-2.5 rounded-xl shadow-md">
            <div className="w-4 h-4 rounded-full border-2 border-amber border-t-transparent animate-spin" />
            <span className="text-xs font-medium text-ink">Loading map…</span>
          </div>
        </div>
      )}

      {/* Error Notice: the map couldn't load, so list the stops instead */}
      {error && (
        <div className="absolute top-4 left-4 right-4 bg-red-50 dark:bg-red-950/90 border border-red-200 dark:border-red-800 p-4 rounded-xl shadow-lg text-xs text-red-800 dark:text-red-200 z-20">
          <div className="flex items-start gap-2">
            <svg
              className="w-5 h-5 text-red-600 shrink-0 mt-0.5"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
              />
            </svg>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <p className="font-semibold text-sm">Map unavailable</p>
                <button
                  type="button"
                  onClick={() => setError(null)}
                  className="px-2 py-0.5 rounded bg-red-200/60 dark:bg-red-800 text-red-900 dark:text-red-100 hover:bg-red-300 transition-colors font-medium text-[11px]"
                >
                  Dismiss
                </button>
              </div>
              <p className="mt-1 leading-relaxed">{error}</p>
              <div className="mt-3 space-y-1">
                {locations.map((loc, idx) => {
                  const coords = getNormalizedCoords(loc);
                  return (
                    <button
                      type="button"
                      key={loc.id}
                      onClick={() => onSelectLocation?.(loc)}
                      className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left hover:bg-red-100 dark:hover:bg-red-900/50"
                    >
                      <span>
                        {idx + 1}. {loc.name}
                      </span>
                      {coords && (
                        <span className="font-mono text-[10px] opacity-70">
                          {coords.lat.toFixed(2)}, {coords.lng.toFixed(2)}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Route Badge, Flight Badge & Cache Status, with the shared-locations panel under them */}
      {!loading && !error && (
        <div
          className={`absolute top-4 ${selectedFlight || tripType === "destination" ? "" : "left-4"} z-10 flex flex-col items-start gap-2 pointer-events-none`}
          // Beside the flight button (its width is set by the planning page, 1rem in from the edge), 0.5rem apart.
          style={selectedFlight || tripType === "destination" ? { left: "calc(var(--flight-widget-w, 8rem) + 1.5rem)" } : undefined}
        >
          {/* Only when there's a badge to show: an empty row would still take the column's gap and push the
              Locations panel below the other pills along the top of the map. */}
          {(previewLocation || routeInfo) && (
          <div className="flex items-center gap-2 flex-wrap pointer-events-none [&>*]:pointer-events-auto">
            {previewLocation && (
              <div className="bg-panel/95 backdrop-blur border border-amber/70 px-3 py-1.5 rounded-full shadow-md text-xs font-semibold text-ink flex items-center gap-2 animate-in fade-in zoom-in-95 duration-150">
                <span className="w-2.5 h-2.5 rounded-full bg-amber animate-ping shrink-0" />
                <span className="truncate max-w-[180px] sm:max-w-[260px]">
                  Previewing: <strong className="text-amber">{previewLocation.name}</strong>
                </span>
                {onDismissPreview && (
                  <button
                    type="button"
                    onClick={onDismissPreview}
                    className="ml-1 text-muted hover:text-ink cursor-pointer border-0 bg-transparent p-0.5 rounded-full hover:bg-surface transition-colors flex items-center justify-center leading-none"
                    title="Return to full route view"
                    aria-label="Return to full route view"
                  >
                    ✕
                  </button>
                )}
              </div>
            )}
            {routeInfo && (
              <div className="bg-panel/90 backdrop-blur border border-border px-3 py-1 rounded-full shadow-sm text-[11px] font-medium text-ink">
                {routeInfo.distance && <span>{routeInfo.distance}</span>}
                {routeInfo.distance && routeInfo.duration && <span className="mx-1 text-muted">•</span>}
                {routeInfo.duration && <span className="text-muted">{routeInfo.duration} drive</span>}
              </div>
            )}
          </div>
          )}
          <div className="pointer-events-auto">
            <LocationsPanel self={selfPosition ?? null} members={memberLocations ?? []} onFocus={focusOnPerson} />
          </div>
        </div>
      )}
    </div>
  );
}
