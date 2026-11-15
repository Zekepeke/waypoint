import type { TripLocation } from "@/components/planning/types";
import type { TripPlanResponse } from "@/lib/api";
import { getNormalizedCoords } from "@/lib/mapCache";

/** How a day's schedule gets from one stop to the next: on foot when it's close, else by car. */
export interface StopTravel {
  mode: "walk" | "drive";
  minutes: number;
}

const WALK_KM = 1.5; // the calendar's line: farther than this (by road) is a drive
const ROAD = 1.3; // roads wind: a straight line's distance times this

function km(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

const keyOf = (p: { placeId?: string | null; name: string }) => p.placeId || p.name;

/** The planner's own travel minutes between each pair of activities it scheduled one after the other. */
export function plannedTravelMinutes(plan: TripPlanResponse): Map<string, number> {
  const out = new Map<string, number>();
  for (const day of plan.days ?? []) {
    const acts = day.activities ?? [];
    for (let i = 1; i < acts.length; i++) {
      const min = acts[i].travelMinutesFromPrevious;
      if (min != null && min > 0) out.set(`${keyOf(acts[i - 1])}:::${keyOf(acts[i])}`, min);
    }
  }
  return out;
}

/**
 * Getting from `from` to `to`: walked when they're close, driven otherwise (as the calendar says), taking the
 * planner's minutes when it scheduled them back to back, else an estimate from the distance. Null when there's
 * nothing to go on (a stop without a location, and no planned minutes).
 */
export function travelBetween(from: TripLocation, to: TripLocation, planned?: Map<string, number>): StopTravel | null {
  const a = getNormalizedCoords(from);
  const b = getNormalizedCoords(to);
  const road = a && b ? km(a, b) * ROAD : null;
  const known = planned?.get(`${keyOf(from)}:::${keyOf(to)}`);
  if (road == null) return known != null ? { mode: known <= 15 ? "walk" : "drive", minutes: Math.round(known) } : null;
  const mode = road <= WALK_KM ? "walk" : "drive";
  if (road < 0.05) return null; // the same spot: nothing to travel
  const estimate = mode === "walk" ? Math.max(3, Math.round((road / 4.8) * 60)) : Math.max(5, Math.round((road / 35) * 60));
  return { mode, minutes: Math.round(known ?? estimate) };
}

/** "8 min walk", "1 hr 5 min drive". */
export function travelText(t: StopTravel): string {
  const h = Math.floor(t.minutes / 60);
  const m = t.minutes % 60;
  const time = h > 0 ? (m > 0 ? `${h} hr ${m} min` : `${h} hr`) : `${m} min`;
  return `${time} ${t.mode}`;
}
