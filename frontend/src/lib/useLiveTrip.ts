"use client";

import { useEffect, useRef } from "react";

import { currentTripVersion } from "@/lib/api";
import { getFirestoreDb } from "@/lib/firebase";

// Live updates for a trip someone else may be editing (Story 12). The backend bumps the trip's version on every
// edit and mirrors it to trips/{id}/live/state, which members may read (firestore.rules). This listens to that one
// doc and, when its version is newer than the one this tab has, asks the page to re-fetch the trip through the
// API. The browser never reads the trip itself from Firestore.

/** A pause before re-fetching, so the response to this tab's own save can land first (it carries the same version).
 * Only for this person's own edits: another member's is fetched at once (live/state says who made it). */
const SETTLE_MS = 300;

export interface LiveTripOptions {
  /** Subscribe only for someone on the trip. Public and link viewers aren't, and would just be denied. */
  enabled: boolean;
  /** Who is looking: a bump they made (likely this tab's own save) waits SETTLE_MS; anyone else's doesn't. */
  myUid?: string | null;
  /** The version of the trip on screen: when it changes, a bump that was waiting on it is looked at again. */
  shownVersion?: number;
  /** Resolves when no plan save is waiting or running here, so a refresh never lands over unsaved edits. */
  whenIdle: () => Promise<void>;
  /** Show the latest trip. It must update the version api.ts remembers when it works. */
  refetch: () => Promise<void>;
  /** The very first read was refused: this person isn't on the trip. */
  onAccessDenied: () => void;
  /** The read worked and was then refused: this person was taken off the trip. */
  onRemoved: () => void;
}

export function useLiveTrip(tripId: string | null, options: LiveTripOptions): void {
  const { enabled, shownVersion } = options;
  const callbacks = useRef(options);
  useEffect(() => {
    callbacks.current = options;
  });
  const syncRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    let received = false;
    let newest = -1; // the newest version live/state has shown
    let newestByOther = false; // made by someone else (no response of ours is coming with it)
    let syncing = false;

    const isBehind = (): boolean => {
      const known = currentTripVersion(tripId);
      return known !== undefined && newest > known; // before the first load, that load fetches the latest anyway
    };

    const sync = async () => {
      if (syncing) return;
      syncing = true;
      try {
        while (!cancelled && isBehind()) {
          if (!newestByOther) await new Promise((resolve) => setTimeout(resolve, SETTLE_MS));
          await callbacks.current.whenIdle();
          if (cancelled || !isBehind()) return; // our own save's response (or a refresh) caught up meanwhile
          const before = currentTripVersion(tripId);
          await callbacks.current.refetch();
          if (currentTripVersion(tripId) === before) return; // it failed: the next bump tries again
        }
      } finally {
        syncing = false;
      }
    };
    syncRef.current = () => void sync();

    void (async () => {
      try {
        const [db, { doc, onSnapshot }] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
        if (cancelled) return;
        unsubscribe = onSnapshot(
          doc(db, "trips", tripId, "live", "state"),
          (snapshot) => {
            received = true;
            const data = snapshot.data();
            const version = data?.version; // absent until the trip's first edit
            if (typeof version === "number" && version > newest) {
              newest = version;
              const by = data?.updatedBy;
              const me = callbacks.current.myUid;
              newestByOther = Boolean(me && typeof by === "string" && by !== me);
              void sync();
            }
          },
          (err) => {
            // Anything else (offline, a blip) the SDK retries on its own.
            if (err.code !== "permission-denied" || cancelled) return;
            if (received) callbacks.current.onRemoved();
            else callbacks.current.onAccessDenied();
          },
        );
      } catch (err) {
        console.warn("Live trip updates are unavailable:", err);
      }
    })();

    return () => {
      cancelled = true;
      syncRef.current = null;
      unsubscribe?.();
    };
  }, [tripId, enabled]);

  // The page finished loading (or showing) a version while a newer one was already waiting.
  useEffect(() => {
    syncRef.current?.();
  }, [shownVersion]);
}
