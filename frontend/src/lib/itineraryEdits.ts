/**
 * The traveler's own edits to a generated itinerary: adding a place between two visits, moving visits around
 * (within a day or to another day), removing them, and changing their times.
 *
 * Times follow one rule everywhere: a visit placed somewhere starts a short walk/drive (GAP_MIN) after the one
 * before it, and anything after it that would now overlap is pushed later. Nothing is ever pulled earlier, so
 * a gap the traveler leaves (free time, a long lunch) stays theirs. Days end at 23:59; a visit pushed past that
 * is squeezed in at the end and the edit reports it (`overran`) so the page can say so.
 *
 * Pinned stops (an event at a fixed time) never move: no edit retimes, moves, swaps or removes one (removing its
 * pinned item does, on the server), and a visit that would overlap one is pushed past it instead.
 */

import type { SwapSuggestion, TripLocation } from "@/app/trip-planning/page";
import type { PlanDayEdit } from "@/lib/api";
import { formatTimeRange, type PlanDaySummary } from "@/lib/tripAdapter";
import { hiddenDayLabel } from "@/lib/hiddenDates";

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

/** A pinned stop: an event at a fixed time, which keeps its day and times. */
export function isPinned(loc: Pick<TripLocation, "source" | "pinnedId">): boolean {
  return loc.source === "pinned" || Boolean(loc.pinnedId);
}

/**
 * Push each visit later where it would overlap the one before it; never pull one earlier. Pinned stops stay exactly
 * where they are, and a visit that would overlap one goes after it; the day comes back in time order.
 */
function settle(visits: TripLocation[]): { visits: TripLocation[]; overran: boolean } {
  let overran = false;
  let prevStart = -1;
  let prevEnd: number | null = null;
  const fixed = visits
    .filter(isPinned)
    .map((loc) => [toMinutes(loc.startTime) ?? 0, toMinutes(loc.endTime) ?? 0] as const);
  const settled = visits.map((loc) => {
    if (isPinned(loc)) {
      const end = toMinutes(loc.endTime);
      if (end != null) prevEnd = Math.max(prevEnd ?? end, end);
      return loc;
    }
    const duration = visitMinutes(loc);
    let start = toMinutes(loc.startTime) ?? (prevEnd != null ? prevEnd + GAP_MIN : DEFAULT_START_MIN);
    if (prevEnd != null && start < prevEnd) start = prevEnd + GAP_MIN;
    for (let clash = fixed.find(([s, e]) => start < e && start + duration > s); clash;
      clash = fixed.find(([s, e]) => start < e && start + duration > s)) {
      start = clash[1] + GAP_MIN;
    }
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
  if (fixed.length === 0) return { visits: settled, overran };
  const ordered = settled
    .map((loc, i) => ({ loc, i, start: toMinutes(loc.startTime) ?? Number.MAX_SAFE_INTEGER }))
    .sort((a, b) => a.start - b.start || a.i - b.i)
    .map(({ loc }) => loc);
  return { visits: ordered, overran };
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
  if (!day || isPinned(visit)) return { locations, overran: false };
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

/** Take a visit out of the itinerary. A pinned stop stays: it goes when its pinned item is removed. */
export function removeVisit(locations: TripLocation[], id: string): TripLocation[] {
  return locations.filter((loc) => loc.id !== id || isPinned(loc));
}

/** Swap one visit for another place in the same time slot. */
export function replaceVisit(locations: TripLocation[], id: string, replacement: TripLocation): TripLocation[] {
  return locations.map((loc) => {
    if (loc.id !== id || isPinned(loc)) return loc;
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
 * Give a visit new times chosen by the traveler, and optionally move it to `targetDayNumber`.
 * It moves to wherever those times fall in the target day, and later visits on that day are pushed back if they'd overlap it.
 */
export function retimeVisit(
  locations: TripLocation[],
  days: PlanDaySummary[],
  id: string,
  startTime: string,
  endTime: string,
  targetDayNumber?: number
): EditResult {
  const target = locations.find((loc) => loc.id === id);
  const start = toMinutes(startTime);
  const end = toMinutes(endTime);
  if (!target || isPinned(target) || start == null || end == null || end <= start) return { locations, overran: false };
  const allDays = planDays(days, locations);
  const fromDayNumber = target.dayNumber ?? 1;
  const toDayNumber = targetDayNumber ?? fromDayNumber;
  const toDay = allDays.find((d) => d.dayNumber === toDayNumber);
  if (!toDay) return { locations, overran: false };

  const withoutTarget = locations.filter((loc) => loc.id !== id);
  const updatedTarget = withTimes(onDay(target, toDay), start, end);
  const targetDayVisits = [...visitsOn(withoutTarget, toDayNumber), updatedTarget]
    .map((loc, i) => ({ loc, i, start: toMinutes(loc.startTime) ?? Number.MAX_SAFE_INTEGER }))
    // The edited visit goes before any other starting at the same minute, so it keeps the time asked for.
    .sort((a, b) => a.start - b.start || Number(b.loc.id === id) - Number(a.loc.id === id) || a.i - b.i)
    .map(({ loc }) => loc);
  const settled = settle(targetDayVisits);
  return { locations: rebuild(withoutTarget, allDays, toDayNumber, settled.visits), overran: settled.overran };
}

export const rescheduleVisit = retimeVisit;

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
    hoursSource: suggestion.hoursSource,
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
    hoursSource: loc.hoursSource,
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
        placeId: isPinned(loc) ? null : loc.placeId || loc.place_id || null,
        pinnedId: loc.pinnedId ?? null,
        name: loc.name,
        isMeal: Boolean(loc.isMeal),
        startTime: toClock(toMinutes(loc.startTime)!),
        endTime: toClock(toMinutes(loc.endTime)!),
      })),
  }));
}

