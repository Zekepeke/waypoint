/**
 * Shared Client-Side Trip Workspace Cache (`@/lib/tripPlanCache`)
 *
 * Allows `/trip-planning` and `/calendar` to share the exact same loaded trip,
 * planned locations, day summaries (with weather), suggested stops, and route data
 * without reloading or making redundant API calls when navigating between pages.
 *
 * Three layers: memory and sessionStorage (read synchronously, so a page renders from them on its first paint),
 * and IndexedDB, which outlives the tab, so a trip opened before shows at once in a new tab or session too
 * (`readSharedTripWorkspaceAsync`). Pages refresh a workspace from the backend after showing it.
 */

import {
  getTripHotels,
  getTripStayHotels,
  getTripWorkspace,
  type BudgetSummary,
  type PlanDay,
  type TripPlanResponse,
  type TripRouteResult,
  type TripResponse,
} from "@/lib/api";
import { adaptPlanToTripLocations, type PlanDaySummary } from "@/lib/tripAdapter";
import type { SwapSuggestion, TripLocation } from "@/app/trip-planning/page";

export interface SharedTripWorkspaceData {
  tripId: string;
  trip: TripResponse | null;
  tripTitle?: string;
  tripType?: string;
  startDate?: string;
  endDate?: string;
  locations: TripLocation[];
  days: PlanDaySummary[];
  additionalStops: SwapSuggestion[];
  rawPlanDays: PlanDay[];
  planBudget?: BudgetSummary | null;
  routeData?: TripRouteResult | null;
  updatedAt: number;
}

const STORAGE_PREFIX = "waypoint_shared_workspace_v1:";
const DEFAULT_KEY = "__default__";
const IDB_NAME = "waypoint";
const IDB_STORE = "tripWorkspaces";
/** Trips kept in IndexedDB; the least recently saved go first. */
const IDB_MAX_TRIPS = 20;

const memoryCache = new Map<string, SharedTripWorkspaceData>();

function normalizeKey(tripId?: string | null): string {
  const trimmed = tripId?.trim();
  return trimmed ? trimmed : DEFAULT_KEY;
}

/**
 * Reads the shared trip workspace for `tripId` (or the default preview workspace if `tripId` is null).
 * Returns `null` if no workspace with planned locations or days has been cached yet.
 */
