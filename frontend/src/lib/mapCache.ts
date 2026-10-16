// Multi-tier caching for driving routes (computed by the backend) and the map viewport

export type LocationCoordinateInput = {
  id?: string;
  placeId?: string | null;
  place_id?: string | null;
  name?: string;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: {
    location?: {
      lat?: number | (() => number);
      lng?: number | (() => number);
    };
  } | null;
};

export type CachedRoute = {
  overviewPolyline: string;
  points: { lat: number; lng: number }[];
  totalDistance?: string;
  totalDuration?: string;
  summary?: string;
  bounds?: {
    north: number;
    south: number;
    east: number;
    west: number;
  };
  cachedAt: number;
};

const memoryRouteCache = new Map<string, CachedRoute>();

const STORAGE_PREFIX = "waypoint_route_v2_";
const VIEWPORT_PREFIX = "waypoint_map_viewport_";

/**
 * Extract normalized latitude and longitude numbers from either top-level fields
 * or a nested geometry.location (supports functions and literal numbers).
 */
export function getNormalizedCoords(
  loc: LocationCoordinateInput
): { lat: number; lng: number } | null {
  if (
    loc.latitude != null &&
    loc.longitude != null &&
    !isNaN(Number(loc.latitude)) &&
    !isNaN(Number(loc.longitude))
  ) {
    return { lat: Number(loc.latitude), lng: Number(loc.longitude) };
  }

  if (loc.geometry?.location) {
    const rawLat = loc.geometry.location.lat;
    const rawLng = loc.geometry.location.lng;
    const lat = typeof rawLat === "function" ? rawLat() : rawLat;
    const lng = typeof rawLng === "function" ? rawLng() : rawLng;
    if (
      lat != null &&
      lng != null &&
      !isNaN(Number(lat)) &&
      !isNaN(Number(lng))
    ) {
      return { lat: Number(lat), lng: Number(lng) };
    }
  }

  return null;
}

/**
 * Fast, self-contained Google encoded polyline decoder.
 * Converts an overview_polyline string into an array of { lat, lng } coordinates.
 */
export function decodePolyline(encoded: string): { lat: number; lng: number }[] {
  if (!encoded) return [];
  const points: { lat: number; lng: number }[] = [];
  let index = 0;
  const len = encoded.length;
  let lat = 0;
  let lng = 0;

  while (index < len) {
    let b: number;
    let shift = 0;
    let result = 0;
    do {
      b = encoded.charCodeAt(index++) - 63;
      result |= (b & 0x1f) << shift;
      shift += 5;
    } while (b >= 0x20);
    const dlat = (result & 1) !== 0 ? ~(result >> 1) : result >> 1;
    lat += dlat;

    shift = 0;
    result = 0;
    do {
      b = encoded.charCodeAt(index++) - 63;
      result |= (b & 0x1f) << shift;
      shift += 5;
    } while (b >= 0x20);
    const dlng = (result & 1) !== 0 ? ~(result >> 1) : result >> 1;
    lng += dlng;

    points.push({ lat: lat / 1e5, lng: lng / 1e5 });
  }

  return points;
}

/**
 * Generate a deterministic cache key from an ordered sequence of trip stops.
 * Works with both custom stop IDs and place ids.
 */
export function generateRouteCacheKey(locations: LocationCoordinateInput[]): string {
  const points = locations
    .map((loc) => {
      const coords = getNormalizedCoords(loc);
      if (!coords) return null;
      const id = loc.placeId || loc.place_id || loc.id || "stop";
      return `${id}:${coords.lat.toFixed(4)},${coords.lng.toFixed(4)}`;
    })
    .filter((entry): entry is string => entry !== null);

  if (points.length < 2) return "";
  return `route_v2_${points.join("->")}`;
}

/**
 * Retrieve a cached route calculation from memory or sessionStorage.
 * Prevents redundant billable API calls when users re-open or switch back to an itinerary.
 */
export function getCachedRoute(cacheKey: string): CachedRoute | null {
  if (!cacheKey) return null;

  // 1. Check in-memory tier (instant zero-ms lookup)
  const mem = memoryRouteCache.get(cacheKey);
  if (mem && mem.points && mem.points.length > 0) {
    return mem;
  }

  // 2. Check sessionStorage tier (survives route navigation & page changes)
  if (typeof window !== "undefined" && window.sessionStorage) {
    try {
      const raw = sessionStorage.getItem(STORAGE_PREFIX + cacheKey);
      if (raw) {
        const parsed = JSON.parse(raw) as CachedRoute;
        if (parsed && Array.isArray(parsed.points) && parsed.points.length > 0) {
          // Warm up memory cache
          memoryRouteCache.set(cacheKey, parsed);
          return parsed;
        }
      }
    } catch {
      // Storage unavailable or quota exceeded; gracefully ignore
    }
  }

  return null;
}

/**
 * Cache route data returned by the backend (Mapbox Directions / Geoapify routing).
 * Routing keys stay server-side; the browser never calls a routing API.
 */
export function setCachedRouteData(
  cacheKey: string,
  data: {
    overviewPolyline?: string;
    points?: { lat: number; lng: number }[];
    totalDistance?: string;
    totalDuration?: string;
  }
): void {
  if (!cacheKey) return;
  const points =
    data.points && data.points.length > 0
      ? data.points
      : data.overviewPolyline
      ? decodePolyline(data.overviewPolyline)
      : [];

  if (points.length === 0) return;

  const cachedRoute: CachedRoute = {
    overviewPolyline: data.overviewPolyline || "",
    points,
    totalDistance: data.totalDistance,
    totalDuration: data.totalDuration,
    cachedAt: Date.now(),
  };

  memoryRouteCache.set(cacheKey, cachedRoute);
  if (typeof window !== "undefined" && window.sessionStorage) {
    try {
      sessionStorage.setItem(STORAGE_PREFIX + cacheKey, JSON.stringify(cachedRoute));
    } catch {
      // Ignore quota errors
    }
  }
}

/**
 * Persist map viewport (center and zoom) so user doesn't lose camera perspective when navigating back.
 * `framing` names the stops and day it was on: the map only goes back to it while they're the same.
 */
export function saveMapViewport(
  tripId: string,
  center: { lat: number; lng: number },
  zoom: number,
  framing?: string
): void {
  if (typeof window !== "undefined" && window.sessionStorage && tripId) {
    try {
      sessionStorage.setItem(
        VIEWPORT_PREFIX + tripId,
        JSON.stringify({ center, zoom, framing, timestamp: Date.now() })
      );
    } catch {
      // Ignore storage errors
    }
  }
}

/**
 * Get previously saved map viewport for a trip.
 */
export function getMapViewport(
  tripId: string
): { center: { lat: number; lng: number }; zoom: number; framing?: string } | null {
  if (typeof window !== "undefined" && window.sessionStorage && tripId) {
    try {
      const raw = sessionStorage.getItem(VIEWPORT_PREFIX + tripId);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed?.center?.lat && parsed?.center?.lng && parsed?.zoom) {
          return {
            center: parsed.center,
            zoom: parsed.zoom,
            framing: typeof parsed.framing === "string" ? parsed.framing : undefined,
          };
        }
      }
    } catch {
      // Ignore storage errors
    }
  }
  return null;
}
