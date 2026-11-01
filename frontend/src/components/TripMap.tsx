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
  getTripFlightRoute,
  getFlightRoutePreview,
  type FlightRouteResult,
  type HotelOption,
} from "@/lib/api";
import { getRoadTripClusters, type ClusteredStop } from "@/lib/mapClustering";
import { SELF_COLOR, formatAgo, isStale, memberColor } from "@/lib/memberDisplay";
import LocationsPanel from "@/components/LocationsPanel";

export type TripMapProps = {
  locations: TripLocation[];
  selectedLocation?: TripLocation | null;
  onSelectLocation?: (location: TripLocation) => void;
  selectedDay?: number | null;
  tripId?: string;
  className?: string;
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
  hotel?: HotelOption | null;
  onSelectHotel?: (hotel: HotelOption) => void;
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

import { lookupKnownAirportOrCityCoords, lookupAirportCoords, geocodeViaBackend } from "@/lib/cityCoords";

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
  labelColor: string;
  fontSize: string;
  title: string;
};

/** A teardrop pin with a label inside its head, anchored at its tip. The outer element is Mapbox's to
 * position (absolutely, via transform), so it must not set `position` itself; the label is placed inside
 * a relative wrapper instead. */
function createPinElement(style: PinStyle): HTMLDivElement {
  const size = 24 * style.scale;
  const el = document.createElement("div");
  el.title = style.title;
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
  if (span) span.textContent = style.label;
  return el;
}

function updatePinElement(el: HTMLDivElement, style: PinStyle): void {
  const size = 24 * style.scale;
  el.title = style.title;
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
    span.textContent = style.label;
  }
}