// ─── Opening Hours Parsing & Schedule Validation ──────────────────────────────

export interface OpeningEndpoint {
  day: number; // 0 = Sunday .. 6 = Saturday
  hour: number;
  minute: number;
}

export interface OpeningPeriod {
  open: OpeningEndpoint;
  close?: OpeningEndpoint;
}

const OSM_DAYS: Record<string, number> = { Su: 0, Mo: 1, Tu: 2, We: 3, Th: 4, Fr: 5, Sa: 6 };
const OSM_ORDER = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const OSM_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const OSM_SUN: Record<string, number> = { sunrise: 6 * 60, sunset: 21 * 60, dawn: 6 * 60, dusk: 21 * 60 };
const WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

const SPAN_RE = /^(\d{1,2}:\d{2}|sunrise|sunset|dawn|dusk)\s*-\s*(\d{1,2}:\d{2}|sunrise|sunset|dawn|dusk)\+?$/;
const DAY_TOKEN_RE = /^(Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(Mo|Tu|We|Th|Fr|Sa|Su))?$/;
const RULE_PREFIX_RE = /^((?:(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH)(?:\s*-\s*(?:Mo|Tu|We|Th|Fr|Sa|Su))?\s*,?\s*)+)(.*)$/;

function parseOsmTokenMinutes(token: string): number {
  if (token in OSM_SUN) return OSM_SUN[token];
  const [h, m] = token.split(":");
  return parseInt(h, 10) * 60 + parseInt(m, 10);
}

function parseOsmDays(selector: string): number[] | null {
  const days: number[] = [];
  for (const rawPart of selector.split(",")) {
    const part = rawPart.trim();
    if (!part || part === "PH" || part === "SH") continue;
    const match = DAY_TOKEN_RE.exec(part);
    if (!match) return null;
    const first = match[1];
    const last = match[2] || first;
    const i = OSM_ORDER.indexOf(first);
    const j = OSM_ORDER.indexOf(last);
    const span = i <= j ? OSM_ORDER.slice(i, j + 1) : [...OSM_ORDER.slice(i), ...OSM_ORDER.slice(0, j + 1)];
    for (const d of span) days.push(OSM_DAYS[d]);
  }
  return days;
}

function parseOsmSpans(text: string): [number, number][] | null {
  const spans: [number, number][] = [];
  for (const part of text.split(",")) {
    const match = SPAN_RE.exec(part.trim());
    if (!match) return null;
    const start = parseOsmTokenMinutes(match[1]);
    let end = parseOsmTokenMinutes(match[2]);
    if (end <= start) end += 24 * 60;
    spans.push([start, end]);
  }
  return spans;
}

