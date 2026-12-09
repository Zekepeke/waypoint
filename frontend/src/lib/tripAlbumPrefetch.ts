/**
 * What `/trip-album` loads when it opens (the trip, its photos, journal, travel state, the member's plans and the
 * reviews), started ahead of time from My Trips when the pointer rests on a planned or finished trip's card, so the
 * album has it in hand (or on its way) when it opens instead of asking for all of it after the click.
 *
 * A prefetch is used once, by the next album page for that trip, and only while it's fresh; otherwise the album
 * loads it itself, as it always has.
 */

import { getTripAlbum, getTripJournal, getTripWorkspace, type AlbumPhoto, type JournalEntry, type TripWorkspace } from "@/lib/api";
import { fetchPersonalPlans, type PersonalPlan } from "@/lib/personalPlans";
import { getPlaceReviews, getTravelState, getTripReviews, type PlaceReviews, type TravelState, type TripReviews } from "@/lib/travel";

export interface TripAlbumData {
  workspace: TripWorkspace;
  album: { photos: AlbumPhoto[]; remaining: number };
  journal: { entries: JournalEntry[] };
  travel: TravelState | null;
  plans: PersonalPlan[];
  placeReviews: PlaceReviews | null;
  tripReviews: TripReviews | null;
}

/** How long a prefetch stays usable: long enough to cover a hover then a click, short enough not to show stale data. */
const FRESH_MS = 30_000;

const pending = new Map<string, { at: number; data: Promise<TripAlbumData> }>();

/** Everything the album page needs on its first paint (the trip and its photos must load; the rest may be missing). */
export function loadTripAlbum(tripId: string): Promise<TripAlbumData> {
  return Promise.all([
    getTripWorkspace(tripId),
    getTripAlbum(tripId),
    getTripJournal(tripId).catch(() => ({ entries: [] })),
    getTravelState(tripId).catch(() => null),
    fetchPersonalPlans(tripId).catch(() => []),
    getPlaceReviews(tripId).catch(() => null),
    getTripReviews(tripId).catch(() => null),
  ]).then(([workspace, album, journal, travel, plans, placeReviews, tripReviews]) => ({
    workspace, album, journal, travel, plans, placeReviews, tripReviews,
  }));
}

/** Start loading a trip's album ahead of opening it. Asked once while a prefetch is fresh; never throws. */
export function prefetchTripAlbum(tripId: string): void {
  const existing = pending.get(tripId);
  if (existing && Date.now() - existing.at < FRESH_MS) return;
  let data: ReturnType<typeof loadTripAlbum>;
  try {
    data = loadTripAlbum(tripId);
  } catch {
    return; // the page loads it itself
  }
  // A failed prefetch is dropped: the album asks again itself and shows its own error.
  data.catch(() => {
    if (pending.get(tripId)?.data === data) pending.delete(tripId);
  });
  pending.set(tripId, { at: Date.now(), data });
}

/** The album's data for `tripId`: a fresh prefetch if there is one (used up here), else loaded now. */
export function takeTripAlbum(tripId: string): Promise<TripAlbumData> {
  const prefetched = pending.get(tripId);
  pending.delete(tripId);
  if (prefetched && Date.now() - prefetched.at < FRESH_MS) return prefetched.data;
  return loadTripAlbum(tripId);
}
