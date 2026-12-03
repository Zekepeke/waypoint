import type { TripLocation } from "@/components/planning/types";
import { apiRequest, rememberTripVersion, type DayCompletion, type PlanDay, type TripStatus } from "@/lib/api";
import type { PersonalVisit } from "@/lib/personalPlans";

// Traveling mode (Sprint 3, Story 5; backend/app/routers/travel.py): the trip's current day, the activities checked
// off on it, and reviews of the places visited. Starting the trip and finishing a day change the trip's version, so
// they're in lib/api.ts beside its other versioned edits (startTrip, finishTravelDay).

/** "group": the trip's shared plan (everyone sees it checked off). "mine": the member's own plan of the day. */
export type CheckoffScope = "group" | "mine";

export interface Checkoff {
  scope: CheckoffScope;
  day: number;
  /** The activity, keyed as the planner keys its stops: see activityKey. */
  activityKey: string;
  name: string;
  checkedAt: string;
  checkedBy: string;
  checkedByUsername?: string | null;
}

export interface TravelState {
  status: TripStatus;
  currentDay: number | null;
  totalDays: number;
  completedDays: Record<string, DayCompletion>;
  checkoffs: Checkoff[];
  version: number;
}

const base = (tripId: string) => `/trips/${encodeURIComponent(tripId)}`;

/** An activity's key: the planner's stop id (lib/tripAdapter.ts: "loc-" and its place id, "pin-{id}" or
 * "act-{day}-{n}") without its "loc-". */
export function activityKey(stop: Pick<TripLocation, "id">): string {
  return stop.id.startsWith("loc-") ? stop.id.slice(4) : stop.id;
}

/** A place on the group's plan that members rate: keyed as the backend keys it (services/travel.py activity_key). */
export interface RatablePlace {
  key: string;
  name: string;
  /** The trip day it's first on (1 = the first). */
  day: number;
}

/**
 * Every place on the group's plan to rate at the end of the trip, in the order the trip visits them, each once (its
 * first day). Meals with no place of their own ("Lunch on the road") aren't a place to rate.
 */
export function ratablePlaces(days: PlanDay[], startDate: string): RatablePlace[] {
  const start = Date.parse(`${startDate.slice(0, 10)}T00:00:00Z`);
  const seen = new Set<string>();
  const out: RatablePlace[] = [];
  days.forEach((d, i) => {
    const at = Date.parse(`${d.date.slice(0, 10)}T00:00:00Z`);
    const day = Number.isFinite(at) && Number.isFinite(start) ? Math.round((at - start) / 86_400_000) + 1 : i + 1;
    (d.activities ?? []).forEach((a, index) => {
      if (!a.name?.trim() || (a.isMeal && !a.placeId)) return;
      const key = a.placeId ? a.placeId : a.pinnedId ? `pin-${a.pinnedId}` : `act-${day}-${index + 1}`;
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ key, name: a.name, day });
    });
  });
  return out;
}

/** A member's own plan of a day as stops for its checklist and map, keyed as the backend keys them. */
export function personalStops(visits: PersonalVisit[], day: number, planDate: string): TripLocation[] {
  return visits.map((v, i) => ({
    id: `loc-${v.placeId || `act-${day}-${i + 1}`}`,
    placeId: v.placeId ?? null,
    name: v.name,
    category: v.category,
    isMeal: v.isMeal,
    startTime: v.startTime,
    endTime: v.endTime,
    address: v.address ?? null,
    latitude: v.location?.lat ?? null,
    longitude: v.location?.lng ?? null,
    geometry: v.location ? { location: { lat: v.location.lat, lng: v.location.lng } } : null,
    imageUrl: v.imageUrl ?? null,
    dayNumber: day,
    planDate,
  }));
}

function remember(tripId: string, state: TravelState): TravelState {
  rememberTripVersion(tripId, state.version); // another member finishing a day moves the version on
  return state;
}

export async function getTravelState(tripId: string): Promise<TravelState> {
  return remember(tripId, await apiRequest<TravelState>(`${base(tripId)}/travel`));
}

/** A check-off made (or undone) here but not yet answered by the backend: shown at once, over what it last said. */
export interface PendingCheck {
  scope: CheckoffScope;
  day: number;
  activityKey: string;
  /** The check-off to show, or null for one undone. */
  checkoff: Checkoff | null;
}

export const checkId = (scope: CheckoffScope, day: number, key: string) => `${scope}|${day}|${key}`;

