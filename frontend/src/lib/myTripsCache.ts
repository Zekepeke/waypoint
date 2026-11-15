import { listTrips, type TripResponse } from "@/lib/api";
import { auth } from "@/lib/firebase";

// ---- The My Trips list as last shown, per user ----
// My Trips draws this at once and refreshes it from the backend behind it, so a return visit shows the trips
// immediately instead of skeleton cards. The backend's answer always replaces it.

const CACHE_PREFIX = "waypoint_my_trips:";
/** Older than this, the saved list isn't shown (the skeleton is, as on a first visit). */
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

interface StoredList<T> {
  savedAt: number;
  trips: T[];
}

/** The list My Trips last showed this user, or null if there isn't a recent one. */
export function readCachedTripList<T>(uid: string | undefined): T[] | null {
  if (!uid) return null;
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + uid);
    if (!raw) return null;
    const stored = JSON.parse(raw) as Partial<StoredList<T>> | null;
    if (!stored || !Array.isArray(stored.trips) || typeof stored.savedAt !== "number") return null;
    if (Date.now() - stored.savedAt > MAX_AGE_MS) return null;
    return stored.trips;
  } catch {
    return null;
  }
}

/** Remember the list My Trips is showing, for the next visit. */
export function writeCachedTripList<T>(uid: string, trips: T[]): void {
  try {
    localStorage.setItem(CACHE_PREFIX + uid, JSON.stringify({ savedAt: Date.now(), trips } satisfies StoredList<T>));
  } catch {
    // Storage full or blocked: the next visit waits for the backend, as before.
  }
}

/** Forget every saved list (sign-out). */
export function clearCachedTripLists(): void {
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const key = localStorage.key(i);
      if (key?.startsWith(CACHE_PREFIX)) localStorage.removeItem(key);
    }
  } catch {
    // Nothing to clear.
  }
}

// ---- Asking for the list a moment early ----
// Pointing at "My Trips" in the nav starts GET /trips, so by the click (a few hundred ms later) the answer is on its
// way. Only a request from the last few seconds, for the same user, is handed to the page, so it is never stale.

const PREFETCH_FRESH_MS = 10_000;

let prefetched: { promise: Promise<TripResponse[]>; at: number; uid: string | undefined } | null = null;

/** Start fetching the signed-in user's trips (no-op if a fetch started moments ago). */
export function prefetchTripList(): void {
  const uid = auth.currentUser?.uid;
  if (!uid) return;
  if (prefetched && prefetched.uid === uid && Date.now() - prefetched.at < PREFETCH_FRESH_MS) return;
  const promise = listTrips();
  // A failed warm-up isn't an error anyone sees: the page asks again.
  promise.catch(() => undefined);
  prefetched = { promise, at: Date.now(), uid };
}

/** The user's trips: the request the nav started a moment ago if there is one, else a new one. */
export function loadTripList(): Promise<TripResponse[]> {
  const warm = prefetched;
  prefetched = null;
  if (warm && warm.uid === auth.currentUser?.uid && Date.now() - warm.at < PREFETCH_FRESH_MS) {
    return warm.promise.catch(() => listTrips());
  }
  return listTrips();
}
