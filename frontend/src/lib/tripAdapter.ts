/**
 * Trip Adapter for Waypoint Frontend.
 *
 * Bridges Trip Creation state/JSON to the exact array-based StopInput format,
 * lowercase style tokens, and detourKm required by the Recommendation System.
 */

import type { StopInput } from "./api";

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

export function convertDetourToKm(
  detourKm?: number | string | null,
  maxOffPathMiles?: number | string | null
): number | undefined {
  if (detourKm !== undefined && detourKm !== null && detourKm !== "") {
    const num = typeof detourKm === "string" ? parseFloat(detourKm) : detourKm;
    if (!isNaN(num) && num > 0) {
      return Math.min(50, Math.max(1, Math.round(num * 10) / 10));
    }
  }
  if (maxOffPathMiles !== undefined && maxOffPathMiles !== null && maxOffPathMiles !== "") {
    const num = typeof maxOffPathMiles === "string" ? parseFloat(maxOffPathMiles) : maxOffPathMiles;
    if (!isNaN(num) && num > 0) {
      const km = num * 1.60934;
      return Math.min(50, Math.max(1, Math.round(km * 10) / 10));
    }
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
  startingCity?: string | null;
  startingCityPlaceId?: string | null;
  endingCity?: string | null;
  endingCityPlaceId?: string | null;
  stopsAlongWay?: string[];
  stopsAlongWayPlaceIds?: string[];
}

/**
 * Transforms discrete place fields from trip JSON into the canonical StopInput[] array.
 */
export function buildRecommenderStops(trip: MinimalTripPlaces): StopInput[] {
  // 1. If stops array already present with valid elements
  if (trip.stops && Array.isArray(trip.stops) && trip.stops.length > 0) {
    if (trip.tripType === "destination") {
      return [trip.stops[0]];
    }
    return trip.stops;
  }

  // 2. Destination trip: exactly one stop
  if (trip.tripType === "destination") {
    const name = (trip.primaryDestination || "Destination").split(",")[0].trim();
    const placeId = trip.primaryDestinationPlaceId || "dest_place_id";
    return [{ placeId, name }];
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

  const endName = (isRound ? startName : trip.endingCity || "End City").split(",")[0].trim();
  const endPlaceId = isRound ? startPlaceId : trip.endingCityPlaceId || "end_city_id";
  stops.push({ placeId: endPlaceId, name: endName });

  return stops;
}

import type { TripPlanResponse, TripResponse, PlanSuggestion } from "./api";
import type { TripLocation, SwapSuggestion } from "@/app/trip-planning/page";

const CATEGORY_IMAGES: Record<string, string> = {
  nature: "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=400&q=80",
  parks: "https://images.unsplash.com/photo-1448375240586-882707db888b?auto=format&fit=crop&w=400&q=80",
  beaches: "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=400&q=80",
  museums: "https://images.unsplash.com/photo-1572978393527-32111d428784?auto=format&fit=crop&w=400&q=80",
  art: "https://images.unsplash.com/photo-1534438327276-14e5300c3a48?auto=format&fit=crop&w=400&q=80",
  culture: "https://images.unsplash.com/photo-1579783900882-c0d3dad7b119?auto=format&fit=crop&w=400&q=80",
  food: "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=400&q=80",
  dining: "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=400&q=80",
  sightseeing: "https://images.unsplash.com/photo-1477959858617-67f30bc75b82?auto=format&fit=crop&w=400&q=80",
  landmarks: "https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=400&q=80",
  roadside: "https://images.unsplash.com/photo-1469854523086-cc02fe5d8800?auto=format&fit=crop&w=400&q=80",
  nightlife: "https://images.unsplash.com/photo-1514525253161-7a46d19cd819?auto=format&fit=crop&w=400&q=80",
  adventure: "https://images.unsplash.com/photo-1519904981063-b0cf448d479e?auto=format&fit=crop&w=400&q=80",
  shopping: "https://images.unsplash.com/photo-1441986300917-64674bd600d8?auto=format&fit=crop&w=400&q=80",
  relaxation: "https://images.unsplash.com/photo-1540555700478-4be289fbecef?auto=format&fit=crop&w=400&q=80",
  cities: "https://images.unsplash.com/photo-1480714378408-67cf0d13bc1b?auto=format&fit=crop&w=400&q=80",
};

export function getImageForCategory(category?: string | null): string {
  if (!category) return CATEGORY_IMAGES.sightseeing;
  const lower = category.toLowerCase();
  for (const [key, url] of Object.entries(CATEGORY_IMAGES)) {
    if (lower.includes(key)) return url;
  }
  return CATEGORY_IMAGES.sightseeing;
}

export function formatPlanDate(dateStr?: string | null): string | null {
  if (!dateStr) return null;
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

  return {
    id: `swap-sug-${pid}`,
    placeId: sug.placeId,
    place_id: sug.placeId,
    name: sug.name,
    formattedAddress: (sug as { address?: string }).address || `${sug.name}, ${sug.category}`,
    formatted_address: (sug as { address?: string }).address || `${sug.name}, ${sug.category}`,
    latitude: sug.location?.lat ?? null,
    longitude: sug.location?.lng ?? null,
    geometry: sug.location
      ? { location: { lat: sug.location.lat, lng: sug.location.lng } }
      : null,
    imageUrl: sug.imageUrl || getImageForCategory(sug.category),
    description:
      filteredReasons.length > 0
        ? filteredReasons.join(" • ")
        : `Recommended ${sug.category} highlight`,
    travelTime: (sug as { detourKm?: number }).detourKm
      ? `+${Math.round((sug as { detourKm?: number }).detourKm!)} km detour`
      : "Alternative sight",
    matchLabel: sug.category
      ? `${sug.category.charAt(0).toUpperCase() + sug.category.slice(1)} Alternative`
      : "Recommended Stop",
    rating,
    userRatingsTotal,
    types: sug.types ?? [sug.category],
    timeWindow: "01:00 PM – 03:00 PM",
  };
}

export function adaptPlanToTripLocations(
  plan?: TripPlanResponse | null,
  trip?: TripResponse | null
): {
  locations: TripLocation[];
  additionalStops: SwapSuggestion[];
} {
  const suggestionsList = plan?.suggestions ?? [];
  const additionalStops: SwapSuggestion[] = suggestionsList.map(mapPlanSuggestionToSwap);

  if (plan?.days && plan.days.length > 0) {
    const locations: TripLocation[] = [];

    plan.days.forEach((day, dayIdx) => {
      const dayNum = (day.dayIndex ?? dayIdx) + 1;
      const dayDateFormatted = formatPlanDate(day.date) || `Day ${dayNum}`;
      const dayTitle = `Day ${dayNum} · ${day.stopName || `Stop ${dayNum}`}`;

      if (day.activities && day.activities.length > 0) {
        day.activities.forEach((act, actIdx) => {
          const actId = act.placeId || `act-${dayNum}-${actIdx + 1}`;
          const timeWindow =
            formatTimeRange(act.startTime, act.endTime) || "Flexible Schedule";

          const relatedSuggestions = additionalStops
            .filter((s) => s.types?.includes(act.category) || s.placeId !== act.placeId)
            .slice(0, 2);

          const { rating, userRatingsTotal, filteredReasons } = parseRatingInfo(
            act.rating,
            act.userRatingCount ?? act.user_rating_count,
            act.reasons
          );

          const loc: TripLocation = {
            id: `loc-${actId}`,
            placeId: act.placeId ?? null,
            place_id: act.placeId ?? null,
            name: act.name,
            formattedAddress: `${act.name}, ${day.stopName}`,
            formatted_address: `${act.name}, ${day.stopName}`,
            latitude: act.location?.lat ?? null,
            longitude: act.location?.lng ?? null,
            geometry: act.location
              ? { location: { lat: act.location.lat, lng: act.location.lng } }
              : null,
            imageUrl: act.imageUrl || getImageForCategory(act.category),
            description:
              filteredReasons.length > 0
                ? filteredReasons.join(" • ")
                : `${act.category.charAt(0).toUpperCase() + act.category.slice(1)} in ${day.stopName}`,
            nights: actIdx === day.activities.length - 1 ? 1 : null,
            type: act.category.charAt(0).toUpperCase() + act.category.slice(1),
            types: [act.category],
            status: `${act.startTime || "09:00"} - ${act.endTime || "12:00"}`,
            rating,
            userRatingsTotal,
            suggestions: relatedSuggestions,
            dayNumber: dayNum,
            dayTitle,
            dayDate: dayDateFormatted,
            startTime: act.startTime,
            endTime: act.endTime,
            timeWindow,
            timeSlot: `${act.category} · ${day.stopName}`,
            weather: act.weather,
            dayWeather: day.weather,
          };
          locations.push(loc);
        });
      } else {
        locations.push({
          id: `day-placeholder-${dayNum}`,
          name: day.stopName || `Day ${dayNum}`,
          formattedAddress: day.stopName,
          dayNumber: dayNum,
          dayTitle,
          dayDate: dayDateFormatted,
          dayWeather: day.weather,
          timeWindow: "09:00 AM – 06:00 PM",
          status: "Planning",
          imageUrl: day.imageUrl || getImageForCategory("sightseeing"),
          suggestions: [],
        });
      }
    });

    if (locations.length > 0) {
      return { locations, additionalStops };
    }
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
          imageUrl: getImageForCategory("sightseeing"),
          suggestions: [],
        };
      });

      return { locations: synthLocations, additionalStops };
    }
  }

  return { locations: [], additionalStops: [] };
}

