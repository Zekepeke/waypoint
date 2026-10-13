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
  }

  return next;
}