function parseOsmRule(rawRule: string): [number[], [number, number][]] | null {
  let rule = rawRule.replace(/"[^"]*"/g, "").replace(/[–—]/g, "-").trim();
  if (!rule) return null;
  if (OSM_MONTHS.some((m) => rule.includes(m)) || /\bweek\b|\b\d{4}\b|easter/i.test(rule)) {
    return null;
  }
  const closed = /\b(off|closed)\b/i.test(rule);
  rule = rule.replace(/\b(off|closed|open)\b/gi, "").trim();
  const match = RULE_PREFIX_RE.exec(rule);
  let days: number[] | null;
  let times: string;
  if (match) {
    days = parseOsmDays(match[1].trim().replace(/,$/, ""));
    times = match[2].trim().replace(/^:\s*/, "");
  } else {
    days = [0, 1, 2, 3, 4, 5, 6];
    times = rule.replace(/^:\s*/, "");
  }
  if (days === null) return null;
  if (closed) return [days, []];
  if (!times) return [days, [[0, 24 * 60]]];
  const spans = parseOsmSpans(times);
  return spans !== null ? [days, spans] : null;
}

/**
 * Parses an OpenStreetMap `opening_hours` string into structured weekly opening periods (0 = Sunday).
 * Returns `null` if unknown/unparseable, `[]` if permanently closed ("off"), or periods.
 */
export function parseOpeningHours(value?: string | null): OpeningPeriod[] | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (trimmed === "24/7" || trimmed === "Mo-Su 00:00-24:00" || trimmed === "00:00-24:00") {
    return [{ open: { day: 0, hour: 0, minute: 0 } }];
  }
  const week = new Map<number, [number, number][]>();
  let understood = false;
  for (const raw of trimmed.split(/;|\|\|/)) {
    const parsed = parseOsmRule(raw);
    if (!parsed) continue;
    understood = true;
    const [days, spans] = parsed;
    for (const day of days) {
      week.set(day, [...spans]);
    }
  }
  if (!understood) return null;
  const all24 = [0, 1, 2, 3, 4, 5, 6].every((d) => {
    const sp = week.get(d);
    return sp && sp.length === 1 && sp[0][0] === 0 && sp[0][1] === 24 * 60;
  });
  if (all24) return [{ open: { day: 0, hour: 0, minute: 0 } }];

  const periods: OpeningPeriod[] = [];
  const sortedDays = Array.from(week.keys()).sort((a, b) => a - b);
  for (const day of sortedDays) {
    const spans = week.get(day) ?? [];
    for (const [start, end] of spans) {
      const closeDay = (day + Math.floor(end / (24 * 60))) % 7;
      const endInDay = end % (24 * 60);
      periods.push({
        open: { day, hour: Math.floor(start / 60), minute: start % 60 },
        close: { day: closeDay, hour: Math.floor(endInDay / 60), minute: endInDay % 60 },
      });
    }
  }
  return periods;
}

const MINUTES_PER_DAY = 24 * 60;

/**
 * Whether a place with `periods` is open for the entire `[startMin, endMin]` on `weekday` (0 = Sunday).
 * Checks periods that open on `weekday` (or 24/7), so a previous night's post-midnight closing tail (e.g. 00:00-02:00)
 * does not falsely allow scheduling a morning visit at 1:00 AM before the place opens for the day.
 */
export function isOpenFor(
  periods: OpeningPeriod[] | null,
  weekday: number,
  startMin: number,
  endMin: number
): boolean {
  if (!periods) return true;
  if (periods.length === 0) return false;
  for (const period of periods) {
    const opened = period.open;
    if (!opened) continue;
    const closed = period.close;
    if (!closed) return true; // open 24 hours
    if (opened.day !== weekday) continue;
    const o = opened.hour * 60 + opened.minute;
    let c = closed.hour * 60 + closed.minute;
    if (closed.day !== weekday || c <= o) {
      c += MINUTES_PER_DAY;
    }
    if (o <= startMin && endMin <= c) return true;
  }
  return false;
}

