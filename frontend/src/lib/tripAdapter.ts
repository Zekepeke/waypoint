/**
 * Trip Adapter for Waypoint Frontend.
 *
 * Bridges Trip Creation state/JSON to the exact array-based StopInput format,
 * lowercase style tokens, and detourKm required by the Recommendation System.
 */

import type { StopInput } from "./api";
import { hiddenDayLabel } from "@/lib/hiddenDates";

export const STYLE_UI_TO_ENGINE: Record<string, string> = {
  // Dropdown style labels/values
  sightseeing: "sightseeing",
  "culture & museums": "museums",
  museums: "museums",
  "food & dining": "food",
  food: "food",
  "nature & outdoors": "nature",
  nature: "nature",
  "beaches & coast": "beaches",
  beaches: "beaches",
  "relaxation & wellness": "relaxation",
  relaxation: "relaxation",
  "nightlife & social": "nightlife",
  nightlife: "nightlife",
  "adventure & sports": "adventure",
  adventure: "adventure",
  "shopping & markets": "shopping",
  shopping: "shopping",
  "roadside attractions": "roadside",
  "roadside stops": "roadside",
  roadside: "roadside",
  // Additional recommendation engine styles
  landmarks: "landmarks",
  art: "art",
  history: "history",
  parks: "parks",
  entertainment: "entertainment",
  cities: "cities",
  family: "family",
};

export function mapUiStyleToEngine(style: string): string {
  if (!style) return "sightseeing";
  const normalized = style.trim().toLowerCase();
  return STYLE_UI_TO_ENGINE[normalized] || normalized;
}

export function mapStylesList(styles: string[]): string[] {
  const result: string[] = [];
  for (const s of styles) {
    const mapped = mapUiStyleToEngine(s);
    if (mapped && !result.includes(mapped)) {
      result.push(mapped);
    }
  }
  return result.length > 0 ? result : ["sightseeing", "museums"];
}

/**
 * How far off the trip a traveler may choose to go (preferences.detourKm), per trip type. Mirrors `off_path` in
 * backend/recommendation_system/config/defaults.yaml, which the backend enforces: on a road trip, how far either
 * side of the route a stop may be; on a destination trip, how far past the destination's own boundary.
 */
export const OFF_PATH_LIMITS: Record<"destination" | "road_trip", { min: number; max: number; default: number }> = {
  road_trip: { min: 1, max: 50, default: 15 },
  destination: { min: 0, max: 30, default: 0 },
};

/** The value kept within the trip type's bounds, to 0.1 km; undefined for anything that isn't a number. */
export function clampOffPathKm(
  tripType: "destination" | "road_trip",
  km: number | string | null | undefined
): number | undefined {
  if (km === undefined || km === null || km === "") return undefined;
  const num = typeof km === "string" ? parseFloat(km) : km;
  if (!Number.isFinite(num)) return undefined;
  const { min, max } = OFF_PATH_LIMITS[tripType];
  return Math.min(max, Math.max(min, Math.round(num * 10) / 10));
}

export function convertDetourToKm(
  detourKm?: number | string | null,
  maxOffPathMiles?: number | string | null,
  tripType: "destination" | "road_trip" = "road_trip"
): number | undefined {
  const km = clampOffPathKm(tripType, detourKm);
  if (km !== undefined) return km;
  if (maxOffPathMiles !== undefined && maxOffPathMiles !== null && maxOffPathMiles !== "") {
    const num = typeof maxOffPathMiles === "string" ? parseFloat(maxOffPathMiles) : maxOffPathMiles;
    if (Number.isFinite(num)) return clampOffPathKm(tripType, num * 1.60934);
  }
  return undefined;
}

