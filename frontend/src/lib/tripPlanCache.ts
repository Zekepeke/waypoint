/**
 * Shared Client-Side Trip Workspace Cache (`@/lib/tripPlanCache`)
 *
 * Allows `/trip-planning` and `/calendar` to share the exact same loaded trip,
 * planned locations, day summaries (with weather), suggested stops, and route data
 * without reloading or making redundant API calls when navigating between pages.
 */

import type {
  BudgetSummary,
  PlanDay,
  TripRouteResult,
  TripResponse,
} from "@/lib/api";
import type { PlanDaySummary } from "@/lib/tripAdapter";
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

const memoryCache = new Map<string, SharedTripWorkspaceData>();

function normalizeKey(tripId?: string | null): string {
  const trimmed = tripId?.trim();
  return trimmed ? trimmed : DEFAULT_KEY;
}

export function isUserTripMember(
  trip: TripResponse | null | undefined,
  userUid: string | null | undefined
): boolean {
  if (!trip || !userUid) return false;
  if (trip.tripMembers && userUid in trip.tripMembers) return true;
  if (trip.sharedUserIds && trip.sharedUserIds.includes(userUid)) return true;
  return false;
}

/**
 * Clears cached workspace in memory and session storage for a trip, or all trips if tripId is omitted.
 */
export function clearSharedTripWorkspace(tripId?: string | null): void {
  if (tripId) {
    const key = normalizeKey(tripId);
    memoryCache.delete(key);
    if (typeof window !== "undefined") {
      try {
        window.sessionStorage.removeItem(`${STORAGE_PREFIX}${key}`);
      } catch {
        // ignore
      }
    }
  } else {
    memoryCache.clear();
    if (typeof window !== "undefined") {
      try {
        const keysToRemove: string[] = [];
        for (let i = 0; i < window.sessionStorage.length; i++) {
          const k = window.sessionStorage.key(i);
          if (k && k.startsWith(STORAGE_PREFIX)) {
            keysToRemove.push(k);
          }
        }
        for (const k of keysToRemove) {
          window.sessionStorage.removeItem(k);
        }
      } catch {
        // ignore
      }
    }
  }
}

/**
 * Reads the shared trip workspace for `tripId` (or the default preview workspace if `tripId` is null).
 * Returns `null` if no workspace with planned locations or days has been cached yet,
 * or if userUid is provided and the cached trip belongs to other users.
 */
export function readSharedTripWorkspace(
  tripId?: string | null,
  userUid?: string | null
): SharedTripWorkspaceData | null {
  const key = normalizeKey(tripId);
  const inMemory = memoryCache.get(key);
  if (inMemory && (inMemory.locations.length > 0 || inMemory.days.length > 0)) {
    if (userUid && inMemory.trip && !isUserTripMember(inMemory.trip, userUid)) {
      return null;
    }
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
      if (userUid && parsed.trip && !isUserTripMember(parsed.trip, userUid)) {
        return null;
      }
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
  }

  return next;
}
