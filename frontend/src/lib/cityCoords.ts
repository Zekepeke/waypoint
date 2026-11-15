import { searchPlaces } from "./api";

export type LatLng = { lat: number; lng: number };

// In-memory cache for dynamic geocoding results
const geocodeCache = new Map<string, LatLng>();

// Known airport and major city coordinates used for instant flight paths, geocoding fallbacks, and destination imagery
export const KNOWN_AIRPORT_OR_CITY_COORDS: Record<string, { lat: number; lng: number; code?: string }> = {
  "new york": { lat: 40.7128, lng: -74.006, code: "JFK" },
  jfk: { lat: 40.6413, lng: -73.7781, code: "JFK" },
  chicago: { lat: 41.8781, lng: -87.6298, code: "ORD" },
  ord: { lat: 41.9742, lng: -87.9073, code: "ORD" },
  "los angeles": { lat: 34.0522, lng: -118.2437, code: "LAX" },
  lax: { lat: 33.9416, lng: -118.4085, code: "LAX" },
  "san francisco": { lat: 37.7749, lng: -122.4194, code: "SFO" },
  sfo: { lat: 37.6213, lng: -122.379, code: "SFO" },
  london: { lat: 51.5074, lng: -0.1278, code: "LHR" },
  lhr: { lat: 51.47, lng: -0.4543, code: "LHR" },
  paris: { lat: 48.8566, lng: 2.3522, code: "CDG" },
  cdg: { lat: 49.0097, lng: 2.5479, code: "CDG" },
  tokyo: { lat: 35.6762, lng: 139.6503, code: "HND" },
  hnd: { lat: 35.5494, lng: 139.7798, code: "HND" },
  nrt: { lat: 35.772, lng: 140.3929, code: "NRT" },
  barcelona: { lat: 41.3879, lng: 2.1699, code: "BCN" },
  bcn: { lat: 41.2974, lng: 2.0833, code: "BCN" },
  madrid: { lat: 40.4168, lng: -3.7038, code: "MAD" },
  mad: { lat: 40.4839, lng: -3.568, code: "MAD" },
  rome: { lat: 41.9028, lng: 12.4964, code: "FCO" },
  fco: { lat: 41.8003, lng: 12.2389, code: "FCO" },
  florence: { lat: 43.7696, lng: 11.2558 },
  venice: { lat: 45.4408, lng: 12.3155 },
  milan: { lat: 45.4642, lng: 9.19 },
  como: { lat: 45.8081, lng: 9.0852 },
  amalfi: { lat: 40.634, lng: 14.6027 },
  positano: { lat: 40.6281, lng: 14.485 },
  miami: { lat: 25.7617, lng: -80.1918, code: "MIA" },
  mia: { lat: 25.7959, lng: -80.287, code: "MIA" },
  seattle: { lat: 47.6062, lng: -122.3321, code: "SEA" },
  sea: { lat: 47.4502, lng: -122.3088, code: "SEA" },
  atlanta: { lat: 33.749, lng: -84.388, code: "ATL" },
  atl: { lat: 33.6407, lng: -84.4277, code: "ATL" },
  boston: { lat: 42.3601, lng: -71.0589, code: "BOS" },
  bos: { lat: 42.3656, lng: -71.0096, code: "BOS" },
  dallas: { lat: 32.7767, lng: -96.797, code: "DFW" },
  dfw: { lat: 32.8998, lng: -97.0403, code: "DFW" },
  denver: { lat: 39.7392, lng: -104.9903, code: "DEN" },
  den: { lat: 39.8561, lng: -104.6737, code: "DEN" },
  austin: { lat: 30.2672, lng: -97.7431, code: "AUS" },
  aus: { lat: 30.1975, lng: -97.6664, code: "AUS" },
  toronto: { lat: 43.6532, lng: -79.3832, code: "YYZ" },
  yyz: { lat: 43.6777, lng: -79.6248, code: "YYZ" },
  sydney: { lat: -33.8688, lng: 151.2093, code: "SYD" },
  syd: { lat: -33.9399, lng: 151.1753, code: "SYD" },
  amsterdam: { lat: 52.3676, lng: 4.9041, code: "AMS" },
  berlin: { lat: 52.52, lng: 13.405, code: "BER" },
  vienna: { lat: 48.2082, lng: 16.3738, code: "VIE" },
  prague: { lat: 50.0755, lng: 14.4378, code: "PRG" },
  dublin: { lat: 53.3498, lng: -6.2603, code: "DUB" },
  lisbon: { lat: 38.7223, lng: -9.1393, code: "LIS" },
  athens: { lat: 37.9838, lng: 23.7275, code: "ATH" },
  honolulu: { lat: 21.3069, lng: -157.8583, code: "HNL" },
  "las vegas": { lat: 36.1699, lng: -115.1398, code: "LAS" },
  vancouver: { lat: 49.2827, lng: -123.1207, code: "YVR" },
};