export function readSharedTripWorkspace(
  tripId?: string | null
): SharedTripWorkspaceData | null {
  const key = normalizeKey(tripId);
  const inMemory = memoryCache.get(key);
  if (inMemory && (inMemory.locations.length > 0 || inMemory.days.length > 0)) {
    return inMemory;
  }

  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(`${STORAGE_PREFIX}${key}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as SharedTripWorkspaceData;
    if (
      parsed &&
      Array.isArray(parsed.locations) &&
      Array.isArray(parsed.days) &&
      (parsed.locations.length > 0 || parsed.days.length > 0)
    ) {
      memoryCache.set(key, parsed);
      return parsed;
    }
  } catch {
    // Ignore storage read errors
  }
  return null;
}

/**
 * Saves or merges the current trip workspace state so `/trip-planning` and `/calendar`
 * immediately reflect the same data without re-fetching from the backend API.
 */
export function saveSharedTripWorkspace(
  tripId: string | null | undefined,
  update: Partial<Omit<SharedTripWorkspaceData, "tripId" | "updatedAt">>
): SharedTripWorkspaceData {
  const key = normalizeKey(tripId);
  const existing = memoryCache.get(key) ?? readSharedTripWorkspace(key);

  const next: SharedTripWorkspaceData = {
    tripId: key,
    trip: update.trip !== undefined ? update.trip : (existing?.trip ?? null),
    tripTitle: update.tripTitle ?? existing?.tripTitle,
    tripType: update.tripType ?? existing?.tripType,
    startDate: update.startDate ?? existing?.startDate,
    endDate: update.endDate ?? existing?.endDate,
    locations: update.locations ?? existing?.locations ?? [],
    days: update.days ?? existing?.days ?? [],
    additionalStops: update.additionalStops ?? existing?.additionalStops ?? [],
    rawPlanDays: update.rawPlanDays ?? existing?.rawPlanDays ?? [],
    planBudget:
      update.planBudget !== undefined
        ? update.planBudget
        : (existing?.planBudget ?? null),
    routeData:
      update.routeData !== undefined
        ? update.routeData
        : (existing?.routeData ?? null),
    updatedAt: Date.now(),
  };

  memoryCache.set(key, next);

  if (typeof window !== "undefined") {
    try {
      window.sessionStorage.setItem(`${STORAGE_PREFIX}${key}`, JSON.stringify(next));
    } catch {
      // Ignore storage quota errors
    }
    if (key !== DEFAULT_KEY) void idbPut(key, next);
  }

  return next;
}

/**
 * The workspace for `tripId` from any layer, IndexedDB included: what a page shows while it fetches the trip
 * when the synchronous layers (`readSharedTripWorkspace`) have nothing. Null when no layer has it.
 */
export async function readSharedTripWorkspaceAsync(
  tripId?: string | null
): Promise<SharedTripWorkspaceData | null> {
  const fast = readSharedTripWorkspace(tripId);
  if (fast) return fast;
  const key = normalizeKey(tripId);
  if (key === DEFAULT_KEY) return null;
  const stored = await idbGet(key);
  if (!stored || !Array.isArray(stored.locations) || !Array.isArray(stored.days)) return null;
  if (stored.locations.length === 0 && stored.days.length === 0) return null;
  memoryCache.set(key, stored);
  return stored;
}

/** The workspace fields for a trip as the backend sent it (GET /trips/{id}/workspace, or a generate's plan). */
export function workspaceFromPlan(
  trip: TripResponse | null,
  plan: TripPlanResponse,
  routeData?: TripRouteResult | null
): Partial<Omit<SharedTripWorkspaceData, "tripId" | "updatedAt">> {
  const adapted = adaptPlanToTripLocations(plan, trip);
  return {
    ...(trip ? { trip, tripTitle: trip.name, tripType: trip.tripType } : {}),
    ...(trip?.startDate ? { startDate: trip.startDate } : {}),
    ...(trip?.endDate ? { endDate: trip.endDate } : {}),
    locations: adapted.locations,
    days: adapted.days,
    additionalStops: adapted.additionalStops,
    rawPlanDays: plan.days ?? [],
    planBudget: plan.budget ?? null,
    ...(routeData !== undefined ? { routeData } : {}),
  };
}

/** A trip was renamed: cached copies show the new name (in this tab now, elsewhere when next saved). */
export function renameSharedTripWorkspace(tripId: string, name: string): void {
  const cached = readSharedTripWorkspace(tripId);
  if (!cached) return;
  saveSharedTripWorkspace(tripId, { tripTitle: name, trip: cached.trip ? { ...cached.trip, name } : null });
}

/** Drop a trip from every layer (it was deleted, or the traveler lost access to it). */
export function forgetSharedTripWorkspace(tripId: string): void {
  const key = normalizeKey(tripId);
  memoryCache.delete(key);
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(`${STORAGE_PREFIX}${key}`);
  } catch {
    // Ignore storage errors
  }
  void idb().then((db) => {
    try {
      db?.transaction(IDB_STORE, "readwrite").objectStore(IDB_STORE).delete(key);
    } catch {
      // Ignore storage errors
    }
  });
}

// Trips whose hotels this tab has started looking for ahead of the planner: once each.
const hotelsPrefetched = new Set<string>();

/**
 * Start a trip's hotel search before the planner asks for it, so its hotels are found (and stored with the trip) by
 * the time it shows them: a road trip's, or a trip to several destinations', for each place the plan sleeps (it
 * needs the plan); one destination's otherwise. The planner's own ask then reads them, or joins the search still
 * running. `enabled`: the traveler has hotel suggestions on (the trip's setting, else their profile's). Never throws.
 */
export function prefetchTripHotels(trip: TripResponse, enabled: boolean): void {
  if (!enabled || hotelsPrefetched.has(trip.id)) return;
  hotelsPrefetched.add(trip.id);
  const perStay = trip.tripType === "road_trip" || (trip.tripType === "destination" && (trip.additionalStops?.length ?? 0) > 0);
  try {
    void (perStay ? getTripStayHotels(trip.id) : getTripHotels(trip.id)).catch(() => hotelsPrefetched.delete(trip.id));
  } catch {
    hotelsPrefetched.delete(trip.id);
  }
}

const prefetching = new Map<string, Promise<void>>();
// Trips this tab found with no plan yet: looked up once, not on every hover (each lookup is a full workspace read).
const prefetchedWithoutPlan = new Set<string>();

/**
 * Load a trip into the cache ahead of opening it (e.g. when the pointer rests on its card), so the planner shows it
 * on its first paint. A trip this device already has a copy of (any layer, IndexedDB included) is only loaded into
 * memory from there: the planner shows that copy at once and refreshes it from the backend, as it does on every
 * open, so asking the backend here too would read the whole trip twice. Does nothing for a trip with no plan yet
 * (asked once per tab); never throws.
 */
export function prefetchTripWorkspace(tripId: string): Promise<void> {
  if (readSharedTripWorkspace(tripId) || prefetchedWithoutPlan.has(tripId)) return Promise.resolve();
  const inFlight = prefetching.get(tripId);
  if (inFlight) return inFlight;
  const run = readSharedTripWorkspaceAsync(tripId)
    .then((stored) => (stored ? null : getTripWorkspace(tripId)))
    .then((workspace) => {
      if (!workspace) return;
      const { trip, plan, route } = workspace;
      if (plan.days && plan.days.length > 0) {
        if (!readSharedTripWorkspace(tripId)) saveSharedTripWorkspace(tripId, workspaceFromPlan(trip, plan, route ?? null));
        // One destination's hotels were looked for with the workspace; each stay's need the plan, which is here now.
        const perStay = trip.tripType === "road_trip" || (trip.additionalStops?.length ?? 0) > 0;
        if (perStay && trip.preferences?.suggestHotels !== false && !trip.stayHotels) {
          prefetchTripHotels(trip, true);
        }
      } else {
        prefetchedWithoutPlan.add(tripId);
      }
    })
    .catch(() => {
      // The planner loads it itself
    })
    .finally(() => prefetching.delete(tripId));
  prefetching.set(tripId, run);
  return run;
}

function openIdb(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") return resolve(null);
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(IDB_STORE)) req.result.createObjectStore(IDB_STORE);
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

let idbPromise: Promise<IDBDatabase | null> | null = null;

function idb(): Promise<IDBDatabase | null> {
  idbPromise ??= openIdb();
  return idbPromise;
}

async function idbGet(key: string): Promise<SharedTripWorkspaceData | null> {
  const db = await idb();
  if (!db) return null;
  return new Promise((resolve) => {
    try {
      const req = db.transaction(IDB_STORE, "readonly").objectStore(IDB_STORE).get(key);
      req.onsuccess = () => resolve((req.result as SharedTripWorkspaceData | undefined) ?? null);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function idbPut(key: string, value: SharedTripWorkspaceData): Promise<void> {
  const db = await idb();
  if (!db) return;
  try {
    const store = db.transaction(IDB_STORE, "readwrite").objectStore(IDB_STORE);
    store.put(value, key);
    // Keep only the most recently saved trips (keys and values come back in the same order).
    const all = store.getAll();
    const keys = store.getAllKeys();
    let pending = 2;
    const prune = () => {
      if (--pending > 0) return;
      (all.result as SharedTripWorkspaceData[])
        .map((v, i) => ({ key: keys.result[i], at: v?.updatedAt ?? 0 }))
        .sort((a, b) => b.at - a.at)
        .slice(IDB_MAX_TRIPS)
        .forEach((e) => store.delete(e.key));
    };
    all.onsuccess = prune;
    keys.onsuccess = prune;
  } catch {
    // Storage unavailable or full: the memory and session layers still work
  }
}