/** The check-offs with the pending ones laid over them: checked-off ones added (or kept), undone ones removed. */
export function withPendingChecks(checkoffs: Checkoff[], pending: Iterable<PendingCheck>): Checkoff[] {
  const byId = new Map(checkoffs.map((c) => [checkId(c.scope, c.day, c.activityKey), c]));
  for (const p of pending) {
    const id = checkId(p.scope, p.day, p.activityKey);
    if (p.checkoff) {
      if (!byId.has(id)) byId.set(id, p.checkoff); // checking off one already checked keeps the first time
    } else {
      byId.delete(id);
    }
  }
  return [...byId.values()];
}

/** Check off one of the current day's activities (done: true) or undo it. Answers with the whole state. */
export async function setActivityDone(
  tripId: string, day: number, key: string, scope: CheckoffScope, done: boolean,
): Promise<TravelState> {
  const path = `${base(tripId)}/travel/checkoffs/${day}/${encodeURIComponent(key)}?scope=${scope}`;
  return remember(tripId, await apiRequest<TravelState>(path, { method: done ? "PUT" : "DELETE" }));
}

// --- Reviews of the places visited ---

export interface PlaceReview {
  activityKey: string;
  placeName: string;
  day: number | null;
  uid: string;
  username?: string | null;
  /** Whole stars, 1 to 5. */
  stars: number;
  text: string;
  createdAt: string;
  updatedAt: string;
}

export interface PlaceReviews {
  /** Newest first. */
  reviews: PlaceReview[];
  /** Each reviewed place's average stars and how many reviews, by activity key. */
  places: Record<string, { average: number; count: number }>;
}

export const MAX_REVIEW_CHARS = 2000;

export function getPlaceReviews(tripId: string): Promise<PlaceReviews> {
  return apiRequest<PlaceReviews>(`${base(tripId)}/reviews`);
}

/**
 * Write or edit the member's own rating of a place: stars, and text if they like ("" for a rating alone). A place
 * they've checked off, or any place on the group's plan.
 */
export function savePlaceReview(tripId: string, key: string, stars: number, text: string): Promise<PlaceReviews> {
  return apiRequest<PlaceReviews>(`${base(tripId)}/reviews/${encodeURIComponent(key)}`, {
    method: "PUT", body: JSON.stringify({ stars, text }),
  });
}

/** Delete the member's own review of a place. */
export function deletePlaceReview(tripId: string, key: string): Promise<PlaceReviews> {
  return apiRequest<PlaceReviews>(`${base(tripId)}/reviews/${encodeURIComponent(key)}`, { method: "DELETE" });
}

// --- The members' ratings of the whole trip (given before ending it) ---

export interface TripReview {
  uid: string;
  username?: string | null;
  /** Whole stars, 1 to 5. */
  stars: number;
  /** Their closing thoughts ("" when they only rated it). */
  text: string;
  /** Their one favorite activity of the trip (its activity key, name and day), when they picked one. */
  favoriteKey?: string | null;
  favoriteName?: string | null;
  favoriteDay?: number | null;
  createdAt: string;
  updatedAt: string;
}

/** An activity members picked as their favorite of the trip, and who did (oldest pick first). */
export interface FavoriteTally {
  name: string;
  day: number | null;
  count: number;
  uids: string[];
}

export interface TripReviews {
  /** Newest first. */
  reviews: TripReview[];
  /** The caller's own, null until they've rated the trip. */
  mine: TripReview | null;
  average: number | null;
  count: number;
  /** Each activity someone picked as their favorite, by activity key. */
  favorites?: Record<string, FavoriteTally>;
}

/** The activity most members picked as their favorite (ties: the one picked first), or null when none was. */
export function mostFavorited(reviews: TripReviews | null | undefined): (FavoriteTally & { key: string }) | null {
  const all = Object.entries(reviews?.favorites ?? {}).map(([key, tally]) => ({ key, ...tally }));
  return all.sort((a, b) => b.count - a.count)[0] ?? null;
}

export function getTripReviews(tripId: string): Promise<TripReviews> {
  return apiRequest<TripReviews>(`${base(tripId)}/trip-review`);
}

/**
 * Rate the whole trip and pick its one favorite activity (null for none). Needed before ending it (409
 * TRIP_REVIEW_NEEDED until then); refused once the trip has ended (409 TRIP_ENDED): it's final for everyone.
 */
export function saveTripReview(tripId: string, stars: number, text: string, favoriteKey: string | null = null): Promise<TripReviews> {
  return apiRequest<TripReviews>(`${base(tripId)}/trip-review`, {
    method: "PUT", body: JSON.stringify({ stars, text, favoriteKey }),
  });
}