/**
 * Standard operating hours by category when OpenStreetMap does not list explicit `opening_hours`
 * (or when a place is tagged 24/7 for meals/daytime stops).
 */
export function getDefaultOperatingHours(visit: TripLocation): {
  openMin: number;
  closeMin: number;
  kindLabel: string;
  windowLabel: string;
} {
  const cat = (visit.category ?? "").toLowerCase();
  const types = (visit.types ?? []).map((t) => t.toLowerCase());

  if (
    cat === "cafe" ||
    types.some((t) => t === "cafe" || t === "bakery" || t === "breakfast_restaurant" || t === "brunch_restaurant")
  ) {
    return {
      openMin: 6 * 60 + 30,
      closeMin: 21 * 60,
      kindLabel: "cafe",
      windowLabel: "6:30 AM – 9:00 PM",
    };
  }
  if (
    visit.isMeal ||
    cat === "restaurant" ||
    cat === "meal" ||
    types.some((t) => t.includes("restaurant"))
  ) {
    return {
      openMin: 7 * 60,
      closeMin: 22 * 60 + 30,
      kindLabel: "restaurant",
      windowLabel: "7:00 AM – 10:30 PM",
    };
  }
  if (cat === "museum" || cat === "art" || cat === "family" || cat === "worship") {
    return {
      openMin: 8 * 60,
      closeMin: 20 * 60,
      kindLabel: cat === "worship" ? "place of worship" : cat,
      windowLabel: "8:00 AM – 8:00 PM",
    };
  }
  if (cat === "shopping" || cat === "market" || cat === "spa") {
    return {
      openMin: 8 * 60,
      closeMin: 21 * 60,
      kindLabel: cat,
      windowLabel: "8:00 AM – 9:00 PM",
    };
  }
  if (cat === "performing_arts" || cat === "entertainment") {
    return {
      openMin: 9 * 60,
      closeMin: 23 * 60,
      kindLabel: cat.replace(/_/g, " "),
      windowLabel: "9:00 AM – 11:00 PM",
    };
  }
  if (cat === "nightlife") {
    return {
      openMin: 12 * 60,
      closeMin: 23 * 60 + 59,
      kindLabel: "nightlife venue",
      windowLabel: "12:00 PM – 11:59 PM",
    };
  }
  return {
    openMin: 6 * 60,
    closeMin: 22 * 60,
    kindLabel: "location",
    windowLabel: "6:00 AM – 10:00 PM",
  };
}

function formatOpenWindowsOnWeekday(periods: OpeningPeriod[], weekday: number): string | null {
  const windows: string[] = [];
  for (const period of periods) {
    if (!period.close) return "24 hours";
    if (period.open.day === weekday) {
      const startClock = `${String(period.open.hour).padStart(2, "0")}:${String(period.open.minute).padStart(2, "0")}`;
      const endClock =
        period.close.day !== weekday && period.close.hour === 0 && period.close.minute === 0
          ? "23:59"
          : `${String(period.close.hour).padStart(2, "0")}:${String(period.close.minute).padStart(2, "0")}`;
      windows.push(formatTimeRange(startClock, endClock));
    }
  }
  return windows.length > 0 ? windows.join(", ") : null;
}

function resolveWeekdayForDay(
  dayNumber: number,
  days: PlanDaySummary[],
  tripStartDate?: string | null,
  fallbackPlanDate?: string | null
): { weekday: number; weekdayName: string } | null {
  const dayObj = days.find((d) => d.dayNumber === dayNumber);
  const isoStr = dayObj?.planDate || fallbackPlanDate;
  if (isoStr && /^\d{4}-\d{2}-\d{2}/.test(isoStr)) {
    const d = new Date(`${isoStr.slice(0, 10)}T12:00:00`);
    if (!isNaN(d.getTime())) {
      const w = d.getDay();
      return { weekday: w, weekdayName: WEEKDAY_NAMES[w] };
    }
  }
  if (tripStartDate) {
    const base = new Date(tripStartDate.includes("T") ? tripStartDate : `${tripStartDate}T12:00:00`);
    if (!isNaN(base.getTime())) {
      const d = new Date(base);
      d.setDate(d.getDate() + (dayNumber - 1));
      const w = d.getDay();
      return { weekday: w, weekdayName: WEEKDAY_NAMES[w] };
    }
  }
  return null;
}

