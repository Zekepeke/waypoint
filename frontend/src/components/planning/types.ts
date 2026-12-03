import type { ReactNode } from "react";
import type { PlanDayReason, PlanDayWeather, PlanActivityWeather, StopSource } from "@/lib/api";

export type PlaceGeometry = {
  location: {
    lat: number;
    lng: number;
  };
};

export type GooglePlacesGeometry = PlaceGeometry;

/** What a place is and how to reach it, shown so travelers needn't look it up elsewhere. */
export type PlaceInfo = {
  /** Recommendation category ("museum", "restaurant"). */
  category?: string | null;
  isMeal?: boolean;
  score?: number | null;
  /** Why the planner picked it ("One of the area's top sights"). */
  reasons?: string[] | null;
  /** One line on what it is. */
  summary?: string | null;
  /** A paragraph on what it is. */
  about?: string | null;
  /** Street address from OpenStreetMap, when known. */
  address?: string | null;
  website?: string | null;
  phone?: string | null;
  openingHours?: string | null;
  /** "tomtom" when the hours came from TomTom (the card credits it); otherwise they are OpenStreetMap's. */
  hoursSource?: string | null;
  wikipediaUrl?: string | null;
  /** One traveler's estimated cost in USD (0 = free), and how it was estimated. */
  estimatedCostUsd?: number | null;
  costNote?: string | null;
  /** A photo found for the card earlier, stored with the trip, and whether one was looked for (none: show a map). */
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
};

export type SwapSuggestion = PlaceInfo & {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: PlaceGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  travelTime?: string | null;
  matchLabel?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  types?: string[] | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
};

export type TripLocation = PlaceInfo & {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: PlaceGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  nights?: number | null;
  type?: string | null;
  types?: string[] | null;
  status?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  suggestions?: SwapSuggestion[] | null;
  dayNumber?: number | null;
  dayTitle?: string | null;
  dayDate?: string | null;
  /** The plan day it's on (YYYY-MM-DD), for saving edits. */
  planDate?: string | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
  /** On the trip's must-visit list: always kept by the planner. */
  mustVisit?: boolean;
  /** Who put it in the plan (planner, a traveler, or a pinned item). */
  source?: StopSource;
  /** A pinned stop (an event at a fixed time): its item. It keeps its day and times; only removing it changes it. */
  pinnedId?: string | null;
};

export type DayGroupedLocations = {
  dayNumber: number;
  dayTitle: string;
  dayDate?: string | null;
  dayWeather?: PlanDayWeather | null;
  /** Why the planner planned the day this way (rain, sunset, typical weather). */
  dayReasons?: PlanDayReason[];
  locations: TripLocation[];
  totalStops: number;
  /** The plan's date (YYYY-MM-DD), when the day comes from a plan. */
  planDate?: string | null;
  /** The plan's kind of day: "departure" is a destination trip's last day, the way home and nothing else. */
  kind?: string | null;
};

export type TripMapRenderProps = {
  locations: TripLocation[];
  selectedLocation: TripLocation | null;
  onSelectLocation: (location: TripLocation) => void;
  selectedDay?: number | null;
  previewLocation?: (TripLocation | SwapSuggestion) | null;
  onDismissPreview?: () => void;
};

export type TripPlanningPageProps = {
  locations?: TripLocation[] | null;
  isLoading?: boolean;
  error?: string | null;
  tripTitle?: string | null;
  saveStatus?: string | null;
  tempUnit?: "F" | "C";
  onTempUnitChange?: (unit: "F" | "C") => void;
  onBack?: () => void;
  onRetryLocations?: () => void;
  onAddStop?: () => void;
  onEditLocation?: (location: TripLocation) => void;
  onShare?: () => void;
  onViewCalendar?: () => void;
  onLocationsChange?: (locations: TripLocation[]) => void;
  loadSuggestions?: (location: TripLocation) => Promise<SwapSuggestion[] | null | undefined>;
  onSwapLocation?: (
    location: TripLocation,
    suggestion: SwapSuggestion
  ) => Promise<TripLocation | null | undefined> | TripLocation | null | undefined;
  additionalSuggestions?: SwapSuggestion[] | null;
  onAddSuggestedStop?: (stop: SwapSuggestion) => void;
  renderMap?: (props: TripMapRenderProps) => ReactNode;
  tripType?: "destination" | "road_trip" | string | null;
};

