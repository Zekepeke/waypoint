/**
 * The traveler's own edits to a generated itinerary: adding a place between two visits, moving visits around
 * (within a day or to another day), removing them, and changing their times.
 *
 * Times follow one rule everywhere: a visit placed somewhere starts a short walk/drive (GAP_MIN) after the one
 * before it, and anything after it that would now overlap is pushed later. Nothing is ever pulled earlier, so
 * a gap the traveler leaves (free time, a long lunch) stays theirs. Days end at 23:59; a visit pushed past that
 * is squeezed in at the end and the edit reports it (`overran`) so the page can say so.
 */

import type { SwapSuggestion, TripLocation } from "@/app/trip-planning/page";
import type { PlanDayEdit } from "@/lib/api";
import { formatTimeRange, type PlanDaySummary } from "@/lib/tripAdapter";

export const GAP_MIN = 15;
const DAY_START_MIN = 6 * 60;
const DAY_END_MIN = 23 * 60 + 59;
const DEFAULT_START_MIN = 9 * 60;
const MEAL_MIN = 60;
const VISIT_MIN = 90;

export interface EditResult {
  locations: TripLocation[];
  /** A visit had to be squeezed in before midnight. */
  overran: boolean;
}

export function toMinutes(time?: string | null): number | null {
  const match = /^(\d{1,2}):(\d{2})/.exec(time ?? "");
  if (!match) return null;
  const minutes = Number(match[1]) * 60 + Number(match[2]);
  return Number.isFinite(minutes) ? minutes : null;
}