export interface ScheduleValidationResult {
  error: string | null;
  warning: string | null;
}

/**
 * Validates that `visit` is scheduled for a valid time range and checks its opening hours.
 * - If `visit.openingHours` is available and the location is closed on that day/time, returns an `error` (rejecting the edit).
 * - If `visit.openingHours` is unknown/missing and the selected time falls outside default hours for its category,
 *   returns a `warning` (allowing the edit while warning the user).
 */
export function validateVisitSchedule(
  visit: TripLocation,
  days: PlanDaySummary[],
  tripStartDate?: string | null
): ScheduleValidationResult {
  const startMin = toMinutes(visit.startTime);
  const endMin = toMinutes(visit.endTime);
  if (startMin == null || endMin == null || endMin <= startMin) {
    return {
      error: `Invalid time for ${visit.name}: the end time must be after the start time.`,
      warning: null,
    };
  }

  const dayNumber = visit.dayNumber ?? 1;
  const resolvedDay = resolveWeekdayForDay(dayNumber, days, tripStartDate, visit.planDate);
  const timeRangeStr = formatTimeRange(toClock(startMin), toClock(endMin));
  const defaultHours = getDefaultOperatingHours(visit);

  const periods = visit.openingHours ? parseOpeningHours(visit.openingHours) : null;
  if (periods !== null) {
    if (periods.length === 0) {
      return {
        error: `${visit.name} is currently marked as closed (${visit.openingHours}) and cannot be scheduled.`,
        warning: null,
      };
    }

    const is24Hours = periods.length === 1 && !periods[0].close;
    if (is24Hours) {
      return { error: null, warning: null };
    }

    if (resolvedDay) {
      const { weekday, weekdayName } = resolvedDay;
      if (!isOpenFor(periods, weekday, startMin, endMin)) {
        const openWindows = formatOpenWindowsOnWeekday(periods, weekday);
        if (!openWindows) {
          return {
            error: `${visit.name} is closed on ${weekdayName}s (Day ${dayNumber}). Hours: ${visit.openingHours}.`,
            warning: null,
          };
        }
        return {
          error: `${visit.name} is closed during ${timeRangeStr} on ${weekdayName} (Day ${dayNumber}). Open ${openWindows}.`,
          warning: null,
        };
      }
      return { error: null, warning: null };
    }

    const openAnyDay = [0, 1, 2, 3, 4, 5, 6].some((w) => isOpenFor(periods, w, startMin, endMin));
    if (!openAnyDay) {
      return {
        error: `${visit.name} is closed during ${timeRangeStr} (Hours: ${visit.openingHours}).`,
        warning: null,
      };
    }
    return { error: null, warning: null };
  }

  // Opening hours are unknown: allow the change, but warn if outside typical category operating hours
  if (startMin < defaultHours.openMin || endMin > defaultHours.closeMin) {
    const onDayLabel = resolvedDay ? ` on ${resolvedDay.weekdayName} (Day ${dayNumber})` : ` on Day ${dayNumber}`;
    return {
      error: null,
      warning: `Opening hours for ${visit.name} are unknown — it may not be open during ${timeRangeStr}${onDayLabel} based on typical ${defaultHours.kindLabel} hours (${defaultHours.windowLabel}).`,
    };
  }

  return { error: null, warning: null };
}

/**
 * Checks all modified/added locations (and any existing locations whose day or time shifted as a result of the edit):
 * - Returns `error` if any location with known opening hours is closed on its day or time window.
 * - Returns `warning` if no error occurred, when other activities had to be shifted later due to a time conflict,
 *   or when a location with unknown opening hours is scheduled outside default hours.
 */
