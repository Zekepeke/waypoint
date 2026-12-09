"use client";

import { useEffect, useState } from "react";

import { getFirestoreDb } from "@/lib/firebase";

// Who else has this trip open right now (Story 12). Each member who is looking at the trip writes
// trips/{id}/presence/{theirUid} = {lastSeen} every 20 seconds; this listens to that collection and reports the
// others seen within FRESH_MS. Names are not stored there: the page maps uids to the members it already has.
// Writing and listening both pause while the tab is hidden, which also keeps Firestore reads and writes down
// (every heartbeat is a read for each listening member). Going away (the tab hidden, the page left) deletes the doc,
// so the others see it at once; the timeout is only for when that delete doesn't land (the connection dropped).

export const HEARTBEAT_MS = 20_000;
export const FRESH_MS = 45_000;
/** How often "seen within FRESH_MS" is worked out again, so someone who went away drops off without a new snapshot.
 * Local only: costs no reads. */
export const SWEEP_MS = 5_000;

const NONE: string[] = [];

export function usePresence(tripId: string | null, myUid: string | undefined, enabled: boolean): string[] {
  // Tagged with the trip they came from, so another trip never shows them.
  const [seen, setSeen] = useState<{ tripId: string; uids: string[] } | null>(null);

  useEffect(() => {
    if (!tripId || !myUid || !enabled) return;
    let cancelled = false;
    let teardown: (() => void) | null = null;

    void (async () => {
      let db, fs;
      try {
        [db, fs] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
      } catch (err) {
        console.warn("Presence is unavailable:", err);
        return;
      }
      if (cancelled) return;
      const { collection, deleteDoc, doc, onSnapshot, serverTimestamp, setDoc } = fs;
      const mine = doc(db, "trips", tripId, "presence", myUid);
      const lastSeen = new Map<string, number>(); // uid -> server time of their last heartbeat, in ms

      const publish = () => {
        const now = Date.now();
        const uids = [...lastSeen]
          .filter(([uid, at]) => uid !== myUid && now - at <= FRESH_MS)
          .map(([uid]) => uid)
          .sort();
        setSeen((current) =>
          current && current.tripId === tripId && current.uids.join() === uids.join() ? current : { tripId, uids },
        );
      };
      const beat = () => {
        setDoc(mine, { lastSeen: serverTimestamp() }).catch((err) => console.warn("Presence write failed:", err));
      };

      let heartbeat: ReturnType<typeof setInterval> | null = null;
      let sweep: ReturnType<typeof setInterval> | null = null;
      let unsubscribe: (() => void) | null = null;

      const start = () => {
        if (heartbeat) return;
        beat();
        heartbeat = setInterval(beat, HEARTBEAT_MS);
        sweep = setInterval(publish, SWEEP_MS);
        unsubscribe = onSnapshot(
          collection(db, "trips", tripId, "presence"),
          (snapshot) => {
            lastSeen.clear();
            snapshot.forEach((entry) => {
              // A heartbeat still on its way to the server has no time yet: estimate it as now.
              const at = entry.data({ serverTimestamps: "estimate" }).lastSeen?.toMillis?.();
              if (typeof at === "number") lastSeen.set(entry.id, at);
            });
            publish();
          },
          () => {
            // Not allowed (taken off the trip) is handled by useLiveTrip; anything else the SDK retries.
          },
        );
      };
      const stop = () => {
        if (heartbeat) clearInterval(heartbeat);
        if (sweep) clearInterval(sweep);
        heartbeat = sweep = null;
        unsubscribe?.();
        unsubscribe = null;
      };
      const leave = () => {
        deleteDoc(mine).catch(() => {}); // best effort: if it doesn't land, the others see me go stale in FRESH_MS
      };

      // Hidden: not looking at the trip any more, so gone for the others now, not once the last heartbeat is stale.
      const onVisibility = () => {
        if (document.visibilityState === "visible") {
          start();
        } else {
          stop();
          leave();
        }
      };
      const onPageHide = () => leave();
      if (document.visibilityState === "visible") start();
      document.addEventListener("visibilitychange", onVisibility);
      window.addEventListener("pagehide", onPageHide);

      teardown = () => {
        document.removeEventListener("visibilitychange", onVisibility);
        window.removeEventListener("pagehide", onPageHide);
        stop();
        leave();
      };
    })();

    return () => {
      cancelled = true;
      teardown?.();
    };
  }, [tripId, myUid, enabled]);

  return enabled && seen?.tripId === tripId ? seen.uids : NONE;
}
