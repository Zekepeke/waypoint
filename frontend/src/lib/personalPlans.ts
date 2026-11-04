import type { TripLocation } from "@/components/planning/types";
import { apiRequest } from "@/lib/api";

// A member's private plan for one trip day (Story 14), next to the group plan. It lives in its own API
// (backend/app/routers/personal_plans.py): no trip version, no live updates, and only the member can read it.

export interface PersonalVisit {
  placeId?: string | null;
  name: string;
  category: string;
  startTime: string;
  endTime: string;
  isMeal?: boolean;
  location?: { lat: number; lng: number } | null;
  imageUrl?: string | null;
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
  rating?: number | null;
  address?: string | null;
  /** On the trip's must-visit list (the group plan keeps it, and so does a copy of it). */
  mustVisit?: boolean;
}

export interface PersonalPlan {
  /** The day's date, YYYY-MM-DD. */
  dayId: string;
  /** The group day's stop when this plan was made, and now. */
  stopName: string;
  groupStopName: string;
  /** The group plan for this date changed (a regeneration moved the stops) since this plan was made. */
  stopChanged: boolean;
  activities: PersonalVisit[];
  updatedAt: string;
}

/** A place that can be added to a personal plan: one of the trip's own scored places, or the group day's visits. */
export interface PersonalCandidate {
  placeId: string;
  name: string;
  category: string;
  isMeal?: boolean;
  location?: { lat: number; lng: number } | null;
  imageUrl?: string | null;
  address?: string | null;
  rating?: number | null;
  summary?: string | null;
}

const base = (tripId: string) => `/trips/${encodeURIComponent(tripId)}/personal-plans`;

export async function fetchPersonalPlans(tripId: string): Promise<PersonalPlan[]> {
  return (await apiRequest<{ plans: PersonalPlan[] }>(base(tripId))).plans;
}

/** Start my plan for a day as a copy of the group's. */
export function createPersonalPlan(tripId: string, day: string): Promise<PersonalPlan> {
  return apiRequest<PersonalPlan>(`${base(tripId)}/${day}`, { method: "POST" });
}

/** Replace the visits of my plan; the server rebuilds each place from the trip's own data. */
export function savePersonalPlan(tripId: string, day: string, visits: PersonalVisit[]): Promise<PersonalPlan> {
  const activities = visits.map((v) => ({
    placeId: v.placeId ?? null,
    name: v.name,
    isMeal: Boolean(v.isMeal),
    startTime: v.startTime,
    endTime: v.endTime,
  }));
  return apiRequest<PersonalPlan>(`${base(tripId)}/${day}`, { method: "PUT", body: JSON.stringify({ activities }) });
}

/** Reset: delete my plan so the group plan shows again. */
export async function deletePersonalPlan(tripId: string, day: string): Promise<void> {
  await apiRequest<void>(`${base(tripId)}/${day}`, { method: "DELETE" });
}

/** The trip's scored places not yet in the plan (the same pool the group plan draws on), for the picker. */
export async function fetchPersonalCandidates(tripId: string): Promise<PersonalCandidate[]> {
  const res = await apiRequest<{ items: Array<PersonalCandidate & { types?: string[] }> }>(
    `/trips/${encodeURIComponent(tripId)}/recommendations?status=suggested&limit=500`,
  );
  return res.items.map((r) => ({
    placeId: r.placeId,
    name: r.name,
    category: r.category,
    location: r.location ?? null,
    imageUrl: r.imageUrl ?? null,
    address: r.address ?? null,
    rating: r.rating ?? null,
    summary: r.summary ?? null,
  }));
}

const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const toClock = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;

/**
 * Where a new visit goes: at the end of the day, an hour long, after the last visit (or from 09:00 on an empty
 * day). Null when the day has no room left, since a visit can't run past midnight.
 */
export function slotAtEnd(visits: PersonalVisit[], minutes = 60): { startTime: string; endTime: string } | null {
  const last = visits.reduce((end, v) => Math.max(end, toMin(v.endTime)), -Infinity);
  const start = Math.max(540, Number.isFinite(last) ? last + 15 : 540);
  const end = Math.min(23 * 60 + 59, start + minutes);
  return end - start >= 15 ? { startTime: toClock(start), endTime: toClock(end) } : null;
}

export function visitFromCandidate(c: PersonalCandidate, slot: { startTime: string; endTime: string }): PersonalVisit {
  return {
    placeId: c.placeId,
    name: c.name,
    category: c.category,
    isMeal: c.isMeal,
    location: c.location ?? null,
    imageUrl: c.imageUrl ?? null,
    rating: c.rating ?? null,
    address: c.address ?? null,
    ...slot,
  };
}

/** The group day's visits as places that can go back into my plan. */
export function candidatesFromLocations(locations: TripLocation[]): PersonalCandidate[] {
  return locations
    .filter((l) => Boolean(l.placeId || l.place_id))
    .map((l) => ({
      placeId: (l.placeId || l.place_id) as string,
      name: l.name,
      category: l.category || l.type || "place",
      isMeal: l.isMeal,
      location: l.latitude != null && l.longitude != null ? { lat: l.latitude, lng: l.longitude } : null,
      imageUrl: l.imageUrl ?? null,
      address: l.address ?? l.formattedAddress ?? null,
      rating: l.rating ?? null,
      summary: l.summary ?? null,
    }));
}

/**
 * The map's stops with each day that shows My plan swapped, in place, for the member's own visits (the group's stay
 * for every other day). In place, because a pin's number is its place in this list: the numbers on the cards follow.
 * The ids start with "personal-" so the page can tell them from group stops.
 */
export function withPersonalStops(
  locations: TripLocation[],
  days: Array<{ dayNumber: number; planDate: string }>,
  mineByDay: Record<string, PersonalVisit[]>,
): TripLocation[] {
  const mine = days.filter((d) => mineByDay[d.planDate]);
  if (mine.length === 0) return locations;
  const byNumber = new Map(mine.map((d) => [d.dayNumber, d]));
  const personal = (d: { dayNumber: number; planDate: string }): TripLocation[] =>
    mineByDay[d.planDate].map((v, i) => ({
      id: `personal-${d.planDate}-${i}`,
      placeId: v.placeId ?? null,
      name: v.name,
      category: v.category,
      latitude: v.location?.lat ?? null,
      longitude: v.location?.lng ?? null,
      imageUrl: v.imageUrl ?? null,
      dayNumber: d.dayNumber,
      planDate: d.planDate,
      startTime: v.startTime,
      endTime: v.endTime,
    }));
  const placed = new Set<number>();
  const out: TripLocation[] = [];
  for (const loc of locations) {
    const day = byNumber.get(loc.dayNumber ?? 1);
    if (!day) out.push(loc);
    else if (!placed.has(day.dayNumber)) {
      placed.add(day.dayNumber);
      out.push(...personal(day));
    }
  }
  for (const day of mine) if (!placed.has(day.dayNumber)) out.push(...personal(day)); // a day with no group stops
  return out;
}

/** The number of the first stop of my plan for a day on the map (and so on its cards): its place in the map's list. */
export function firstPinNumber(mapLocations: TripLocation[], planDate: string | null): number {
  const at = planDate ? mapLocations.findIndex((l) => l.id === `personal-${planDate}-0`) : -1;
  return at < 0 ? 1 : at + 1;
}
