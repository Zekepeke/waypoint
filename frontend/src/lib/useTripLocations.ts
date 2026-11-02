"use client";

import { useEffect, useState } from "react";
import { ApiError, getTripLocations, type MemberLocation } from "@/lib/api";
import { getFirestoreDb } from "@/lib/firebase";

// Where the trip's other members are (story 39): their last shared positions, polled while the planner is
// open and visible. A member who turns sharing off disappears on the next poll.
//
// Each poll is a few Firestore reads on the backend, so it only runs while someone shares. The trip's live/state
// doc (which this page listens to anyway, see useLiveTrip) says how many members do (`sharing`): the backend sets it
// on every edit and whenever someone turns sharing on or off. Polling starts the moment it goes above 0 and stops
// when it's back to 0. A trip whose live/state doesn't say yet (no edit since this was added), or a tab that can't
// listen, polls as before.

const POLL_MS = 30_000;
const NONE: MemberLocation[] = [];

/** How many members share, from live/state: a number, "unknown" (poll as before), or null until it's known. */
type Sharing = number | "unknown" | null;

function useSharingCount(tripId: string | null, enabled: boolean): { tripId: string | null; sharing: Sharing } {
  const [state, setState] = useState<{ tripId: string | null; sharing: Sharing }>({ tripId: null, sharing: null });

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    const set = (sharing: Sharing) => {
      if (!cancelled) setState({ tripId, sharing });
    };
    void (async () => {
      try {
        const [db, { doc, onSnapshot }] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
        if (cancelled) return;
        unsubscribe = onSnapshot(
          doc(db, "trips", tripId, "live", "state"),
          (snapshot) => {
            const sharing = snapshot.data()?.sharing;
            set(typeof sharing === "number" ? sharing : "unknown");
          },
          () => set("unknown"), // not allowed or unavailable: the poll finds out for itself
        );
      } catch {
        set("unknown");
      }
    })();
    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, [tripId, enabled]);

  return state;
}

export function useTripLocations(tripId: string | null, enabled: boolean): MemberLocation[] {
  // Tagged with the trip they came from, so another trip (or polling turned off) never shows them.
  const [fetched, setFetched] = useState<{ tripId: string; locations: MemberLocation[] } | null>(null);
  const counted = useSharingCount(tripId, enabled);
  const sharing = counted.tripId === tripId ? counted.sharing : null;
  const nobodyShares = sharing === 0;
  const shouldPoll = sharing === "unknown" || (typeof sharing === "number" && sharing > 0);

  useEffect(() => {
    if (!tripId || !enabled || !shouldPoll) return;
    const setLocations = (locations: MemberLocation[]) => setFetched({ tripId, locations });
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let inFlight = false;

    const poll = async () => {
      if (inFlight) return; // one loop at a time: the request in flight schedules the next tick
      inFlight = true;
      if (timer) clearTimeout(timer);
      timer = null;
      try {
        const next = await getTripLocations(tripId);
        if (!cancelled) setLocations(next);
      } catch (err) {
        // No longer a member, or the trip is gone: show nobody and stop asking.
        if (err instanceof ApiError && (err.status === 403 || err.status === 404)) {
          if (!cancelled) setLocations([]);
          return; // inFlight stays set: this effect never polls again
        }
        // Anything else (offline, rate limited): keep what's shown and try again on the next tick.
      }
      inFlight = false;
      if (!cancelled && document.visibilityState === "visible") timer = setTimeout(poll, POLL_MS);
    };

    // A hidden tab stops polling; coming back refreshes right away.
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") void poll();
    };

    void poll();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      setFetched(null); // positions from this run never show again once it stops: the next one starts fresh
    };
  }, [tripId, enabled, shouldPoll]);

  // Nobody shares: whoever was shown has stopped, so nobody is (without asking the backend to say so).
  if (!enabled || nobodyShares) return NONE;
  return fetched && fetched.tripId === tripId ? fetched.locations : NONE;
}