/** A standout preview pin for an additional activity being inspected, with a pulsing radar beacon and title tag. */
function createPreviewPinElement(opts: { title: string }): HTMLDivElement {
  const size = 36;
  const el = document.createElement("div");
  el.title = opts.title;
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
      <span style="position:absolute;left:0;right:0;top:${size * 0.18}px;text-align:center;color:#ffffff;
                   font-weight:800;font-size:14px;line-height:1;pointer-events:none;font-family:inherit">✦</span>
      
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
  el.title = opts.name;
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
      <span style="position:absolute;left:0;right:0;top:${size * 0.16}px;text-align:center;color:#ffffff;
                   font-size:13px;line-height:1;pointer-events:none;font-family:inherit">🏨</span>
    </div>`;
  return el;
}

/** A circular count badge (no teardrop pin) used for overview clusters to show the number of stops inside. */
function createCircleBadgeElement(opts: {
  countText: string;
  isSelected: boolean;
  title: string;
}): HTMLDivElement {
  const size = opts.isSelected ? 44 : 38;
  const fill = opts.isSelected ? "#d97706" : "#f59e0b";
  const el = document.createElement("div");
  el.title = opts.title;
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
    if (!map.isStyleLoaded()) {
      map.once("styledata", () => {
        try {
          if (map && !map._removed) {
            setLine(map, id, points, paint);
          }
        } catch {
          // ignore
        }
      });
      return;
    }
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
const FLIGHT_PAINT: LineLayerSpecification["paint"] = {
  "line-color": "#0284c7", // Sky Blue
  "line-opacity": 1,
  "line-width": 4,
  "line-dasharray": [0.1, 2.5],
};
const GROUND_TRANSIT_PAINT: LineLayerSpecification["paint"] = {
  "line-color": "#f59e0b", // Amber ground transit connecting city to nearby airport
  "line-opacity": 0.95,
  "line-width": 3.5,
  "line-dasharray": [1.5, 1.5],
};

function haversineDistanceKm(p1: LatLng, p2: LatLng): number {
  const R = 6371;
  const dLat = ((p2.lat - p1.lat) * Math.PI) / 180;
  const dLng = ((p2.lng - p1.lng) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos((p1.lat * Math.PI) / 180) *
      Math.cos((p2.lat * Math.PI) / 180) *
      Math.sin(dLng / 2) *
      Math.sin(dLng / 2);
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

/** Extract the contiguous sub-polyline from `fullPoints` spanning `dayStops[0]` through `dayStops[last]`. */
function sliceRoutePolylineForStops(
  fullPoints: LatLng[],
  dayStops: { coords: LatLng }[]
): LatLng[] {
  if (dayStops.length < 2) return [];
  if (fullPoints.length < 2) return dayStops.map((s) => s.coords);

  const distSq = (a: LatLng, b: LatLng) => {
    const dLat = a.lat - b.lat;
    const dLng = a.lng - b.lng;
    return dLat * dLat + dLng * dLng;
  };

  const firstCoord = dayStops[0].coords;
  const lastCoord = dayStops[dayStops.length - 1].coords;

  let startIdx = 0;
  let bestStartDist = Infinity;
  for (let i = 0; i < fullPoints.length; i++) {
    const d = distSq(fullPoints[i], firstCoord);
    if (d < bestStartDist) {
      bestStartDist = d;
      startIdx = i;
    }
  }

  let endIdx = startIdx;
  let bestEndDist = Infinity;
  for (let i = startIdx; i < fullPoints.length; i++) {
    const d = distSq(fullPoints[i], lastCoord);
    if (d <= bestEndDist) {
      bestEndDist = d;
      endIdx = i;
    }
  }

  if (endIdx <= startIdx) {
    // Fallback global search if stop order in polyline is reversed
    for (let i = 0; i < fullPoints.length; i++) {
      const d = distSq(fullPoints[i], lastCoord);
      if (d < bestEndDist) {
        bestEndDist = d;
        endIdx = i;
      }
    }
  }

  const lo = Math.min(startIdx, endIdx);
  const hi = Math.max(startIdx, endIdx);
  if (hi - lo >= 1) {
    return fullPoints.slice(lo, hi + 1);
  }
  return dayStops.map((s) => s.coords);
}

const DEFAULT_CENTER = { lat: 39.8283, lng: -98.5795 }; // Geographic center of USA
// Road-trip pins combine into clusters only when zoomed far out (< 7.5); destination city clusters only below zoom 10.
const OVERVIEW_ZOOM_THRESHOLD = 7.5;
const DESTINATION_OVERVIEW_ZOOM_THRESHOLD = 10;
const FIT_PADDING = { top: 60, bottom: 90, left: 60, right: 60 };
const GLIDE_MS = 600; // camera moves the traveler asked for (a day, back to all stops) glide rather than jump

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
  if (hotel && hotel.location && hotel.location.latitude && hotel.location.longitude) {
    bounds.extend([hotel.location.longitude, hotel.location.latitude]);
    any = true;
  }
  return any ? bounds : null;
}

export default function TripMap({
  locations,
  selectedLocation,
  onSelectLocation,
  selectedDay,
  tripId = "default-trip",
  className = "w-full h-full",
  routePoints,
  routeDistance,
  routeDuration,
  tripType = "road_trip",
  startCityName,
  destinationCityName,
  preferredAirline,
  startCoords,
  destinationCoords,
  previewLocation,
  onDismissPreview,
  onSelectPreviewLocation,
  selfPosition,
  memberLocations,
  startDate,
  endDate,
  diffs,
  selectedFlight,
  hotel,
  onSelectHotel,
}: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markersRef = useRef<mapboxgl.Marker[]>([]);
  const previewMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const hotelMarkerRef = useRef<mapboxgl.Marker | null>(null);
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
  const flightEndpointsRef = useRef<{ start: LatLng; dest: LatLng } | null>(null);
  const [flightActive, setFlightActive] = useState<boolean>(false);
  const selfMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const memberPinsRef = useRef<Map<string, MemberPin>>(new Map());

  const overviewThreshold =
    tripType === "destination" ? DESTINATION_OVERVIEW_ZOOM_THRESHOLD : OVERVIEW_ZOOM_THRESHOLD;

  const [isOverview, setIsOverview] = useState<boolean>(() => {
    const saved = getMapViewport(tripId);
    return (saved?.zoom ?? 5) < overviewThreshold;
  });

  // Calculate connected-component pin clusters dynamically scaled by road trip span
  const {
    isRoadTrip,
    clusters,
    combiningRadiusMiles,
    combinedClustersCount,
  } = React.useMemo(() => {
    return getRoadTripClusters(locations, tripType, routeDistance);
  }, [locations, tripType, routeDistance]);

  const hasMapData =
    locations.length > 0 ||
    Boolean(startCityName || destinationCityName || startCoords || destinationCoords);

  // React state for the initialized map instance ensures effects run immediately once the style is loaded
  const [mapInstance, setMapInstance] = useState<mapboxgl.Map | null>(null);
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
  const markerMapRef = useRef<Map<string, { marker: mapboxgl.Marker; el: HTMLDivElement }>>(new Map());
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
      `${selectedDay ?? "all"}::${hotelKey}::` +
      locations
        .map((loc) => {
          const c = getNormalizedCoords(loc);
          return `${loc.id}@${c ? `${c.lat.toFixed(5)},${c.lng.toFixed(5)}` : "-"}`;
        })
        .join("|"),
    [locations, selectedDay, hotelKey]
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

        if (hotelRef.current?.location?.latitude && hotelRef.current?.location?.longitude) {
          extend({ lat: hotelRef.current.location.latitude, lng: hotelRef.current.location.longitude });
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
        currentMap.fitBounds(bounds, { padding: FIT_PADDING, maxZoom: 15, duration: currentOptions.animate ? GLIDE_MS : 0 });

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
    const savedViewport = getMapViewport(tripId);
    const restored = savedViewport && savedViewport.framing === framingKeyRef.current ? savedViewport : null;
    restoredViewRef.current = Boolean(restored);
    userMovedRef.current = Boolean(restored); // late arrivals (the route line) keep the restored view too
    const initialBounds = restored ? null : pinBounds(locationsRef.current, selectedDayRef.current, hotelRef.current);
    const center = restored?.center ?? DEFAULT_CENTER;
    const zoom = restored?.zoom ?? 5;

    if (!MAPBOX_TOKEN) {
      queueMicrotask(() => {
        setError("The map needs a Mapbox public token: set NEXT_PUBLIC_MAPBOX_TOKEN in the repo-root .env.");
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
      });
    } catch (err) {
      queueMicrotask(() => {
        setError(err instanceof Error ? err.message : "This browser can't display the map (WebGL unavailable).");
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
      setMapInstance(map);
      setLoading(false);
    });
    const updateOverviewState = () => {
      const thresh =
        tripType === "destination" ? DESTINATION_OVERVIEW_ZOOM_THRESHOLD : OVERVIEW_ZOOM_THRESHOLD;
      const nextOverview = map.getZoom() < thresh;
      setIsOverview((prev) => (prev === nextOverview ? prev : nextOverview));
    };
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
    let resizeFrame: number | null = null;
    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            if (resizeFrame != null) return;
            resizeFrame = window.requestAnimationFrame(() => {
              resizeFrame = null;
              if (isMounted && mapRef.current) {
                mapRef.current.resize();
              }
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
    if (!map) return;

    const isDestination = tripType === "destination";
    const isDayFiltered = selectedDay != null;
    const hasPreview = Boolean(previewLocation);
    const hasDiffs = Boolean(diffs && Object.keys(diffs).length > 0);
    const circleFeatures: Feature<Polygon>[] = [];
    const activeMarkerKeys = new Set<string>();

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

        const existing = markerMapRef.current.get(stopKey);
        if (existing) {
          updatePinElement(existing.el, pinStyle);
          existing.marker.setLngLat([pos.lng, pos.lat]);
        } else {
          const el = createPinElement(pinStyle);
          el.addEventListener("click", (event) => {
            event.stopPropagation();
            onSelectLocation?.(loc);
          });
          const marker = new mapboxgl.Marker({ element: el, anchor: "bottom" })
            .setLngLat([pos.lng, pos.lat])
            .addTo(map);
          markerMapRef.current.set(stopKey, { marker, el });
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
          circleFeatures.push(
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
          if (!markerMapRef.current.has(clusterKey)) {
            const el = createCircleBadgeElement({
              countText: String(cluster.stops.length),
              isSelected: false,
              title: `${cluster.stops.length} locations in this area: ${cluster.stops
                .map((s) => s.loc.name)
                .join(" · ")} (Click or zoom in to view individual stops)`,
            });
            el.addEventListener("click", (event) => {
              event.stopPropagation();
              const clusterBounds = new mapboxgl.LngLatBounds();
              cluster.stops.forEach((s) => clusterBounds.extend([s.coords.lng, s.coords.lat]));
              map.fitBounds(clusterBounds, { padding: 60, maxZoom: 15 });
              onSelectLocation?.(cluster.stops[0].loc);
            });

            const marker = new mapboxgl.Marker({ element: el, anchor: "center" })
              .setLngLat([cluster.centroid.lng, cluster.centroid.lat])
              .addTo(map);
            markerMapRef.current.set(clusterKey, { marker, el });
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
        if (!markerMapRef.current.has(clusterKey)) {
          const el = createCircleBadgeElement({
            countText: String(cluster.stops.length),
            isSelected: isAnyInClusterSelected,
            title: `${cluster.stops.length} locations in this area: ${cluster.stops
              .map((s) => s.loc.name)
              .join(" · ")} (Click or zoom in to view individual stops)`,
          });
          el.addEventListener("click", (event) => {
            event.stopPropagation();
            const clusterBounds = new mapboxgl.LngLatBounds();
            cluster.stops.forEach((s) => clusterBounds.extend([s.coords.lng, s.coords.lat]));
            map.fitBounds(clusterBounds, { padding: 60, maxZoom: 15 });
            onSelectLocation?.(cluster.stops[0].loc);
          });

          const marker = new mapboxgl.Marker({ element: el, anchor: "center" })
            .setLngLat([cluster.centroid.lng, cluster.centroid.lat])
            .addTo(map);
          markerMapRef.current.set(clusterKey, { marker, el });
        }
      } else {
        // 3. Individual pins (single stop or unclustered when zoomed in)
        renderIndividualStops(cluster.stops);
      }
    });

    // Remove markers that are no longer active
    markerMapRef.current.forEach((val, key) => {
      if (!activeMarkerKeys.has(key)) {
        try {
          val.marker.remove();
        } catch {
          // ignore
        }
        markerMapRef.current.delete(key);
      }
    });
    markersRef.current = Array.from(markerMapRef.current.values()).map((v) => v.marker);

    setDensityCircles(map, hasPreview ? [] : circleFeatures);
  }, [mapInstance, clusters, isRoadTrip, isOverview, selectedLocation, previewLocation, onSelectLocation, tripType, selectedDay, diffs]);

  // 2b. Frame the trip when the map is ready and whenever the stops or selected day change.
  // Deliberately not on zoom or selection changes: re-framing then is what undid the traveler's zooming.
  // The first time, the map already opened framed (or where the traveler left it); later changes glide.
  const framedOnceRef = useRef(false);
  useEffect(() => {
    if (!mapInstance) return;
    const first = !framedOnceRef.current;
    framedOnceRef.current = true;
    if (first && restoredViewRef.current) return;
    userMovedRef.current = false;
    fitMapToRouteAndPins({ animate: !first });
  }, [mapInstance, framingKey, fitMapToRouteAndPins]);

  // 3. Pan and zoom in to selected location when clicked, or re-frame the trip when going back to all stops
  const prevSelectedIdRef = useRef<string | null>(selectedLocation?.id ?? null);
  useEffect(() => {
    const map = mapInstance;
    if (!map) return;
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

  // 3b. Preview Pin for Additional Activities: draws a standout pin and glides camera to it
  useEffect(() => {
    const map = mapInstance;
    if (!map) return;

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

  // 3b-2. Hotel Marker Pin: displays the selected accommodation on the map
  useEffect(() => {
    const map = mapInstance;
    if (!map) return;

    if (hotelMarkerRef.current) {
      hotelMarkerRef.current.remove();
      hotelMarkerRef.current = null;
    }

    if (hotel && hotel.location?.latitude && hotel.location?.longitude) {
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
  }, [mapInstance, hotel, onSelectHotel]);

  // 3c. Dynamically gray out routes and flight paths when an additional activity is previewed
  useEffect(() => {
    const map = mapInstance;
    if (!map) return;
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
    if (!map) return;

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
        fitMapToRouteAndPins({ extraRoutePoints: points, onlyIfUntouched: true, animate: true });
      }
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

      // Filter activities/stops belonging to the selected day
      const dayRouteStops = validStops.filter((s) => (s.loc.dayNumber ?? 1) === selectedDay);

      const hotelCoords = (hotel && hotel.location?.latitude && hotel.location?.longitude)
        ? { latitude: hotel.location.latitude, longitude: hotel.location.longitude }
        : null;

      const rawActivityCoords = dayRouteStops.map((s) => ({ latitude: s.coords.lat, longitude: s.coords.lng }));

      // If hotel is enabled, day route starts from hotel, visits activities, and returns to hotel
      const rawCoords = hotelCoords && rawActivityCoords.length > 0
        ? [hotelCoords, ...rawActivityCoords, hotelCoords]
        : rawActivityCoords;

      if (rawActivityCoords.length === 0 || rawCoords.length < 2) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        queueMicrotask(() => {
          setIsFromCache(false);
          setRouteInfo(null);
        });
        return;
      }

      // Check cache for this day's activity route
      const dayCacheKey = `destination-day-${selectedDay}::${hotel ? `hotel-${hotel.id || hotel.name}::` : ""}${generateRouteCacheKey(dayRouteStops.map((s) => s.loc))}`;
      const cachedDayRoute = getCachedRoute(dayCacheKey);
      if (cachedDayRoute && cachedDayRoute.points.length > 0) {
        renderDayPolyline(cachedDayRoute.points, false);
        queueMicrotask(() => {
          setIsFromCache(true);
          setRouteInfo({
            distance: cachedDayRoute.totalDistance,
            duration: cachedDayRoute.totalDuration,
          });
        });
        return () => {
          isCancelled = true;
        };
      }

      // Deduplicate consecutive identical coordinates to keep routing requests clean
      const distinctCoords = rawCoords.filter((c, idx, arr) => {
        if (idx === 0) return true;
        const prev = arr[idx - 1];
        return Math.abs(c.latitude - prev.latitude) > 0.00001 || Math.abs(c.longitude - prev.longitude) > 0.00001;
      });

      const fallbackPoints = distinctCoords.map((c) => ({ lat: c.latitude, lng: c.longitude }));

      if (distinctCoords.length < 2) {
        renderDayPolyline(fallbackPoints, true);
        queueMicrotask(() => {
          setIsFromCache(false);
          setRouteInfo(null);
        });
        return;
      }

      queueMicrotask(() => setIsFromCache(false));
      computeDrivingRoute(distinctCoords)
        .then((dayData) => {
          if (isCancelled) return;
          if (dayData && dayData.points && dayData.points.length > 0) {
            setCachedRouteData(dayCacheKey, {
              points: dayData.points,
              overviewPolyline: dayData.overviewPolyline,
              totalDistance: dayData.distanceText,
              totalDuration: dayData.durationText,
            });
            renderDayPolyline(dayData.points, false);
            setRouteInfo({
              distance: dayData.distanceText,
              duration: dayData.durationText,
            });
          } else {
            // Direct straight fallback connecting stops if backend returned no points (dotted line)
            renderDayPolyline(fallbackPoints, true);
          }
        })
        .catch(() => {
          if (isCancelled) return;
          renderDayPolyline(fallbackPoints, true);
        });

      return () => {
        isCancelled = true;
      };
    }

    // Case 2: Road Trips (requires at least 2 stops for the corridor route)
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

    const hotelCoords = (hotel && hotel.location?.latitude && hotel.location?.longitude)
      ? { latitude: hotel.location.latitude, longitude: hotel.location.longitude }
      : null;

    // Determine stops belonging to the selected day
    const rawDayStops = isDayFiltered
      ? validStops.filter((s) => (s.loc.dayNumber ?? 1) === selectedDay)
      : [];
    let dayRouteStops = rawDayStops;
    if (isDayFiltered && !hotelCoords && rawDayStops.length === 1 && validStops.length >= 2) {
      const idx = validStops.findIndex((s) => s.loc.id === rawDayStops[0].loc.id);
      if (idx > 0) {
        dayRouteStops = [validStops[idx - 1], rawDayStops[0]];
      } else if (idx === 0 && validStops.length > 1) {
        dayRouteStops = [rawDayStops[0], validStops[1]];
      }
    }

    // 1. Resolve & draw the full trip route first (so other days are always visible in gray when a day is selected)
    const applyDayHighlight = (fullPoints: LatLng[]) => {
      if (!isDayFiltered) return;
      if (rawDayStops.length === 0 && !hotelCoords) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        return;
      }

      // If hotel is enabled, day route loop starts from hotel, visits day stops, and ends at hotel
      const dayWaypoints = hotelCoords && rawDayStops.length > 0
        ? [hotelCoords, ...rawDayStops.map((s) => ({ latitude: s.coords.lat, longitude: s.coords.lng })), hotelCoords]
        : dayRouteStops.map((s) => ({ latitude: s.coords.lat, longitude: s.coords.lng }));

      if (dayWaypoints.length < 2) {
        if (map.getSource("route-day")) setLine(map, "route-day", null, ROUTE_PAINT_DAY_HIGHLIGHT);
        currentDayRoutePointsRef.current = null;
        return;
      }

      // Immediately draw the sliced segment from the full polyline when not using hotel loop
      const initialDaySlice = (!hotelCoords && dayRouteStops.length >= 2)
        ? sliceRoutePolylineForStops(fullPoints, dayRouteStops)
        : [];
      if (initialDaySlice.length >= 2) {
        renderDayPolyline(initialDaySlice, false);
      }

      const dayCacheKey = `day-${selectedDay}::${hotel ? `hotel-${hotel.id || hotel.name}::` : ""}${generateRouteCacheKey(rawDayStops.map((s) => s.loc))}`;
      const cachedDayRoute = getCachedRoute(dayCacheKey);
      if (cachedDayRoute && cachedDayRoute.points.length > 0) {
        renderDayPolyline(cachedDayRoute.points, false);
        queueMicrotask(() => {
          setIsFromCache(true);
          setRouteInfo({
            distance: cachedDayRoute.totalDistance,
            duration: cachedDayRoute.totalDuration,
          });
        });
        return;
      }

      // Deduplicate consecutive identical coordinates
      const distinctDayWaypoints = dayWaypoints.filter((c, idx, arr) => {
        if (idx === 0) return true;
        const prev = arr[idx - 1];
        return Math.abs(c.latitude - prev.latitude) > 0.00001 || Math.abs(c.longitude - prev.longitude) > 0.00001;
      });

      if (distinctDayWaypoints.length < 2) {
        return;
      }

      computeDrivingRoute(distinctDayWaypoints)
        .then((dayData) => {
          if (isCancelled) return;
          if (dayData && dayData.points && dayData.points.length > 0) {
            setCachedRouteData(dayCacheKey, {
              points: dayData.points,
              overviewPolyline: dayData.overviewPolyline,
              totalDistance: dayData.distanceText,
              totalDuration: dayData.durationText,
            });
            renderDayPolyline(dayData.points, false);
            setRouteInfo({
              distance: dayData.distanceText,
              duration: dayData.durationText,
            });
          } else if (initialDaySlice.length < 2) {
            renderDayPolyline(distinctDayWaypoints.map((c) => ({ lat: c.latitude, lng: c.longitude })), true);
          }
        })
        .catch(() => {
          if (isCancelled) return;
          if (initialDaySlice.length < 2) {
            renderDayPolyline(distinctDayWaypoints.map((c) => ({ lat: c.latitude, lng: c.longitude })), true);
          }
        });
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
  }, [mapInstance, locations, fitMapToRouteAndPins, routePoints, routeDistance, routeDuration, tripType, selectedDay, hotel]);

    // 5. Draw Flight Path for Destination Trips (Duffel live flight route, with great-circle as fallback)
    useEffect(() => {
      const map = mapInstance;
      if (!map) return;

      // Clean up previous flight line & markers
      if (map.getSource("flight")) setLine(map, "flight", null, FLIGHT_PAINT);
      if (map.getSource("flight-ground-origin")) setLine(map, "flight-ground-origin", null, GROUND_TRANSIT_PAINT);
      if (map.getSource("flight-ground-dest")) setLine(map, "flight-ground-dest", null, GROUND_TRANSIT_PAINT);
      flightMarkersRef.current.forEach((m) => m.remove());
      flightMarkersRef.current = [];
      flightEndpointsRef.current = null;

      if (tripType !== "destination" || selectedDay != null || (!startCityName && !startCoords)) {
        queueMicrotask(() => setFlightActive(false));
        return;
      }

      let isCancelled = false;

      async function setupFlightPath(map: mapboxgl.Map) {
        const depCity = startCityName || "";
        const destCity = destinationCityName || (locations.length > 0 ? locations[0].name : "");

        // 1. Try to fetch live flight route from backend, or use selectedFlight prop if provided
        let liveFlight: FlightRouteResult | null = selectedFlight ?? null;
        if (!liveFlight && tripId && tripId !== "default-trip") {
          try {
            const res = await getTripFlightRoute(tripId);
            if (res.hasFlight && res.flight) {
              liveFlight = res.flight;
            }
          } catch {
            // Fall through to preview or mock fallback
          }
        }

        if (!liveFlight && depCity && destCity) {
          try {
            const today = new Date();
            const defaultDepDate = new Date(today.getTime() + 30 * 86400000).toISOString().split("T")[0];
            const depDate = startDate || defaultDepDate;
            const retDate = endDate || undefined;
            const res = await getFlightRoutePreview(
              depCity,
              destCity,
              depDate,
              retDate,
              preferredAirline || undefined
            );
            if (res.hasFlight && res.flight) {
              liveFlight = res.flight;
            }
          } catch {
            // Fall through to mock fallback
          }
        }

        if (isCancelled) return;

        const isPreview = Boolean(previewLocationRef.current);

        // === REAL FLIGHT PATH ===
        if (liveFlight && liveFlight.waypoints && liveFlight.waypoints.length >= 2) {
          const originAirport = liveFlight.originAirport;
          const destAirport = liveFlight.destinationAirport;

          // Ensure coordinates come from the airport location
          const airportStart =
            (originAirport.latitude !== 0 || originAirport.longitude !== 0)
              ? { lat: originAirport.latitude, lng: originAirport.longitude }
              : lookupAirportCoords(originAirport.iata) ?? lookupAirportCoords(depCity);
          const airportEnd =
            (destAirport.latitude !== 0 || destAirport.longitude !== 0)
              ? { lat: destAirport.latitude, lng: destAirport.longitude }
              : lookupAirportCoords(destAirport.iata) ?? lookupAirportCoords(destCity);

          const startPoint: LatLng = airportStart ?? { lat: originAirport.latitude, lng: originAirport.longitude };
          const endPoint: LatLng = airportEnd ?? { lat: destAirport.latitude, lng: destAirport.longitude };

          flightEndpointsRef.current = {
            start: startPoint,
            dest: endPoint,
          };

          // Continuous curved great-circle segments connecting all airport waypoints
          const linePoints: LatLng[] = [];
          for (let i = 0; i < liveFlight.waypoints.length - 1; i++) {
            const w1 = liveFlight.waypoints[i];
            const w2 = liveFlight.waypoints[i + 1];
            const pts = greatCirclePoints(w1, w2, 48);
            if (i === 0) {
              linePoints.push(...pts);
            } else {
              linePoints.push(...pts.slice(1));
            }
          }

          setLine(
            map,
            "flight",
            linePoints,
            isPreview
              ? {
                  "line-color": "#94a3b8",
                  "line-opacity": 0.35,
                  "line-width": 4,
                  "line-dasharray": [0.1, 2.5],
                }
              : FLIGHT_PAINT
          );

          // Departure Airport Marker
          const departureFill = isPreview ? "#94a3b8" : "#0284c7";
          const departureOpacity = isPreview ? 0.65 : 1;
          const el = createPinElement({
            fill: departureFill,
            fillOpacity: departureOpacity,
            stroke: isPreview ? "#cbd5e1" : "#ffffff",
            strokeWidth: 2,
            scale: 1.4,
            zIndex: 120,
            label: "🛫",
            labelColor: "#ffffff",
            fontSize: "14px",
            title: `🛫 ${originAirport.iata} · ${originAirport.name}`,
          });

          const popupContent = document.createElement("div");
          popupContent.style.cssText =
            "font-family: inherit; padding: 6px; font-size: 12px; line-height: 1.4; min-width: 200px;";
          const rows: [string, string][] = [
            ["font-weight: 700; color: #0284c7; font-size: 13px;", `🛫 ${originAirport.iata} (${originAirport.name})`],
            ["font-size: 11px; color: #64748b; margin-top: 2px;", `To: ${destAirport.iata} (${destAirport.name})`],
            [
              "font-size: 12px; font-weight: 600; color: #0f172a; margin-top: 5px;",
              `✈️ ${liveFlight.airline} ${liveFlight.flightNumber}`.trim(),
            ],
            [
              "font-size: 11px; color: #475569; margin-top: 2px;",
              `${liveFlight.durationText}${liveFlight.priceFormatted ? ` · ${liveFlight.priceFormatted}` : ""}`,
            ],
            [
              "font-size: 10px; color: #0284c7; margin-top: 6px; font-weight: 600; background: #e0f2fe; padding: 2px 6px; border-radius: 4px; display: inline-block;",
              liveFlight.provider === "ignav" ? "✨ Live Ignav Flight Path" : "✨ Live Flight Path",
            ],
          ];
          for (const [css, text] of rows) {
            const row = document.createElement("div");
            row.style.cssText = css;
            row.textContent = text;
            popupContent.appendChild(row);
          }

          const departureMarker = new mapboxgl.Marker({ element: el, anchor: "bottom" })
            .setLngLat([startPoint.lng, startPoint.lat])
            .setPopup(new mapboxgl.Popup({ offset: 30 }).setDOMContent(popupContent))
            .addTo(map);

          flightMarkersRef.current.push(departureMarker);

          // Arrival Airport Marker
          const arrivalEl = createPinElement({
            fill: isPreview ? "#94a3b8" : "#0d9488",
            fillOpacity: departureOpacity,
            stroke: isPreview ? "#cbd5e1" : "#ffffff",
            strokeWidth: 2,
            scale: 1.3,
            zIndex: 119,
            label: "🛬",
            labelColor: "#ffffff",
            fontSize: "13px",
            title: `🛬 ${destAirport.iata} · ${destAirport.name}`,
          });
          const arrivalPopup = document.createElement("div");
          arrivalPopup.style.cssText =
            "font-family: inherit; padding: 6px; font-size: 12px; line-height: 1.4; min-width: 180px;";
          const arrivalRows: [string, string][] = [
            ["font-weight: 700; color: #0d9488; font-size: 13px;", `🛬 ${destAirport.iata} (${destAirport.name})`],
            ["font-size: 11px; color: #64748b; margin-top: 2px;", `Flight from: ${originAirport.iata}`],
            [
              "font-size: 12px; font-weight: 600; color: #0f172a; margin-top: 4px;",
              `✈️ ${liveFlight.airline} ${liveFlight.flightNumber}`.trim(),
            ],
          ];
          for (const [css, text] of arrivalRows) {
            const row = document.createElement("div");
            row.style.cssText = css;
            row.textContent = text;
            arrivalPopup.appendChild(row);
          }
          const arrivalMarker = new mapboxgl.Marker({ element: arrivalEl, anchor: "bottom" })
            .setLngLat([endPoint.lng, endPoint.lat])
            .setPopup(new mapboxgl.Popup({ offset: 30 }).setDOMContent(arrivalPopup))
            .addTo(map);

          flightMarkersRef.current.push(arrivalMarker);

          // Layover Markers (if any intermediate airports exist)
          for (let i = 1; i < liveFlight.waypoints.length - 1; i++) {
            const wp = liveFlight.waypoints[i];
            const layoverSeg = liveFlight.segments[i];
            const layoverAirport = layoverSeg?.origin;
            const layoverEl = createPinElement({
              fill: "#64748b",
              fillOpacity: 1.0,
              stroke: "#ffffff",
              strokeWidth: 1.5,
              scale: 1.0,
              zIndex: 118,
              label: "•",
              labelColor: "#ffffff",
              fontSize: "12px",
              title: `Layover: ${layoverAirport?.name || "Layover"}`,
            });
            const layoverMarker = new mapboxgl.Marker({ element: layoverEl, anchor: "bottom" })
              .setLngLat([wp.lng, wp.lat])
              .addTo(map);
            flightMarkersRef.current.push(layoverMarker);
          }

          // === Ground Pathing to Departure Airport from Original Start Location ===
          let originCityCoords: LatLng | null =
            startCoords ?? (depCity ? (lookupKnownAirportOrCityCoords(depCity) ?? (await geocodeViaBackend(depCity))) : null);

          const distToAirportKm = originCityCoords ? haversineDistanceKm(originCityCoords, startPoint) : 0;
          const isNearbyOrigin =
            originCityCoords != null &&
            (distToAirportKm >= 15 || Boolean(liveFlight.nearbyOriginUsed));

          if (isNearbyOrigin && originCityCoords) {
            // Draw ground transit route connecting the starting city to the departure airport
            setLine(
              map,
              "flight-ground-origin",
              [originCityCoords, startPoint],
              isPreview
                ? { ...GROUND_TRANSIT_PAINT, "line-opacity": 0.35 }
                : GROUND_TRANSIT_PAINT
            );

            // Place starting city pin
            const originCityEl = createPinElement({
              fill: isPreview ? "#94a3b8" : "#f59e0b",
              fillOpacity: departureOpacity,
              stroke: isPreview ? "#cbd5e1" : "#ffffff",
              strokeWidth: 2,
              scale: 1.3,
              zIndex: 125,
              label: "🚗",
              labelColor: "#ffffff",
              fontSize: "13px",
              title: `🚗 Trip Origin: ${depCity} · Ground transit to ${originAirport.iata}`,
            });

            const originPopup = document.createElement("div");
            originPopup.style.cssText =
              "font-family: inherit; padding: 6px; font-size: 12px; line-height: 1.4; min-width: 190px;";
            const originRows: [string, string][] = [
              ["font-weight: 700; color: #d97706; font-size: 13px;", `🚗 Starting City: ${depCity}`],
              [
                "font-size: 11px; color: #475569; margin-top: 3px;",
                `Ground transit to ${originAirport.iata} (${originAirport.name})`,
              ],
              [
                "font-size: 10px; color: #64748b; margin-top: 2px;",
                `~${Math.round(distToAirportKm)} km to departure airport`,
              ],
            ];
            for (const [css, text] of originRows) {
              const row = document.createElement("div");
              row.style.cssText = css;
              row.textContent = text;
              originPopup.appendChild(row);
            }

            const originMarker = new mapboxgl.Marker({ element: originCityEl, anchor: "bottom" })
              .setLngLat([originCityCoords.lng, originCityCoords.lat])
              .setPopup(new mapboxgl.Popup({ offset: 30 }).setDOMContent(originPopup))
              .addTo(map);

            flightMarkersRef.current.push(originMarker);
          } else {
            if (map.getSource("flight-ground-origin")) setLine(map, "flight-ground-origin", null, GROUND_TRANSIT_PAINT);
          }

          // === Ground Pathing from Arrival Airport to Final Destination City (if nearby airport used) ===
          let destCityCoords: LatLng | null =
            destinationCoords ?? (destCity ? (lookupKnownAirportOrCityCoords(destCity) ?? (await geocodeViaBackend(destCity))) : null);

          const distFromDestAirportKm = destCityCoords ? haversineDistanceKm(endPoint, destCityCoords) : 0;
          const isNearbyDest =
            destCityCoords != null &&
            (distFromDestAirportKm >= 15 || Boolean(liveFlight.nearbyDestinationUsed));

          if (isNearbyDest && destCityCoords) {
            setLine(
              map,
              "flight-ground-dest",
              [endPoint, destCityCoords],
              isPreview
                ? { ...GROUND_TRANSIT_PAINT, "line-opacity": 0.35 }
                : GROUND_TRANSIT_PAINT
            );

            const destCityEl = createPinElement({
              fill: isPreview ? "#94a3b8" : "#f59e0b",
              fillOpacity: departureOpacity,
              stroke: isPreview ? "#cbd5e1" : "#ffffff",
              strokeWidth: 2,
              scale: 1.3,
              zIndex: 124,
              label: "📍",
              labelColor: "#ffffff",
              fontSize: "13px",
              title: `📍 Trip Destination: ${destCity} · From ${destAirport.iata}`,
            });

            const destPopup = document.createElement("div");
            destPopup.style.cssText =
              "font-family: inherit; padding: 6px; font-size: 12px; line-height: 1.4; min-width: 190px;";
            const destRows: [string, string][] = [
              ["font-weight: 700; color: #d97706; font-size: 13px;", `📍 Destination: ${destCity}`],
              [
                "font-size: 11px; color: #475569; margin-top: 3px;",
                `Arriving via ${destAirport.iata} (${destAirport.name})`,
              ],
              [
                "font-size: 10px; color: #64748b; margin-top: 2px;",
                `~${Math.round(distFromDestAirportKm)} km from arrival airport`,
              ],
            ];
            for (const [css, text] of destRows) {
              const row = document.createElement("div");
              row.style.cssText = css;
              row.textContent = text;
              destPopup.appendChild(row);
            }

            const destMarker = new mapboxgl.Marker({ element: destCityEl, anchor: "bottom" })
              .setLngLat([destCityCoords.lng, destCityCoords.lat])
              .setPopup(new mapboxgl.Popup({ offset: 30 }).setDOMContent(destPopup))
              .addTo(map);

            flightMarkersRef.current.push(destMarker);
          } else {
            if (map.getSource("flight-ground-dest")) setLine(map, "flight-ground-dest", null, GROUND_TRANSIT_PAINT);
          }

          flightEndpointsRef.current = {
            start: originCityCoords ?? startPoint,
            dest: destCityCoords ?? endPoint,
          };

          queueMicrotask(() => setFlightActive(true));
          return;
        }

        // === FALLBACK: Great-Circle Airport Path ===
        // 1. Resolve destination airport coords (from airport dictionary, known cities, or geocoder)
        let resolvedDestCoords: LatLng | null =
          (destinationCityName ? lookupAirportCoords(destinationCityName) : null) ?? destinationCoords ?? null;
        if (!resolvedDestCoords && destinationCityName) {
          resolvedDestCoords =
            lookupKnownAirportOrCityCoords(destinationCityName) ?? (await geocodeViaBackend(destinationCityName));
        }
        if (!resolvedDestCoords && locations.length > 0) {
          resolvedDestCoords = getNormalizedCoords(locations[0]);
        }

        // 2. Resolve departure airport coords (from airport dictionary, known cities, or geocoder)
        let resolvedStartCoords: LatLng | null =
          (startCityName ? lookupAirportCoords(startCityName) : null) ?? startCoords ?? null;
        if (!resolvedStartCoords && startCityName) {
          resolvedStartCoords =
            lookupKnownAirportOrCityCoords(startCityName) ?? (await geocodeViaBackend(startCityName));
        }

        if (isCancelled || !resolvedStartCoords || !resolvedDestCoords) return;

        flightEndpointsRef.current = {
          start: resolvedStartCoords,
          dest: resolvedDestCoords,
        };

        // Dotted great-circle flight line (curved arc over Earth)
        setLine(
          map,
          "flight",
          greatCirclePoints(resolvedStartCoords, resolvedDestCoords),
          isPreview
            ? {
                "line-color": "#94a3b8",
                "line-opacity": 0.35,
                "line-width": 4,
                "line-dasharray": [0.1, 2.5],
              }
            : FLIGHT_PAINT
        );

        // Departure marker at starting location
        const departureFill = isPreview ? "#94a3b8" : "#0284c7";
        const departureOpacity = isPreview ? 0.65 : 1;
        const el = createPinElement({
          fill: departureFill,
          fillOpacity: departureOpacity,
          stroke: isPreview ? "#cbd5e1" : "#ffffff",
          strokeWidth: 2,
          scale: 1.4,
          zIndex: 120,
          label: "🛫",
          labelColor: "#ffffff",
          fontSize: "14px",
          title: `🛫 Departure: ${startCityName || "Start Location"}${preferredAirline ? ` · ${preferredAirline}` : ""}`,
        });

        const popupContent = document.createElement("div");
        popupContent.style.cssText = "font-family: inherit; padding: 4px; font-size: 12px; line-height: 1.4;";
        const rows: [string, string][] = [
          ["font-weight: 700; color: #0284c7;", "🛫 Departure Point"],
          ["font-size: 13px; font-weight: 600; margin-top: 2px; color: #0f172a;", startCityName || "Start Location"],
          [
            "font-size: 11px; color: #64748b; margin-top: 3px;",
            `Flight to: ${destinationCityName || locations[0]?.name || "Destination"}`,
          ],
        ];
        if (preferredAirline) {
          rows.push([
            "font-size: 11px; color: #0284c7; margin-top: 2px; font-weight: 500;",
            `Airline: ${preferredAirline}`,
          ]);
        }
        rows.push([
          "font-size: 10px; color: #94a3b8; margin-top: 4px; font-style: italic;",
          "Estimated Flight Path (Great-Circle Route)",
        ]);
        for (const [css, text] of rows) {
          const row = document.createElement("div");
          row.style.cssText = css;
          row.textContent = text;
          popupContent.appendChild(row);
        }

        const departureMarker = new mapboxgl.Marker({ element: el, anchor: "bottom" })
          .setLngLat([resolvedStartCoords.lng, resolvedStartCoords.lat])
          .setPopup(new mapboxgl.Popup({ offset: 30 }).setDOMContent(popupContent))
          .addTo(map);

        flightMarkersRef.current.push(departureMarker);
        queueMicrotask(() => setFlightActive(true));
      }

      setupFlightPath(map);

      return () => {
        isCancelled = true;
        try {
          flightMarkersRef.current.forEach((m) => {
            try { m.remove(); } catch {}
          });
          flightMarkersRef.current = [];
          if (map && !map._removed && map.getStyle()) {
            if (map.getSource("flight-ground-origin")) setLine(map, "flight-ground-origin", null, GROUND_TRANSIT_PAINT);
            if (map.getSource("flight-ground-dest")) setLine(map, "flight-ground-dest", null, GROUND_TRANSIT_PAINT);
          }
        } catch {
          // Map is tearing down
        }
        queueMicrotask(() => {
          if (mapRef.current) setFlightActive(false);
        });
      };
    }, [
      mapInstance,
      tripType,
      tripId,
      startCityName,
      destinationCityName,
      preferredAirline,
      startCoords,
      destinationCoords,
      locations,
      fitMapToRouteAndPins,
      selectedDay,
      previewLocation,
      startDate,
      endDate,
      selectedFlight,
    ]);

  // 6. The viewer's own position while sharing: one marker, created when a fix first arrives and moved on
  // later ones. The map doesn't pan to it, since the traveler may be far from the trip while planning.
  useEffect(() => {
    const map = mapInstance;
    if (!map) return;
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
    if (!map) return;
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
      if (!map) return;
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
    <div className={`relative isolate w-full h-full ${className}`}>
      {/* Map Canvas */}
      <div ref={containerRef} className="w-full h-full" />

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
        <div className={`absolute top-3 ${selectedFlight || tripType === "destination" ? "left-36 sm:left-44" : "left-3"} z-10 flex flex-col items-start gap-2 pointer-events-none`}>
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
            {isRoadTrip && combinedClustersCount > 0 && isOverview && selectedDay == null && (
              <div className="bg-panel/90 backdrop-blur border border-border px-2.5 py-1 rounded-full shadow-sm text-[10px] font-medium text-muted flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber" />
                <span>
                  {combinedClustersCount} destination cluster{combinedClustersCount > 1 ? "s" : ""} combined ({combiningRadiusMiles.toFixed(0)}mi radius)
                </span>
              </div>
            )}
          </div>
          <div className="pointer-events-auto">
            <LocationsPanel self={selfPosition ?? null} members={memberLocations ?? []} onFocus={focusOnPerson} />
          </div>
        </div>
      )}
    </div>
  );
}