export interface MinimalTripPlaces {
  tripType: "destination" | "road_trip";
  isRoundTrip?: boolean;
  roundTrip?: boolean;
  stops?: StopInput[];
  primaryDestination?: string | null;
  primaryDestinationPlaceId?: string | null;
  /** A destination trip's extra destinations: side trips from the main one (see scheduling/hub_trip.py). */
  additionalStops?: string[] | null;
  additionalStopPlaceIds?: string[] | null;
  startingCity?: string | null;
  startingCityPlaceId?: string | null;
  endingCity?: string | null;
  endingCityPlaceId?: string | null;
  stopsAlongWay?: string[];
  stopsAlongWayPlaceIds?: string[];
}

/** A destination trip's extra destinations after its main one, without the main one listed again. */
function extraDestinations(trip: MinimalTripPlaces, mainPlaceId: string): StopInput[] {
  const seen = new Set([mainPlaceId]);
  const extras: StopInput[] = [];
  (trip.additionalStops ?? []).forEach((name, idx) => {
    const placeId = trip.additionalStopPlaceIds?.[idx] || `additional_${idx + 1}`;
    if (seen.has(placeId)) return;
    seen.add(placeId);
    extras.push({ placeId, name: name.split(",")[0].trim() });
  });
  return extras;
}

/**
 * Transforms discrete place fields from trip JSON into the canonical StopInput[] array. A destination trip's list is
 * its main destination first (the hub the other destinations are side trips from), then the additional ones.
 */
export function buildRecommenderStops(trip: MinimalTripPlaces): StopInput[] {
  // 1. If stops array already present with valid elements
  if (trip.stops && Array.isArray(trip.stops) && trip.stops.length > 0) {
    if (trip.tripType === "destination") {
      // The form saves only the main destination in `stops`; a list that already has more is used as it is.
      return trip.stops.length === 1 ? [trip.stops[0], ...extraDestinations(trip, trip.stops[0].placeId)] : trip.stops;
    }
    return trip.stops;
  }

  // 2. Destination trip: the main destination, then any additional ones
  if (trip.tripType === "destination") {
    const name = (trip.primaryDestination || "Destination").split(",")[0].trim();
    const placeId = trip.primaryDestinationPlaceId || "dest_place_id";
    return [{ placeId, name }, ...extraDestinations(trip, placeId)];
  }

  // 3. Road trip: starting city -> waypoints -> ending city
  const isRound = trip.roundTrip ?? trip.isRoundTrip ?? false;
  const stops: StopInput[] = [];

  const startName = (trip.startingCity || "Start City").split(",")[0].trim();
  const startPlaceId = trip.startingCityPlaceId || "start_city_id";
  stops.push({ placeId: startPlaceId, name: startName });

  const waypoints = trip.stopsAlongWay || [];
  const waypointPids = trip.stopsAlongWayPlaceIds || [];
  waypoints.forEach((wName, idx) => {
    const pid = waypointPids[idx] || `waypoint_${idx + 1}`;
    stops.push({ placeId: pid, name: wName.split(",")[0].trim() });
  });

  if (isRound) {
    // The destination the traveler chose is where the trip turns around (the first half's end); the trip then comes
    // home. With no destination (or one saved as the start itself, as older round trips were), it is only the way home.
    const destinationId = trip.endingCityPlaceId;
    if (trip.endingCity && destinationId && destinationId !== startPlaceId) {
      stops.push({ placeId: destinationId, name: trip.endingCity.split(",")[0].trim() });
    }
    stops.push({ placeId: startPlaceId, name: startName });
  } else {
    stops.push({
      placeId: trip.endingCityPlaceId || "end_city_id",
      name: (trip.endingCity || "End City").split(",")[0].trim(),
    });
  }

  return stops;
}

import type { PlanDayReason, PlanDayWeather, TripPlanResponse, TripResponse, PlanSuggestion } from "./api";
import type { TripLocation, SwapSuggestion, PlaceInfo } from "@/app/trip-planning/page";

