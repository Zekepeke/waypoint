"use client";

import { useEffect, useState } from "react";
import { ApiError, getTripLocations, type MemberLocation } from "@/lib/api";

// Where the trip's other members are (story 39): their last shared positions, polled while the planner is
// open and visible. A member who turns sharing off disappears on the next poll.

const POLL_MS = 10_000;
const NONE: MemberLocation[] = [];

export function useTripLocations(tripId: string | null, enabled: boolean): MemberLocation[] {
  // Tagged with the trip they came from, so another trip (or polling turned off) never shows them.
  const [fetched, setFetched] = useState<{ tripId: string; locations: MemberLocation[] } | null>(null);

  useEffect(() => {
    if (!tripId || !enabled) return;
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
    };
  }, [tripId, enabled]);

  return enabled && fetched && fetched.tripId === tripId ? fetched.locations : NONE;
}
