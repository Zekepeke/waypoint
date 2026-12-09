/**
 * The trip showcase's one request (GET /trips/{id}/preview), started from Browse Trips and the homepage when the
 * pointer rests on a trip's card (or it's focused, or touched), so `/trip-preview` has it in hand (or on its way) when
 * it opens instead of asking for it after the click.
 *
 * A prefetch is used once, by the next showcase for that trip, and only while it's fresh and for the same sign-in
 * state (signed in, the answer says whether the trip is ours); otherwise the page asks for it itself, as it always has.
 */

import { useEffect, useRef } from "react";

import { getTripPreview, type TripPreview } from "@/lib/api";

/** How long a prefetch stays usable: long enough to cover a hover then a click, short enough not to show stale data. */
const FRESH_MS = 30_000;
/** How long the pointer rests on a card before it's loaded: sweeping across a grid of cards loads none of them. */
const HOVER_MS = 120;

const pending = new Map<string, { at: number; data: Promise<TripPreview> }>();

const keyOf = (tripId: string, signedIn: boolean) => `${tripId}|${signedIn ? "in" : "out"}`;

/** Start loading a trip's showcase ahead of opening it. Asked once while a prefetch is fresh; never throws. */
export function prefetchTripPreview(tripId: string, signedIn: boolean): void {
  const key = keyOf(tripId, signedIn);
  const existing = pending.get(key);
  if (existing && Date.now() - existing.at < FRESH_MS) return;
  let data: ReturnType<typeof getTripPreview>;
  try {
    data = getTripPreview(tripId, signedIn);
  } catch {
    return; // the page loads it itself
  }
  // A failed prefetch is dropped: the page asks again itself and shows its own error.
  data.catch(() => {
    if (pending.get(key)?.data === data) pending.delete(key);
  });
  pending.set(key, { at: Date.now(), data });
}

/** The showcase for `tripId`: a fresh prefetch if there is one (used up here), else asked for now. */
export function takeTripPreview(tripId: string, signedIn: boolean): Promise<TripPreview> {
  const key = keyOf(tripId, signedIn);
  const prefetched = pending.get(key);
  pending.delete(key);
  if (prefetched && Date.now() - prefetched.at < FRESH_MS) return prefetched.data;
  return getTripPreview(tripId, signedIn);
}

/**
 * Handlers for a link to a trip's showcase that load it when the traveler looks about to open it: the pointer resting
 * on it, keyboard focus, or a touch. Spread onto the link.
 */
export function useTripPreviewPrefetch(tripId: string, signedIn: boolean) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);
  const now = () => prefetchTripPreview(tripId, signedIn);
  return {
    onMouseEnter: () => {
      if (timer.current) return;
      timer.current = setTimeout(() => {
        timer.current = null;
        now();
      }, HOVER_MS);
    },
    onMouseLeave: () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
    },
    onFocus: now,
    onTouchStart: now,
  };
}