export function formatPlanDate(dateStr?: string | null): string | null {
  if (!dateStr) return null;
  // A shared trip's stand-in date: no date to show (the day's title already says "Day N").
  if (hiddenDayLabel(dateStr)) return null;
  try {
    const parts = dateStr.split("-");
    if (parts.length === 3) {
      const year = parseInt(parts[0], 10);
      const month = parseInt(parts[1], 10) - 1;
      const day = parseInt(parts[2], 10);
      const d = new Date(year, month, day);
      if (!isNaN(d.getTime())) {
        return d.toLocaleDateString("en-US", {
          weekday: "short",
          month: "short",
          day: "numeric",
        });
      }
    }
    const d = new Date(dateStr);
    if (!isNaN(d.getTime())) {
      return d.toLocaleDateString("en-US", {
        weekday: "short",
        month: "short",
        day: "numeric",
      });
    }
  } catch {
    // fallback
  }
  return dateStr;
}

export function formatTimeRange(start?: string | null, end?: string | null): string {
  if (!start && !end) return "";
  if (!start) return formatDisplayTimeOnly(end);
  if (!end) return formatDisplayTimeOnly(start);
  return `${formatDisplayTimeOnly(start)} – ${formatDisplayTimeOnly(end)}`;
}

function formatDisplayTimeOnly(t?: string | null): string {
  if (!t) return "";
  const parts = t.split(":");
  if (parts.length < 2) return t;
  const h = parseInt(parts[0], 10);
  const m = parts[1].slice(0, 2);
  if (isNaN(h)) return t;
  const ampm = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12}:${m} ${ampm}`;
}

export function parseRatingInfo(
  explicitRating?: number | null,
  explicitCount?: number | null,
  reasons?: string[]
): { rating: number | null; userRatingsTotal: number | null; filteredReasons: string[] } {
  let rating = (explicitRating !== undefined && explicitRating !== null && explicitRating > 0) ? explicitRating : null;
  let userRatingsTotal = (explicitCount !== undefined && explicitCount !== null && explicitCount > 0) ? explicitCount : null;
  const filteredReasons: string[] = [];

  const ratingRegex = /([\d.]+)★\s+from\s+([\d.]+[kK]?)\s+reviews/i;

  if (reasons) {
    for (const r of reasons) {
      const match = r.match(ratingRegex);
      if (match) {
        if (rating == null) {
          const parsedR = parseFloat(match[1]);
          if (!isNaN(parsedR)) rating = parsedR;
        }
        if (userRatingsTotal == null || userRatingsTotal <= 0) {
          const rawCount = match[2].toLowerCase();
          if (rawCount.endsWith("k")) {
            const countNum = parseFloat(rawCount.replace("k", ""));
            if (!isNaN(countNum)) userRatingsTotal = Math.round(countNum * 1000);
          } else {
            const countNum = parseInt(rawCount, 10);
            if (!isNaN(countNum)) userRatingsTotal = countNum;
          }
        }
        continue;
      }
      filteredReasons.push(r);
    }
  }

  return { rating, userRatingsTotal, filteredReasons };
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The line under a place's name: what it is, else why it was picked. */
function shortDescription(summary: string | null | undefined, reasons: string[], fallback: string): string {
  if (summary && summary.trim()) return capitalize(summary.trim());
  return reasons.length > 0 ? reasons.join(" · ") : fallback;
}

export function mapPlanSuggestionToSwap(
  sug: PlanSuggestion,
  index: number
): SwapSuggestion {
  const pid = sug.placeId || `sug-${index + 1}`;
  const { rating, userRatingsTotal, filteredReasons } = parseRatingInfo(
    sug.rating,
    sug.userRatingsTotal ?? sug.userRatingCount,
    sug.reasons
  );
  const address = sug.address || (sug.town ? `${sug.name}, ${sug.town}` : null);

  return {
    id: `swap-sug-${pid}`,
    placeId: sug.placeId,
    place_id: sug.placeId,
    name: sug.name,
    formattedAddress: address,
    formatted_address: address,
    latitude: sug.location?.lat ?? null,
    longitude: sug.location?.lng ?? null,
    geometry: sug.location
      ? { location: { lat: sug.location.lat, lng: sug.location.lng } }
      : null,
    imageUrl: sug.imageUrl || null, // PlaceImage finds a photo of the place itself, or maps it
    description: shortDescription(sug.summary, filteredReasons, `Recommended ${sug.category}`),
    travelTime: sug.detourKm ? `+${Math.round(sug.detourKm)} km detour` : null,
    matchLabel: sug.category ? capitalize(sug.category.replace(/_/g, " ")) : "Recommended Stop",
    rating,
    userRatingsTotal,
    types: sug.types ?? [sug.category],
    timeWindow: "01:00 PM – 03:00 PM",
    category: sug.category,
    isMeal: MEAL_CATEGORIES.has(sug.category),
    score: sug.score,
    reasons: filteredReasons,
    summary: sug.summary ?? null,
    about: sug.about ?? null,
    address: sug.address ?? null,
    website: sug.website ?? null,
    phone: sug.phone ?? null,
    openingHours: sug.openingHours ?? null,
    hoursSource: sug.hoursSource ?? null,
    wikipediaUrl: sug.wikipediaUrl ?? null,
    estimatedCostUsd: sug.estimatedCostUsd ?? null,
    costNote: sug.costNote ?? null,
    imageCredit: sug.imageCredit ?? null,
    imageCreditUrl: sug.imageCreditUrl ?? null,
    photoChecked: Boolean(sug.photoChecked),
  };
}

// Recommendation categories eaten at (backend defaults.yaml `meals`): a meal is only ever swapped for another.
const MEAL_CATEGORIES = new Set(["restaurant", "cafe"]);

// Categories close enough to stand in for one another, so a museum's swaps can include an art gallery.
const CATEGORY_GROUPS: string[][] = [
  ["landmark", "viewpoint", "plaza", "worship"],
  ["museum", "art", "performing_arts", "landmark", "worship"],
  ["park", "nature", "beach", "viewpoint"],
  ["restaurant", "cafe"],
  ["market", "shopping"],
  ["nightlife", "entertainment", "performing_arts"],
  ["family", "entertainment", "adventure"],
];

function categorySimilarity(a: PlaceInfo & { types?: string[] | null }, b: PlaceInfo & { types?: string[] | null }): number {
  if (a.category && a.category === b.category) return 1;
  const typesA = new Set((a.types ?? []).filter((t) => t !== "tourist_attraction"));
  const sharesType = (b.types ?? []).some((t) => typesA.has(t));
  if (sharesType) return 0.8;
  if (a.category && b.category && CATEGORY_GROUPS.some((g) => g.includes(a.category!) && g.includes(b.category!))) {
    return 0.6;
  }
  return 0.15;
}

function distanceKm(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

function coordsOf(p: { latitude?: number | null; longitude?: number | null; geometry?: { location: { lat: number; lng: number } } | null }) {
  if (p.geometry?.location) return p.geometry.location;
  return p.latitude != null && p.longitude != null ? { lat: p.latitude, lng: p.longitude } : null;
}

// Farthest a swap may be from the stop it replaces: a short detour on a road trip, across town on a city trip.
const MAX_SWAP_KM = 40;

function formatDistance(km: number): string {
  const miles = km * 0.621371;
  return miles < 0.1 ? "Right next to it" : `${miles < 10 ? miles.toFixed(1) : Math.round(miles)} mi away`;
}

/**
 * Swap alternatives for one stop: a meal only for another meal, then ranked by how alike the two places are
 * (same category, shared types, related categories), how close the alternative is, and its planner score.
 * Places already in the itinerary, and any more than MAX_SWAP_KM away, are left out.
 */
export function rankSwapSuggestions(
  target: TripLocation,
  pool: SwapSuggestion[],
  itinerary: TripLocation[],
  limit = 5
): SwapSuggestion[] {
  const here = coordsOf(target);
  const targetIsMeal = target.isMeal ?? MEAL_CATEGORIES.has(target.category ?? "");
  const planned = new Set(itinerary.map((loc) => loc.placeId || loc.name.toLowerCase()));
  const maxScore = Math.max(1e-6, ...pool.map((s) => s.score ?? 0));

  return pool
    .filter((s) => !planned.has(s.placeId || s.name.toLowerCase()) && !planned.has(s.name.toLowerCase()))
    .filter((s) => (s.isMeal ?? MEAL_CATEGORIES.has(s.category ?? "")) === targetIsMeal)
    .map((s) => {
      const there = coordsOf(s);
      return { s, km: here && there ? distanceKm(here, there) : null };
    })
    .filter(({ km }) => km == null || km <= MAX_SWAP_KM)
    .map(({ s, km }) => {
      const similarity = categorySimilarity(target, s);
      const proximity = km == null ? 0.3 : 1 / (1 + km / 3); // 3 km away counts half
      const quality = (s.score ?? 0) / maxScore;
      const rank = 0.4 * similarity + 0.35 * proximity + 0.25 * quality;
      const label = similarity >= 0.8 ? `Similar ${s.matchLabel?.toLowerCase() ?? "stop"}` : `Nearby ${s.matchLabel?.toLowerCase() ?? "stop"}`;
      return { s: { ...s, matchLabel: label, travelTime: km == null ? s.travelTime : formatDistance(km) }, rank };
    })
    .sort((a, b) => b.rank - a.rank)
    .slice(0, limit)
    .map(({ s }) => s);
}

/** One day of the generated plan, kept even when the traveler removes all its visits so it can be filled again. */
export interface PlanDaySummary {
  dayNumber: number;
  /** The plan's own date (YYYY-MM-DD): how the day is named when edits are saved. */
  planDate: string;
  dayTitle: string;
  dayDate: string;
  dayWeather?: PlanDayWeather | null;
  /** Why the planner planned the day this way; empty on plans made before reasons existed. */
  dayReasons?: PlanDayReason[];
  /** "explore", "transit" (a driving day) or "departure" (a destination trip's last day: the way home only). */
  kind?: string | null;
}

export function adaptPlanToTripLocations(
  plan?: TripPlanResponse | null,
  trip?: TripResponse | null
): {
  locations: TripLocation[];
  additionalStops: SwapSuggestion[];
  days: PlanDaySummary[];
} {
  const suggestionsList = plan?.suggestions ?? [];
  // Best first: the "suggested stops" list reads top to bottom by the planner's score.
  const additionalStops: SwapSuggestion[] = suggestionsList
    .map(mapPlanSuggestionToSwap)
    .sort((a, b) => (b.score ?? 0) - (a.score ?? 0));

  if (plan?.days && plan.days.length > 0) {
    const locations: TripLocation[] = [];
    const days: PlanDaySummary[] = [];

    plan.days.forEach((day, dayIdx) => {
      const dayNum = (day.dayIndex ?? dayIdx) + 1;
      const dayDateFormatted = hiddenDayLabel(day.date) ? "" : formatPlanDate(day.date) || `Day ${dayNum}`;
      const dayTitle = `Day ${dayNum} · ${day.stopName || `Stop ${dayNum}`}`;
      days.push({ dayNumber: dayNum, planDate: day.date, dayTitle, dayDate: dayDateFormatted, dayWeather: day.weather,
                  dayReasons: day.reasons ?? [], kind: day.kind });

      (day.activities ?? []).forEach((act, actIdx) => {
        const actId = act.placeId || (act.pinnedId ? `pin-${act.pinnedId}` : `act-${dayNum}-${actIdx + 1}`);
        const timeWindow =
          formatTimeRange(act.startTime, act.endTime) || "Flexible Schedule";

        const { rating, userRatingsTotal, filteredReasons } = parseRatingInfo(
          act.rating,
          act.userRatingCount ?? act.user_rating_count,
          act.reasons
        );

        const address = act.address || `${act.name}, ${day.stopName}`;
        const loc: TripLocation = {
          id: `loc-${actId}`,
          placeId: act.placeId ?? null,
          place_id: act.placeId ?? null,
          name: act.name,
          formattedAddress: address,
          formatted_address: address,
          latitude: act.location?.lat ?? null,
          longitude: act.location?.lng ?? null,
          geometry: act.location
            ? { location: { lat: act.location.lat, lng: act.location.lng } }
            : null,
          imageUrl: act.imageUrl || null, // PlaceImage finds a photo of the place itself, or maps it
          description: shortDescription(act.summary, filteredReasons, `${capitalize(act.category)} in ${day.stopName}`),
          nights: actIdx === day.activities.length - 1 ? 1 : null,
          type: act.category.charAt(0).toUpperCase() + act.category.slice(1),
          types: act.types && act.types.length > 0 ? act.types : [act.category],
          status: `${act.startTime || "09:00"} - ${act.endTime || "12:00"}`,
          rating,
          userRatingsTotal,
          suggestions: [],
          dayNumber: dayNum,
          dayTitle,
          dayDate: dayDateFormatted,
          planDate: day.date,
          startTime: act.startTime,
          endTime: act.endTime,
          timeWindow,
          timeSlot: `${act.category} · ${day.stopName}`,
          weather: act.weather,
          dayWeather: day.weather,
          mustVisit: Boolean(act.mustVisit),
          source: act.source ?? "planner",
          pinnedId: act.pinnedId ?? null,
          category: act.category,
          isMeal: Boolean(act.isMeal),
          score: act.score ?? null,
          reasons: filteredReasons,
          summary: act.summary ?? null,
          about: act.about ?? null,
          address: act.address ?? null,
          website: act.website ?? null,
          phone: act.phone ?? null,
          openingHours: act.openingHours ?? null,
          hoursSource: act.hoursSource ?? null,
          wikipediaUrl: act.wikipediaUrl ?? null,
          estimatedCostUsd: act.estimatedCostUsd ?? null,
          costNote: act.costNote ?? null,
          imageCredit: act.imageCredit ?? null,
          imageCreditUrl: act.imageCreditUrl ?? null,
          photoChecked: Boolean(act.photoChecked),
        };
        locations.push(loc);
      });
    });

    for (const loc of locations) {
      if (loc.placeId) loc.suggestions = rankSwapSuggestions(loc, additionalStops, locations);
    }
    return { locations, additionalStops, days };
  }

  // Fallback: Synthesize from trip.stops if available
  if (trip) {
    const stops = buildRecommenderStops({
      tripType: trip.tripType,
      roundTrip: trip.roundTrip ?? trip.isRoundTrip,
      primaryDestination: trip.primaryDestination,
      primaryDestinationPlaceId: trip.primaryDestinationPlaceId,
      startingCity: trip.startingCity,
      startingCityPlaceId: trip.startingCityPlaceId,
      endingCity: trip.endingCity,
      endingCityPlaceId: trip.endingCityPlaceId,
      stopsAlongWay: trip.stopsAlongWay,
      stopsAlongWayPlaceIds: trip.stopsAlongWayPlaceIds,
      stops: trip.stops,
    });

    if (stops.length > 0) {
      const synthLocations: TripLocation[] = stops.map((s, idx) => {
        const dayNum = idx + 1;
        return {
          id: `synth-stop-${s.placeId || idx + 1}`,
          placeId: s.placeId,
          place_id: s.placeId,
          name: s.name,
          formattedAddress: s.name,
          formatted_address: s.name,
          dayNumber: dayNum,
          dayTitle: `Day ${dayNum} · ${s.name}`,
          dayDate: formatPlanDate(trip.startDate),
          timeWindow: "09:00 AM – 05:00 PM",
          timeSlot: `Stop ${dayNum}`,
          type: "Destination Stop",
          status: "Scheduled",
          imageUrl: null,
          suggestions: [],
        };
      });

      return { locations: synthLocations, additionalStops, days: [] };
    }
  }

  return { locations: [], additionalStops: [], days: [] };
}