export function toClock(minutes: number): string {
  const m = Math.max(0, Math.min(DAY_END_MIN, Math.round(minutes)));
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** How long the visit lasts: its own times, else an hour for a meal and an hour and a half for anything else. */
export function visitMinutes(loc: TripLocation): number {
  const start = toMinutes(loc.startTime);
  const end = toMinutes(loc.endTime);
  if (start != null && end != null && end > start) return end - start;
  return loc.isMeal ? MEAL_MIN : VISIT_MIN;
}

/** The visit at new times, with every field that shows them kept in step. */
export function withTimes(loc: TripLocation, startMin: number, endMin: number): TripLocation {
  const startTime = toClock(startMin);
  const endTime = toClock(endMin);
  return { ...loc, startTime, endTime, timeWindow: formatTimeRange(startTime, endTime), status: `${startTime} - ${endTime}` };
}

function onDay(loc: TripLocation, day: PlanDaySummary): TripLocation {
  return {
    ...loc,
    dayNumber: day.dayNumber,
    dayTitle: day.dayTitle,
    dayDate: day.dayDate,
    planDate: day.planDate || loc.planDate,
    dayWeather: day.dayWeather ?? loc.dayWeather,
    // Its hourly forecast was for the old day and time.
    weather: loc.dayNumber === day.dayNumber && loc.startTime ? loc.weather : null,
  };
}

/** The plan's days, or (for a trip without a stored plan) the days its visits are on. */
export function planDays(days: PlanDaySummary[], locations: TripLocation[]): PlanDaySummary[] {
  if (days.length > 0) return days;
  const seen = new Map<number, PlanDaySummary>();
  for (const loc of locations) {
    const n = loc.dayNumber ?? 1;
    if (!seen.has(n)) {
      seen.set(n, { dayNumber: n, planDate: loc.planDate ?? "", dayTitle: loc.dayTitle ?? `Day ${n}`, dayDate: loc.dayDate ?? "", dayWeather: loc.dayWeather });
    }
  }
  return Array.from(seen.values()).sort((a, b) => a.dayNumber - b.dayNumber);
}

export function visitsOn(locations: TripLocation[], dayNumber: number): TripLocation[] {
  return locations.filter((loc) => (loc.dayNumber ?? 1) === dayNumber);
}

/** Push each visit later where it would overlap the one before it; never pull one earlier. */
function settle(visits: TripLocation[]): { visits: TripLocation[]; overran: boolean } {
  let overran = false;
  let prevStart = -1;
  let prevEnd: number | null = null;
  const settled = visits.map((loc) => {
    const duration = visitMinutes(loc);
    let start = toMinutes(loc.startTime) ?? (prevEnd != null ? prevEnd + GAP_MIN : DEFAULT_START_MIN);
    if (prevEnd != null && start < prevEnd) start = prevEnd + GAP_MIN;
    let end = start + duration;
    if (end > DAY_END_MIN) {
      overran = true;
      start = Math.max(prevStart, Math.min(start, DAY_END_MIN - GAP_MIN));
      end = DAY_END_MIN;
    }
    prevStart = start;
    prevEnd = end;
    return withTimes(loc, start, end);
  });
  return { visits: settled, overran };
}

/** The whole itinerary again, day by day, with `dayNumber`'s visits replaced. */
function rebuild(locations: TripLocation[], days: PlanDaySummary[], dayNumber: number, visits: TripLocation[]): TripLocation[] {
  const known = new Set(days.map((d) => d.dayNumber));
  return [
    ...days.flatMap((d) => (d.dayNumber === dayNumber ? visits : visitsOn(locations, d.dayNumber))),
    ...locations.filter((loc) => !known.has(loc.dayNumber ?? 1)),
  ];
}

/**
 * Put `visit` on day `dayNumber` at position `index` among that day's visits (0 = first; past the end = last).
 * It starts GAP_MIN after the visit before it (or ends GAP_MIN before the first one, when it goes first), and
 * the visits after it move later if they'd overlap. A visit already in the itinerary is moved, not copied.
 */
export function insertVisit(
  locations: TripLocation[],
  days: PlanDaySummary[],
  dayNumber: number,
  index: number,
  visit: TripLocation
): EditResult {
  const all = planDays(days, locations);
  const day = all.find((d) => d.dayNumber === dayNumber);
  if (!day) return { locations, overran: false };
  const without = locations.filter((loc) => loc.id !== visit.id);
  const visits = visitsOn(without, dayNumber);
  const at = Math.max(0, Math.min(index, visits.length));
  const duration = visitMinutes(visit);
  const prevEnd = at > 0 ? toMinutes(visits[at - 1].endTime) : null;
  const nextStart = at < visits.length ? toMinutes(visits[at].startTime) : null;
  const start =
    prevEnd != null
      ? prevEnd + GAP_MIN
      : nextStart != null
        ? Math.max(DAY_START_MIN, nextStart - GAP_MIN - duration)
        : DEFAULT_START_MIN;
  visits.splice(at, 0, withTimes(onDay(visit, day), start, start + duration));
  const settled = settle(visits);
  return { locations: rebuild(without, all, dayNumber, settled.visits), overran: settled.overran };
}

export function removeVisit(locations: TripLocation[], id: string): TripLocation[] {
  return locations.filter((loc) => loc.id !== id);
}

/** Swap one visit for another place in the same time slot. */
export function replaceVisit(locations: TripLocation[], id: string, replacement: TripLocation): TripLocation[] {
  return locations.map((loc) => {
    if (loc.id !== id) return loc;
    const start = toMinutes(loc.startTime);
    const end = toMinutes(loc.endTime);
    const placed: TripLocation = {
      ...replacement,
      dayNumber: loc.dayNumber,
      dayTitle: loc.dayTitle,
      dayDate: loc.dayDate,
      planDate: loc.planDate,
      dayWeather: loc.dayWeather,
      weather: loc.weather,
      nights: loc.nights,
    };
    return start != null && end != null ? withTimes(placed, start, end) : placed;
  });
}

/**
 * Give a visit new times chosen by the traveler. It moves to wherever those times fall in its day, and later
 * visits are pushed back if they'd overlap it.
 */
export function retimeVisit(
  locations: TripLocation[],
  days: PlanDaySummary[],
  id: string,
  startTime: string,
  endTime: string
): EditResult {
  const target = locations.find((loc) => loc.id === id);
  const start = toMinutes(startTime);
  const end = toMinutes(endTime);
  if (!target || start == null || end == null || end <= start) return { locations, overran: false };
  const dayNumber = target.dayNumber ?? 1;
  const visits = visitsOn(locations, dayNumber)
    .map((loc) => (loc.id === id ? withTimes(loc, start, end) : loc))
    .map((loc, i) => ({ loc, i, start: toMinutes(loc.startTime) ?? Number.MAX_SAFE_INTEGER }))
    // The retimed visit goes before any other starting at the same minute, so it keeps the time asked for.
    .sort((a, b) => a.start - b.start || Number(b.loc.id === id) - Number(a.loc.id === id) || a.i - b.i)
    .map(({ loc }) => loc);
  const settled = settle(visits);
  return { locations: rebuild(locations, planDays(days, locations), dayNumber, settled.visits), overran: settled.overran };
}

/** A suggested place as a visit in the itinerary (its times and day are set when it's placed). */
export function visitFromSuggestion(suggestion: SwapSuggestion): TripLocation {
  const placeId = suggestion.placeId || suggestion.place_id || null;
  const lat = suggestion.latitude ?? suggestion.geometry?.location.lat ?? null;
  const lng = suggestion.longitude ?? suggestion.geometry?.location.lng ?? null;
  const category = suggestion.category ?? null;
  return {
    id: `loc-${placeId ?? suggestion.id}`,
    placeId,
    place_id: placeId,
    name: suggestion.name,
    formattedAddress: suggestion.formattedAddress || suggestion.formatted_address,
    formatted_address: suggestion.formatted_address || suggestion.formattedAddress,
    latitude: lat,
    longitude: lng,
    geometry: suggestion.geometry ?? (lat != null && lng != null ? { location: { lat, lng } } : null),
    imageUrl: suggestion.imageUrl,
    description: suggestion.description,
    type: category ? category.charAt(0).toUpperCase() + category.slice(1).replace(/_/g, " ") : "Attraction",
    types: suggestion.types,
    rating: suggestion.rating,
    userRatingsTotal: suggestion.userRatingsTotal,
    suggestions: [],
    category,
    isMeal: suggestion.isMeal,
    score: suggestion.score,
    reasons: suggestion.reasons,
    summary: suggestion.summary,
    about: suggestion.about,
    address: suggestion.address,
    website: suggestion.website,
    phone: suggestion.phone,
    openingHours: suggestion.openingHours,
    wikipediaUrl: suggestion.wikipediaUrl,
    estimatedCostUsd: suggestion.estimatedCostUsd,
    costNote: suggestion.costNote,
    imageCredit: suggestion.imageCredit,
    imageCreditUrl: suggestion.imageCreditUrl,
    photoChecked: suggestion.photoChecked,
  };
}

/** A visit taken out of the plan, offered again as a suggestion (as the server does once the edit is saved). */
export function suggestionFromVisit(loc: TripLocation): SwapSuggestion | null {
  const placeId = loc.placeId || loc.place_id;
  if (!placeId) return null;
  return {
    id: `swap-sug-${placeId}`, // as tripAdapter names suggestions
    placeId,
    place_id: placeId,
    name: loc.name,
    formattedAddress: loc.formattedAddress,
    formatted_address: loc.formatted_address,
    latitude: loc.latitude,
    longitude: loc.longitude,
    geometry: loc.geometry,
    imageUrl: loc.imageUrl,
    description: loc.description,
    matchLabel: loc.type,
    rating: loc.rating,
    userRatingsTotal: loc.userRatingsTotal,
    types: loc.types,
    category: loc.category,
    isMeal: loc.isMeal,
    score: loc.score,
    reasons: loc.reasons,
    summary: loc.summary,
    about: loc.about,
    address: loc.address,
    website: loc.website,
    phone: loc.phone,
    openingHours: loc.openingHours,
    wikipediaUrl: loc.wikipediaUrl,
    estimatedCostUsd: loc.estimatedCostUsd,
    costNote: loc.costNote,
    imageCredit: loc.imageCredit,
    imageCreditUrl: loc.imageCreditUrl,
    photoChecked: loc.photoChecked,
  };
}

function coords(p: { latitude?: number | null; longitude?: number | null; geometry?: { location: { lat: number; lng: number } } | null }) {
  if (p.geometry?.location) return p.geometry.location;
  return p.latitude != null && p.longitude != null ? { lat: p.latitude, lng: p.longitude } : null;
}

function km(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const h =
    Math.sin(rad(b.lat - a.lat) / 2) ** 2 +
    Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lng - a.lng) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/** Whether the itinerary already has this place. */
export function isPlanned(locations: TripLocation[], place: { placeId?: string | null; place_id?: string | null; name: string }): boolean {
  const id = place.placeId || place.place_id;
  const name = place.name.toLowerCase();
  return locations.some((loc) => (id && (loc.placeId || loc.place_id) === id) || loc.name.toLowerCase() === name);
}

/**
 * Places to offer for a slot: the trip's suggestions not already planned, nearest to the visits on either side
 * of the slot first (so a stop slots in without a detour), the planner's score breaking ties.
 */
export function suggestionsForSlot(
  pool: SwapSuggestion[],
  locations: TripLocation[],
  neighbors: TripLocation[]
): (SwapSuggestion & { distanceKm: number | null })[] {
  const anchors = neighbors.map(coords).filter((c): c is { lat: number; lng: number } => c != null);
  return pool
    .filter((s) => !isPlanned(locations, s))
    .map((s) => {
      const here = coords(s);
      const distanceKm = here && anchors.length ? Math.min(...anchors.map((a) => km(a, here))) : null;
      return { ...s, distanceKm };
    })
    .sort((a, b) => (a.distanceKm ?? 1e9) - (b.distanceKm ?? 1e9) || (b.score ?? 0) - (a.score ?? 0));
}

/** "0.4 mi", "12 mi": distances in the itinerary read in miles, like the rest of the planning page. */
export function milesLabel(distanceKm: number): string {
  const miles = distanceKm * 0.621371;
  return miles < 0.1 ? "next door" : `${miles < 10 ? miles.toFixed(1) : Math.round(miles)} mi`;
}

/** The planned visits nearest a place, closest first: what it would sit next to if added. */
export function nearestVisits(
  locations: TripLocation[],
  place: { latitude?: number | null; longitude?: number | null; geometry?: { location: { lat: number; lng: number } } | null },
  limit = 3
): { visit: TripLocation; distanceKm: number }[] {
  const here = coords(place);
  if (!here) return [];
  return locations
    .map((visit) => {
      const there = coords(visit);
      return there ? { visit, distanceKm: km(here, there) } : null;
    })
    .filter((entry): entry is { visit: TripLocation; distanceKm: number } => entry != null)
    .sort((a, b) => a.distanceKm - b.distanceKm)
    .slice(0, limit);
}

/** The day whose visits are nearest this place: where a place added without a slot goes. */
export function nearestDay(locations: TripLocation[], days: PlanDaySummary[], place: SwapSuggestion): number {
  const all = planDays(days, locations);
  const here = coords(place);
  let best = all[all.length - 1]?.dayNumber ?? 1;
  let bestKm = Infinity;
  if (!here) return best;
  for (const day of all) {
    for (const loc of visitsOn(locations, day.dayNumber)) {
      const there = coords(loc);
      if (there && km(here, there) < bestKm) {
        bestKm = km(here, there);
        best = day.dayNumber;
      }
    }
  }
  return best;
}

/** The itinerary as PUT /trips/{tripId}/plan/days takes it: every day, its visits in order. */
export function toPlanEdit(locations: TripLocation[], days: PlanDaySummary[]): PlanDayEdit[] {
  return days.map((day) => ({
    date: day.planDate,
    activities: visitsOn(locations, day.dayNumber)
      .filter((loc) => toMinutes(loc.startTime) != null && toMinutes(loc.endTime) != null)
      .map((loc) => ({
        placeId: loc.placeId || loc.place_id || null,
        name: loc.name,
        isMeal: Boolean(loc.isMeal),
        startTime: toClock(toMinutes(loc.startTime)!),
        endTime: toClock(toMinutes(loc.endTime)!),
      })),
  }));
}