export function validateModifiedLocations(
  prevLocations: TripLocation[],
  nextLocations: TripLocation[],
  primaryIds: string[],
  days: PlanDaySummary[],
  tripStartDate?: string | null
): ScheduleValidationResult {
  const prevById = new Map(prevLocations.map((loc) => [loc.id, loc]));
  const warnings: string[] = [];

  // 1. Validate the primary modified/added visit(s) first
  for (const id of primaryIds) {
    const nextLoc = nextLocations.find((loc) => loc.id === id);
    if (!nextLoc) continue;
    const res = validateVisitSchedule(nextLoc, days, tripStartDate);
    if (res.error) return { error: res.error, warning: null };
    if (res.warning) warnings.push(res.warning);
  }

  // 2. Validate any other visits on the same day whose times were pushed by the edit
  const shiftedVisits: string[] = [];
  for (const nextLoc of nextLocations) {
    if (primaryIds.includes(nextLoc.id)) continue;
    const prevLoc = prevById.get(nextLoc.id);
    const changed =
      !prevLoc ||
      prevLoc.dayNumber !== nextLoc.dayNumber ||
      prevLoc.startTime !== nextLoc.startTime ||
      prevLoc.endTime !== nextLoc.endTime;
    if (changed) {
      if (
        prevLoc &&
        prevLoc.dayNumber === nextLoc.dayNumber &&
        (prevLoc.startTime !== nextLoc.startTime || prevLoc.endTime !== nextLoc.endTime)
      ) {
        const nextWindow =
          nextLoc.timeWindow ||
          (nextLoc.startTime && nextLoc.endTime
            ? formatTimeRange(nextLoc.startTime, nextLoc.endTime)
            : nextLoc.startTime);
        shiftedVisits.push(nextWindow ? `${nextLoc.name} (${nextWindow})` : nextLoc.name);
      }
      const res = validateVisitSchedule(nextLoc, days, tripStartDate);
      if (res.error) {
        return {
          error: `This change would push ${nextLoc.name} into closed hours: ${res.error}`,
          warning: null,
        };
      }
      if (res.warning) {
        warnings.push(res.warning);
      }
    }
  }

  if (shiftedVisits.length > 0) {
    const shiftedMsg =
      shiftedVisits.length === 1
        ? `Time conflict: ${shiftedVisits[0]} was shifted later to fit your updated schedule.`
        : `Time conflict: ${shiftedVisits.join(", ")} were shifted later to fit your updated schedule.`;
    warnings.unshift(shiftedMsg);
  }

  return { error: null, warning: warnings.length > 0 ? warnings.join(" ") : null };
}