export function lookupKnownAirportOrCityCoords(query?: string | null): LatLng | null {
  if (!query) return null;
  const qLower = query.toLowerCase().trim();
  const cached = geocodeCache.get(qLower);
  if (cached) return cached;

  // Whole names only: "Madison" must not match the "mad" airport code, or "Cordoba" the "ord" one. A code matches
  // only when it is the whole query; a city when it is the query's first part ("Chicago, IL") or a whole word in it.
  const head = qLower.split(",")[0].trim();
  const words = new Set(qLower.split(/[^a-z0-9]+/).filter(Boolean));
  for (const [key, val] of Object.entries(KNOWN_AIRPORT_OR_CITY_COORDS)) {
    const isCode = key.length <= 3;
    const hit = isCode
      ? qLower === key || head === key
      : qLower === key || head === key || qLower.includes(` ${key} `) || words.has(key) || (key.includes(" ") && qLower.includes(key));
    if (hit) {
      const result = { lat: val.lat, lng: val.lng };
      geocodeCache.set(qLower, result);
      return result;
    }
  }
  return null;
}

/** How far from a city its nearest known airport can be and still count as the one it flies from. */
const NEAREST_AIRPORT_MAX_KM = 150;

function kmBetween(a: LatLng, b: LatLng): number {
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/** The known airport closest to a point (within 150 km), with its code; null when none is that near. */
export function nearestKnownAirport(point: LatLng): (LatLng & { code: string }) | null {
  let best: (LatLng & { code: string }) | null = null;
  let bestKm = NEAREST_AIRPORT_MAX_KM;
  for (const [key, val] of Object.entries(KNOWN_AIRPORT_OR_CITY_COORDS)) {
    if (key.length !== 3 || !val.code) continue; // airport entries are keyed by their code ("ord")
    const km = kmBetween(point, val);
    if (km <= bestKm) {
      bestKm = km;
      best = { lat: val.lat, lng: val.lng, code: val.code };
    }
  }
  return best;
}

/** Resolves the airport location (runways/terminals) for a given city or airport query */
export function lookupAirportCoords(query?: string | null): LatLng | null {
  if (!query) return null;
  const qLower = query.toLowerCase().trim();
  const cached = geocodeCache.get(`airport:${qLower}`);
  if (cached) return cached;

  // 1. Direct airport code match
  if (KNOWN_AIRPORT_OR_CITY_COORDS[qLower]?.code) {
    const code = KNOWN_AIRPORT_OR_CITY_COORDS[qLower].code!.toLowerCase();
    if (KNOWN_AIRPORT_OR_CITY_COORDS[code]) {
      const pt = { lat: KNOWN_AIRPORT_OR_CITY_COORDS[code].lat, lng: KNOWN_AIRPORT_OR_CITY_COORDS[code].lng };
      geocodeCache.set(`airport:${qLower}`, pt);
      return pt;
    }
  }

  // 2. Search by city name for matching entry with airport code
  for (const [key, val] of Object.entries(KNOWN_AIRPORT_OR_CITY_COORDS)) {
    if (qLower === key || qLower.includes(key) || key.includes(qLower)) {
      if (val.code) {
        const codeKey = val.code.toLowerCase();
        if (KNOWN_AIRPORT_OR_CITY_COORDS[codeKey]) {
          const pt = { lat: KNOWN_AIRPORT_OR_CITY_COORDS[codeKey].lat, lng: KNOWN_AIRPORT_OR_CITY_COORDS[codeKey].lng };
          geocodeCache.set(`airport:${qLower}`, pt);
          return pt;
        }
      }
      const pt = { lat: val.lat, lng: val.lng };
      geocodeCache.set(`airport:${qLower}`, pt);
      return pt;
    }
  }
  return null;
}

/** Geocode a city or destination through the backend (OpenStreetMap via Geoapify); results are cached. */
export async function geocodeViaBackend(query: string): Promise<LatLng | null> {
  if (!query || !query.trim()) return null;
  const qLower = query.toLowerCase().trim();
  const cached = geocodeCache.get(qLower);
  if (cached) return cached;

  const known = lookupKnownAirportOrCityCoords(query);
  if (known) return known;

  const results = await searchPlaces(query);
  const first = results.find((r) => r.latitude != null && r.longitude != null);
  if (first) {
    const coords: LatLng = { lat: Number(first.latitude), lng: Number(first.longitude) };
    geocodeCache.set(qLower, coords);
    return coords;
  }
  return null;
}