export function formatDisplayTime(t?: string | null): string {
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

export function formatTimeWindow(
  startTime?: string | null,
  endTime?: string | null,
  timeWindow?: string | null
): string | null {
  if (timeWindow) return timeWindow;
  if (!startTime) return null;
  const s = formatDisplayTime(startTime);
  if (!endTime) return s;
  const e = formatDisplayTime(endTime);
  return `${s} – ${e}`;
}

const US_STATE_CODES = new Set([
  "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
  "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
  "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
  "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
  "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
  "DC", "PR", "VI", "GU", "AS", "MP",
]);

const CANADIAN_PROVINCES = new Set([
  "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
]);

const AUSTRALIAN_STATES = new Set([
  "NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT",
]);

const US_STATE_NAMES: Record<string, string> = {
  alabama: "AL", alaska: "AK", arizona: "AZ", arkansas: "AR", california: "CA",
  colorado: "CO", connecticut: "CT", delaware: "DE", florida: "FL", georgia: "GA",
  hawaii: "HI", idaho: "ID", illinois: "IL", indiana: "IN", iowa: "IA",
  kansas: "KS", kentucky: "KY", louisiana: "LA", maine: "ME", maryland: "MD",
  massachusetts: "MA", michigan: "MI", minnesota: "MN", mississippi: "MS", missouri: "MO",
  montana: "MT", nebraska: "NE", nevada: "NV", "new hampshire": "NH", "new jersey": "NJ",
  "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", ohio: "OH",
  oklahoma: "OK", oregon: "OR", pennsylvania: "PA", "rhode island": "RI", "south carolina": "SC",
  "south dakota": "SD", tennessee: "TN", texas: "TX", utah: "UT", vermont: "VT",
  virginia: "VA", washington: "WA", "west virginia": "WV", wisconsin: "WI", wyoming: "WY",
  "district of columbia": "DC", "puerto rico": "PR",
};

export function extractUSState(str: string): { state: string; remainingText: string } | null {
  if (!str) return null;
  const codeMatch = str.match(/\b([A-Z]{2})\b(?:\s+\d{5}(?:-\d{4})?)?/);
  if (codeMatch && US_STATE_CODES.has(codeMatch[1])) {
    const state = codeMatch[1];
    const remainingText = str.slice(0, codeMatch.index).trim();
    return { state, remainingText };
  }

  const lower = str.toLowerCase();
  for (const [name, code] of Object.entries(US_STATE_NAMES)) {
    const idx = lower.indexOf(name);
    if (idx !== -1) {
      const remainingText = str.slice(0, idx).trim();
      return { state: code, remainingText };
    }
  }

  return null;
}

export function isProvinceOrPostalOnly(str: string): boolean {
  const trimmed = str.trim();
  const caMatch = trimmed.match(/^([A-Z]{2})\b(?:\s+[A-Z\d]{3}\s*[A-Z\d]{3})?$/i);
  if (caMatch && CANADIAN_PROVINCES.has(caMatch[1].toUpperCase())) {
    return true;
  }
  const auMatch = trimmed.match(/^([A-Z]{2,3})\s+\d{4}$/i);
  if (auMatch && AUSTRALIAN_STATES.has(auMatch[1].toUpperCase())) {
    return true;
  }
  if (/^[A-Z0-9\s-]{3,10}$/i.test(trimmed) && /\d/.test(trimmed) && trimmed.length <= 10) {
    return true;
  }
  return false;
}

export function cleanInternationalCity(raw: string): string {
  let cleaned = raw.trim();
  cleaned = cleaned.replace(/^[A-Z]{1,2}-?\d{4,6}\s+/i, "");
  cleaned = cleaned.replace(/^\d{4,6}\s+/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$/i, "");
  for (const auState of AUSTRALIAN_STATES) {
    const reg = new RegExp(`\\s+${auState}\\s+\\d{4}$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  for (const caProv of CANADIAN_PROVINCES) {
    const reg = new RegExp(`\\s+${caProv}\\b.*$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  cleaned = cleaned.replace(/\s+[\d-]{4,10}$/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{2}$/, "");
  return cleaned.trim();
}

/**
 * Shortens formatted addresses to:
 * - Inside the US: "City, State" (e.g. "Chicago, IL", "Porter, IN")
 * - Outside the US: "City, Country" (e.g. "Paris, France", "London, United Kingdom", "Tokyo, Japan")
 */
export function formatShortAddress(address?: string | null, placeName?: string | null): string {
  if (!address) return "";
  const trimmed = address.trim();
  if (!trimmed) return "";

  const parts = trimmed.split(",").map((p) => p.trim()).filter(Boolean);
  if (parts.length === 0) return "";

  // If first part is the place name itself, omit it to avoid mistaking it for city/country
  if (placeName && parts.length > 1 && parts[0].toLowerCase() === placeName.toLowerCase()) {
    parts.shift();
  }

  if (parts.length === 1) return parts[0];

  const lastPart = parts[parts.length - 1];
  const upperLast = lastPart.toUpperCase();
  const isExplicitUS =
    upperLast === "USA" ||
    upperLast === "US" ||
    upperLast === "UNITED STATES" ||
    upperLast === "UNITED STATES OF AMERICA";

  const secondToLast = parts.length >= 2 ? parts[parts.length - 2] : "";
  const stateFromSecondToLast = extractUSState(secondToLast);
  const stateFromLast = !isExplicitUS ? extractUSState(lastPart) : null;

  if (isExplicitUS && stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    let city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    if (!city && stateFromSecondToLast.remainingText) {
      city = stateFromSecondToLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromLast) {
    const state = stateFromLast.state;
    let city = parts.length >= 2 ? parts[parts.length - 2] : stateFromLast.remainingText;
    if (!city && stateFromLast.remainingText) {
      city = stateFromLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    const city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    return city ? `${city}, ${state}` : state;
  }

  if (isExplicitUS) {
    const city = parts.length >= 2 ? parts[parts.length - 2] : parts[0];
    return `${city}, USA`;
  }

  // Outside the United States: City, Country
  const country = lastPart;
  let rawCity = parts.length >= 2 ? parts[parts.length - 2] : "";

  if (isProvinceOrPostalOnly(rawCity) && parts.length >= 3) {
    rawCity = parts[parts.length - 3];
  }

  let city = cleanInternationalCity(rawCity);
  if (!city) {
    city = rawCity;
  }

  return city ? `${city}, ${country}` : country;
}

export function groupLocationsByDay(locations: TripLocation[]): DayGroupedLocations[] {
  if (!locations.length) return [];

  const dayBuckets = new Map<
    number,
    {
      dayTitle?: string | null;
      dayDate?: string | null;
      dayWeather?: PlanDayWeather | null;
      items: TripLocation[];
    }
  >();
  let currentDay = 1;

  locations.forEach((loc) => {
    let day = loc.dayNumber ?? null;
    if (day == null) {
      day = currentDay;
    } else {
      currentDay = day;
    }

    if (!dayBuckets.has(day)) {
      dayBuckets.set(day, {
        dayTitle: loc.dayTitle || `Day ${day}`,
        dayDate: loc.dayDate,
        dayWeather: loc.dayWeather,
        items: [],
      });
    }

    const bucket = dayBuckets.get(day)!;
    if (!bucket.dayTitle && loc.dayTitle) bucket.dayTitle = loc.dayTitle;
    if (!bucket.dayDate && loc.dayDate) bucket.dayDate = loc.dayDate;
    if (!bucket.dayWeather && loc.dayWeather) bucket.dayWeather = loc.dayWeather;
    bucket.items.push(loc);

    if (loc.nights && loc.nights > 0 && loc.dayNumber == null) {
      currentDay += loc.nights;
    }
  });

  const result: DayGroupedLocations[] = [];
  const sortedDayKeys = Array.from(dayBuckets.keys()).sort((a, b) => a - b);

  for (const dayNum of sortedDayKeys) {
    const bucket = dayBuckets.get(dayNum)!;
    result.push({
      dayNumber: dayNum,
      dayTitle: bucket.dayTitle || `Day ${dayNum}`,
      dayDate: bucket.dayDate,
      dayWeather: bucket.dayWeather,
      locations: bucket.items,
      totalStops: bucket.items.length,
    });
  }

  return result;
}

export const groupLocationsByDayAndTime = groupLocationsByDay;