/** Add `offsetDays` to a `YYYY-MM-DD` string in UTC. */
function addDaysToIso(isoDate: string, offsetDays: number): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return null;
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + offsetDays));
  if (isNaN(dt.getTime())) return null;
  return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(
    dt.getUTCDate()
  ).padStart(2, "0")}`;
}

/** Format an ISO `YYYY-MM-DD` string into a human-readable date label (e.g., `"Oct 12, 2026"`). */
export function formatIsoDateDisplay(isoDate?: string | null): string {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate.slice(0, 10))) return isoDate || "";
  const hidden = hiddenDayLabel(isoDate);
  if (hidden) return hidden;
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  if (isNaN(dt.getTime())) return isoDate;
  return dt.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/** Resolve the `YYYY-MM-DD` ISO date for a given `dayNumber` in the trip plan. */
export function resolveIsoDateForDay(
  dayNumber: number,
  days: PlanDaySummary[],
  tripStartDate?: string | null,
  fallbackPlanDate?: string | null
): string | null {
  const dayObj = days.find((d) => d.dayNumber === dayNumber);
  if (dayObj?.planDate && /^\d{4}-\d{2}-\d{2}$/.test(dayObj.planDate.slice(0, 10))) {
    return dayObj.planDate.slice(0, 10);
  }
  if (fallbackPlanDate && /^\d{4}-\d{2}-\d{2}$/.test(fallbackPlanDate.slice(0, 10))) {
    return fallbackPlanDate.slice(0, 10);
  }
  if (tripStartDate && /^\d{4}-\d{2}-\d{2}$/.test(tripStartDate.slice(0, 10))) {
    return addDaysToIso(tripStartDate.slice(0, 10), Math.max(0, dayNumber - 1));
  }
  return null;
}

export interface ActivityDateValidationResult {
  valid: boolean;
  dayNumber: number | null;
  isoDate: string | null;
  error: string | null;
}

/**
 * Validates whether a user-selected `targetDate` (`YYYY-MM-DD`) falls within the trip's planned date range
 * and maps it to the corresponding `dayNumber` (`1..N`).
 * If the chosen date is outside the trip plan, returns a descriptive warning/error message.
 */
export function validateActivityDateInTrip(
  targetDate: string,
  days: PlanDaySummary[],
  tripStartDate?: string | null,
  tripEndDate?: string | null,
  activityName?: string
): ActivityDateValidationResult {
  const trimmed = targetDate.trim().slice(0, 10);
  if (!trimmed || !/^\d{4}-\d{2}-\d{2}$/.test(trimmed) || isNaN(Date.parse(`${trimmed}T00:00:00Z`))) {
    return {
      valid: false,
      dayNumber: null,
      isoDate: null,
      error: `Please select a valid calendar date for ${activityName || "this activity"}.`,
    };
  }

  const sortedDays = [...days].sort((a, b) => a.dayNumber - b.dayNumber);
  const totalDays = Math.max(1, sortedDays.length);
  const minDate =
    (tripStartDate && /^\d{4}-\d{2}-\d{2}$/.test(tripStartDate.slice(0, 10))
      ? tripStartDate.slice(0, 10)
      : null) ||
    resolveIsoDateForDay(sortedDays[0]?.dayNumber ?? 1, sortedDays, tripStartDate);

  const maxDate =
    (tripEndDate && /^\d{4}-\d{2}-\d{2}$/.test(tripEndDate.slice(0, 10))
      ? tripEndDate.slice(0, 10)
      : null) ||
    (minDate ? addDaysToIso(minDate, totalDays - 1) : null) ||
    resolveIsoDateForDay(
      sortedDays[sortedDays.length - 1]?.dayNumber ?? totalDays,
      sortedDays,
      tripStartDate
    );

  // Check if any day in `days` explicitly matches `trimmed`
  const exactDay = sortedDays.find(
    (d) => d.planDate && d.planDate.slice(0, 10) === trimmed
  );
  if (exactDay && (!minDate || trimmed >= minDate) && (!maxDate || trimmed <= maxDate)) {
    return {
      valid: true,
      dayNumber: exactDay.dayNumber,
      isoDate: trimmed,
      error: null,
    };
  }

  if (minDate && maxDate) {
    if (trimmed < minDate || trimmed > maxDate) {
      const rangeLabel =
        minDate === maxDate
          ? formatIsoDateDisplay(minDate)
          : `${formatIsoDateDisplay(minDate)} – ${formatIsoDateDisplay(maxDate)}`;
      return {
        valid: false,
        dayNumber: null,
        isoDate: trimmed,
        error: `Cannot schedule ${activityName || "this activity"} on ${formatIsoDateDisplay(trimmed)}: that date is outside your trip plan (${rangeLabel}).`,
      };
    }

    const offsetDays = Math.round(
      (Date.parse(`${trimmed}T00:00:00Z`) - Date.parse(`${minDate}T00:00:00Z`)) / 86_400_000
    );
    const computedDayNum = offsetDays + 1;
    const matchedDay =
      sortedDays.find((d) => d.dayNumber === computedDayNum) ??
      sortedDays[Math.min(sortedDays.length - 1, Math.max(0, offsetDays))];

    if (!matchedDay || computedDayNum < 1 || computedDayNum > totalDays) {
      const rangeLabel =
        minDate === maxDate
          ? formatIsoDateDisplay(minDate)
          : `${formatIsoDateDisplay(minDate)} – ${formatIsoDateDisplay(maxDate)}`;
      return {
        valid: false,
        dayNumber: null,
        isoDate: trimmed,
        error: `Cannot schedule ${activityName || "this activity"} on ${formatIsoDateDisplay(trimmed)}: that date is outside your trip plan (${rangeLabel}).`,
      };
    }

    return {
      valid: true,
      dayNumber: matchedDay.dayNumber,
      isoDate: trimmed,
      error: null,
    };
  }

  return {
    valid: true,
    dayNumber: sortedDays[0]?.dayNumber ?? 1,
    isoDate: trimmed,
    error: null,
  };
}



