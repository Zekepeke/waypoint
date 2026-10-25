/** Browser-side data a deleted account leaves behind. Everything not listed here (e.g. waypoint_temp_unit,
 *  a device preference) is kept. */

const DRAFTS_KEY = "waypoint_trips";
const LATEST_DATES_KEY = "waypoint_latest_trip_dates";
// The last is the trip assistant's conversation list (lib/assistantCache's STORED_LIST_PREFIX).
const CACHE_PREFIXES = ["waypoint_route_v2_", "waypoint_map_viewport_", "waypoint_shared_workspace_v1:", "waypoint_assistant_v1:"];

function removeByPrefix(store: Storage, prefixes: string[]): void {
  for (const key of Object.keys(store)) {
    if (prefixes.some((p) => key.startsWith(p))) store.removeItem(key);
  }
}

/** Removes only this user's My Trips drafts (other accounts on the same browser keep theirs) and the trip caches. */
export function clearLocalAccountData(uid: string): void {
  try {
    const drafts: unknown = JSON.parse(localStorage.getItem(DRAFTS_KEY) || "[]");
    if (Array.isArray(drafts)) {
      const kept = drafts.filter((t) => !(t && typeof t === "object" && (t as { userId?: string }).userId === uid));
      localStorage.setItem(DRAFTS_KEY, JSON.stringify(kept));
    }
  } catch {
    // Unreadable drafts: nothing of ours to remove.
  }
  for (const store of [localStorage, sessionStorage]) {
    try {
      store.removeItem(LATEST_DATES_KEY);
      removeByPrefix(store, CACHE_PREFIXES);
    } catch {
      // Storage blocked: nothing to clear.
    }
  }
}
