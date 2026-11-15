// Geographic clustering and pin combining utilities for road trips on Waypoint maps

import type { TripLocation } from "@/app/trip-planning/page";
import { getNormalizedCoords } from "./mapCache";

export type ClusteredStop = {
  loc: TripLocation;
  coords: { lat: number; lng: number };
  originalIndex: number;
};

export type PinCluster = {
  id: string;
  isCluster: boolean;
  stops: ClusteredStop[];
  centroid: { lat: number; lng: number };
  radiusMiles: number;
  radiusMeters?: number;
};

/**
 * Calculate Great-Circle distance in miles between two latitude/longitude points.
 */
export function haversineMiles(
  c1: { lat: number; lng: number },
  c2: { lat: number; lng: number }
): number {
  const R = 3958.8; // Radius of Earth in miles
  const dLat = ((c2.lat - c1.lat) * Math.PI) / 180;
  const dLng = ((c2.lng - c1.lng) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos((c1.lat * Math.PI) / 180) *
      Math.cos((c2.lat * Math.PI) / 180) *
      Math.sin(dLng / 2) *
      Math.sin(dLng / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return R * c;
}

/**
 * Compute the geographic span (maximum pairwise distance in miles) of a trip.
 */
export function calculateTripSpanMiles(
  coords: { lat: number; lng: number }[]
): number {
  if (coords.length < 2) return 0;
  let maxSpan = 0;
  for (let i = 0; i < coords.length; i++) {
    for (let j = i + 1; j < coords.length; j++) {
      const d = haversineMiles(coords[i], coords[j]);
      if (d > maxSpan) maxSpan = d;
    }
  }
  return maxSpan;
}

/**
 * Determine the pin-combining radius in miles, dynamically scaled by trip size.
 *
 * For road trips:
 * - Smaller trips (<150 mi): combines within 4–8 miles.
 * - Typical large road trips (~250–350 mi): combines within ~10 miles (per user specification).
 * - Very large road trips (500–1000+ mi): scales smoothly up to 25 miles.
 */
export function getCombiningRadiusMiles(spanMiles: number): number {
  if (spanMiles <= 0) return 5;
  if (spanMiles < 150) {
    return Math.max(2, Math.min(5, spanMiles * 0.025));
  }
  // For large road trips: ~6 mi at ~300 mi span, up to 14 mi for cross-country trips
  return Math.max(5, Math.min(14, spanMiles * 0.02));
}

/** A cluster's density circle: its farthest stop from the centroid, with some room, between 450 m and 3.5 km. */
function clusterRadiusMeters(centroid: { lat: number; lng: number }, stops: ClusteredStop[]): number {
  const maxDistMiles = Math.max(...stops.map((s) => haversineMiles(centroid, s.coords)));
  return Math.max(450, Math.min(3500, Math.round(maxDistMiles * 1609.34 * 1.3)));
}

/**
 * Group road trip stops into connected components based on the scaled radius.
 *
 * Pins that can connect to another pin directly or transitively within `radiusMiles`
 * combine into a single cluster. This prevents road trip overviews from showing
 * many overlapping pins at destination hubs or intermediate cities.
 */
export function clusterRoadTripPins(
  stops: ClusteredStop[],
  radiusMiles: number
): PinCluster[] {
  if (stops.length === 0) return [];

  const visited = new Set<number>();
  const clusters: PinCluster[] = [];

  for (let i = 0; i < stops.length; i++) {
    if (visited.has(i)) continue;

    // Transitive Breadth-First Search (BFS) to gather all reachable stops
    const queue = [i];
    visited.add(i);
    const component: ClusteredStop[] = [];

    while (queue.length > 0) {
      const curr = queue.shift()!;
      component.push(stops[curr]);

      for (let j = 0; j < stops.length; j++) {
        if (!visited.has(j)) {
          const dist = haversineMiles(stops[curr].coords, stops[j].coords);
          if (dist <= radiusMiles) {
            visited.add(j);
            queue.push(j);
          }
        }
      }
    }

    // Preserve the original chronological order of stops in the cluster
    component.sort((a, b) => a.originalIndex - b.originalIndex);

    // Compute geographic centroid for the combined marker position
    const sumLat = component.reduce((acc, s) => acc + s.coords.lat, 0);
    const sumLng = component.reduce((acc, s) => acc + s.coords.lng, 0);
    const centroid = {
      lat: sumLat / component.length,
      lng: sumLng / component.length,
    };

    const radiusMeters = clusterRadiusMeters(centroid, component);

    const firstIdx = component[0].originalIndex;
    const lastIdx = component[component.length - 1].originalIndex;
    const clusterId =
      component.length > 1
        ? `cluster-${firstIdx}-${lastIdx}`
        : `pin-${component[0].loc.id}`;

    clusters.push({
      id: clusterId,
      isCluster: component.length > 1,
      stops: component,
      centroid,
      radiusMiles,
      radiusMeters,
    });
  }

  return clusters;
}

/**
 * Determine the density clustering radius in miles for a destination trip inside a city.
 */
export function getDestinationDensityRadiusMiles(spanMiles: number): number {
  if (spanMiles <= 0) return 0.4;
  if (spanMiles < 3) return Math.max(0.2, spanMiles * 0.14);
  if (spanMiles < 12) return Math.max(0.35, Math.min(0.8, spanMiles * 0.08));
  return Math.max(0.6, Math.min(1.2, spanMiles * 0.05));
}

/**
 * Filter valid stops and compute clusters for both destination and road trips.
 */
export function getTripClusters(
  locations: TripLocation[],
  tripType: string | undefined | null,
  routeDistanceText?: string | null
): {
  isRoadTrip: boolean;
  isDestinationTrip: boolean;
  clusters: PinCluster[];
  combiningRadiusMiles: number;
  tripSpanMiles: number;
  combinedClustersCount: number;
} {
  const isDestinationTrip = tripType === "destination";
  const isRoadTrip = !isDestinationTrip && (tripType === "road_trip" || (!tripType && locations.length > 2));

  const validStops: ClusteredStop[] = [];
  locations.forEach((loc, idx) => {
    const coords = getNormalizedCoords(loc);
    if (coords) {
      validStops.push({ loc, coords, originalIndex: idx });
    }
  });

  if (validStops.length < 2) {
    return {
      isRoadTrip,
      isDestinationTrip,
      clusters: validStops.map((s) => ({
        id: `pin-${s.loc.id}`,
        isCluster: false,
        stops: [s],
        centroid: s.coords,
        radiusMiles: 0,
        radiusMeters: 0,
      })),
      combiningRadiusMiles: 0,
      tripSpanMiles: 0,
      combinedClustersCount: 0,
    };
  }

  // Calculate span from coordinates
  const spanMiles = calculateTripSpanMiles(validStops.map((s) => s.coords));

  // Destination trip within a city/metropolitan area
  if (isDestinationTrip) {
    const densityRadiusMiles = getDestinationDensityRadiusMiles(spanMiles);
    const clusters = clusterRoadTripPins(validStops, densityRadiusMiles);
    const combinedClustersCount = clusters.filter((c) => c.isCluster).length;

    return {
      isRoadTrip: false,
      isDestinationTrip: true,
      clusters,
      combiningRadiusMiles: densityRadiusMiles,
      tripSpanMiles: spanMiles,
      combinedClustersCount,
    };
  }

  // Road trip across regions/states
  let roadTripSpan = spanMiles;
  if (routeDistanceText) {
    const parsed = parseFloat(routeDistanceText.replace(/,/g, ""));
    if (!isNaN(parsed) && parsed > 0) {
      roadTripSpan = Math.max(roadTripSpan, parsed * 0.7);
    }
  }

  const combiningRadiusMiles = getCombiningRadiusMiles(roadTripSpan);
  const clusters = clusterRoadTripPins(validStops, combiningRadiusMiles);
  const combinedClustersCount = clusters.filter((c) => c.isCluster).length;

  return {
    isRoadTrip: true,
    isDestinationTrip: false,
    clusters,
    combiningRadiusMiles,
    tripSpanMiles: roadTripSpan,
    combinedClustersCount,
  };
}

export const getRoadTripClusters = getTripClusters;

/** Mapbox GL draws 512px tiles: at zoom z the world is 512·2^z pixels wide. */
const TILE_PX = 512;

/** Where a point lands on the (unwrapped) Web Mercator world at this zoom, in pixels. */
function toScreen(c: { lat: number; lng: number }, zoom: number): { x: number; y: number } {
  const scale = TILE_PX * 2 ** zoom;
  const lat = Math.max(-85.05, Math.min(85.05, c.lat));
  const sin = Math.sin((lat * Math.PI) / 180);
  return {
    x: ((c.lng + 180) / 360) * scale,
    y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * scale,
  };
}

/**
 * How close (in pixels) two groups' centers can be before they merge: about a count badge's width (38px) plus a gap
 * when zoomed in, and more the farther out the map is, so a world or continent view settles into a few bubbles instead
 * of a pile of them.
 */
export function screenMergeDistancePx(zoom: number): number {
  return zoom >= 8 ? 48 : 48 + (8 - zoom) * 8;
}

/**
 * Merge groups that would sit on top of each other on screen at this zoom. `getTripClusters` groups stops by a fixed
 * distance in miles, which is right up close but leaves overlapping bubbles (5, 13, 40...) once the map is zoomed out
 * far enough that their areas are only pixels apart. This merges the closest pair while they're nearer than
 * `screenMergeDistancePx(zoom)`, so the groups stay compact (a road trip's stops don't chain end to end into one), and
 * returns the same array when nothing merges.
 */
export function mergeClustersOnScreen(
  clusters: PinCluster[],
  zoom: number,
  minSeparationPx: number = screenMergeDistancePx(zoom)
): PinCluster[] {
  if (clusters.length < 2) return clusters;

  type Group = { members: PinCluster[]; x: number; y: number; weight: number };
  const groups: Group[] = clusters.map((cluster) => {
    const { x, y } = toScreen(cluster.centroid, zoom);
    return { members: [cluster], x, y, weight: cluster.stops.length };
  });

  const limit = minSeparationPx * minSeparationPx;
  let merged = false;
  for (;;) {
    let best = -1;
    let bestOther = -1;
    let bestDist = limit;
    for (let i = 0; i < groups.length; i++) {
      for (let j = i + 1; j < groups.length; j++) {
        const dx = groups[i].x - groups[j].x;
        const dy = groups[i].y - groups[j].y;
        const dist = dx * dx + dy * dy;
        if (dist < bestDist) {
          bestDist = dist;
          best = i;
          bestOther = j;
        }
      }
    }
    if (best < 0) break;
    const a = groups[best];
    const b = groups[bestOther];
    const weight = a.weight + b.weight;
    groups[best] = {
      members: [...a.members, ...b.members],
      x: (a.x * a.weight + b.x * b.weight) / weight,
      y: (a.y * a.weight + b.y * b.weight) / weight,
      weight,
    };
    groups.splice(bestOther, 1);
    merged = true;
  }
  if (!merged) return clusters;

  return groups.map((group) => {
    if (group.members.length === 1) return group.members[0];
    const stops = group.members.flatMap((m) => m.stops).sort((a, b) => a.originalIndex - b.originalIndex);
    const centroid = {
      lat: stops.reduce((acc, s) => acc + s.coords.lat, 0) / stops.length,
      lng: stops.reduce((acc, s) => acc + s.coords.lng, 0) / stops.length,
    };
    return {
      id: `merged-${stops[0].originalIndex}-${stops[stops.length - 1].originalIndex}-${stops.length}`,
      isCluster: true,
      stops,
      centroid,
      radiusMiles: Math.max(...group.members.map((m) => m.radiusMiles)),
      radiusMeters: clusterRadiusMeters(centroid, stops),
    };
  });
}
