// Multi-tier caching system for Google Maps JavaScript SDK and driving route directions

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

let googleMapsScriptPromise: Promise<typeof google.maps> | null = null;
const memoryRouteCache = new Map<string, CachedRoute>();

const STORAGE_PREFIX = "waypoint_route_v2_";
const VIEWPORT_PREFIX = "waypoint_map_viewport_";

/**
 * Extract normalized latitude and longitude numbers from either top-level fields
 * or Google Places geometry.location (supports functions and literal numbers).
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
 * Load the Google Maps JavaScript SDK using modern async loading pattern with callback.
 * Caches the loaded promise globally so subsequent calls resolve in 0ms.
 */
export function loadGoogleMapsScript(apiKey: string): Promise<typeof google.maps> {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Cannot load Google Maps on the server."));
  }

  // If already loaded and Map constructor is ready, resolve immediately
  if (typeof window.google?.maps?.Map === "function") {
    return Promise.resolve(window.google.maps);
  }

  if (googleMapsScriptPromise) {
    return googleMapsScriptPromise;
  }

  googleMapsScriptPromise = new Promise((resolve, reject) => {
    const callbackName = "__waypoint_google_maps_callback__";

    const finalize = async () => {
      try {
        if (window.google?.maps?.importLibrary) {
          // Explicitly import required libraries to populate constructors
          await Promise.all([
            window.google.maps.importLibrary("maps"),
            window.google.maps.importLibrary("marker"),
            window.google.maps.importLibrary("geometry"),
          ]);
        }

        if (typeof window.google?.maps?.Map === "function") {
          resolve(window.google.maps);
        } else {
          reject(new Error("Google Maps Map constructor is not available."));
        }
      } catch (err) {
        googleMapsScriptPromise = null;
        reject(err);
      } finally {
        delete (window as unknown as Record<string, unknown>)[callbackName];
      }
    };

    (window as unknown as Record<string, unknown>)[callbackName] = finalize;

    const existingScript = document.querySelector<HTMLScriptElement>(
      'script[src*="maps.googleapis.com/maps/api/js"]'
    );
    if (existingScript) {
      if (typeof window.google?.maps?.Map === "function") {
        resolve(window.google.maps);
        return;
      }
      existingScript.addEventListener("load", finalize);
      existingScript.addEventListener("error", (err) => {
        googleMapsScriptPromise = null;
        reject(err);
      });
      return;
    }

    const script = document.createElement("script");
    // Only load geometry and marker libraries (no Places library on frontend)
    script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(
      apiKey
    )}&libraries=geometry,marker&loading=async&callback=${callbackName}`;
    script.async = true;
    script.defer = true;

    script.onerror = (error) => {
      googleMapsScriptPromise = null;
      delete (window as unknown as Record<string, unknown>)[callbackName];
      reject(new Error(`Failed to load Google Maps SDK: ${error}`));
    };

    document.head.appendChild(script);
  });

  return googleMapsScriptPromise;
}

/**
 * Generate a deterministic cache key from an ordered sequence of trip stops.
 * Works with both custom stop IDs and Google Places place_id values.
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
 * Cache route data returned by the backend Routes API.
 * Avoids any need for client-side Google Directions API calls.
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
 * Safely cache a route calculation result in both memory and sessionStorage
 * only when a valid, successful response exists.
 */
export function setCachedRoute(
  cacheKey: string,
  result: google.maps.DirectionsResult
): void {
  // Guard: Only cache if valid response with routes exists
  if (!cacheKey || !result || !Array.isArray(result.routes) || result.routes.length === 0) {
    return;
  }

  const route = result.routes[0];
  if (!route || !route.overview_polyline) {
    return;
  }

  const points = decodePolyline(route.overview_polyline);
  if (points.length === 0) {
    return;
  }

  // Calculate total distance and duration safely from legs
  let totalDistanceMeters = 0;
  let totalDurationSeconds = 0;
  if (Array.isArray(route.legs)) {
    for (const leg of route.legs) {
      if (leg.distance?.value) totalDistanceMeters += leg.distance.value;
      if (leg.duration?.value) totalDurationSeconds += leg.duration.value;
    }
  }

  const totalDistance =
    totalDistanceMeters > 0
      ? `${(totalDistanceMeters / 1609.34).toFixed(0)} mi`
      : undefined;

  const totalDuration =
    totalDurationSeconds > 0
      ? `${Math.floor(totalDurationSeconds / 3600)}h ${Math.round(
          (totalDurationSeconds % 3600) / 60
        )}m`
      : undefined;

  let bounds: CachedRoute["bounds"] = undefined;
  if (route.bounds) {
    try {
      const ne = typeof route.bounds.getCenter === "function" ? undefined : undefined;
      void ne;
      // Extract numeric bounds values
      bounds = {
        north: Math.max(...points.map((p) => p.lat)),
        south: Math.min(...points.map((p) => p.lat)),
        east: Math.max(...points.map((p) => p.lng)),
        west: Math.min(...points.map((p) => p.lng)),
      };
    } catch {
      // Ignore bounds failure
    }
  }

  const payload: CachedRoute = {
    overviewPolyline: route.overview_polyline,
    points,
    totalDistance,
    totalDuration,
    summary: route.summary || "",
    bounds,
    cachedAt: Date.now(),
  };

  // Save to memory
  memoryRouteCache.set(cacheKey, payload);

  // Save to sessionStorage
  if (typeof window !== "undefined" && window.sessionStorage) {
    try {
      sessionStorage.setItem(STORAGE_PREFIX + cacheKey, JSON.stringify(payload));
    } catch {
      // SessionStorage full or restricted; memory cache still works
    }
  }
}

/**
 * Persist map viewport (center and zoom) so user doesn't lose camera perspective when navigating back.
 */
export function saveMapViewport(
  tripId: string,
  center: { lat: number; lng: number },
  zoom: number
): void {
  if (typeof window !== "undefined" && window.sessionStorage && tripId) {
    try {
      sessionStorage.setItem(
        VIEWPORT_PREFIX + tripId,
        JSON.stringify({ center, zoom, timestamp: Date.now() })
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
): { center: { lat: number; lng: number }; zoom: number } | null {
  if (typeof window !== "undefined" && window.sessionStorage && tripId) {
    try {
      const raw = sessionStorage.getItem(VIEWPORT_PREFIX + tripId);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed?.center?.lat && parsed?.center?.lng && parsed?.zoom) {
          return { center: parsed.center, zoom: parsed.zoom };
        }
      }
    } catch {
      // Ignore storage errors
    }
  }
  return null;
}
