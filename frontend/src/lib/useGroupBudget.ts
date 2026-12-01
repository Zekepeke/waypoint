"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { getGroupBudget, takePrefetchedGroupBudget, type GroupBudget } from "@/lib/budget";
import { getFirestoreDb } from "@/lib/firebase";

/**
 * A trip's group budget (Story S3-6), kept live: loaded through the API, and loaded again whenever another member
 * adds an expense or marks a payment, which the backend announces on trips/{id}/live/budget (members may read it:
 * firestore.rules), the way usePackingList follows live/packing. Used by the Budget page, and by the places' cards
 * on the planner and the trip companion for what was spent at each.
 */
export interface GroupBudgetState {
  budget: GroupBudget | null;
  loading: boolean;
  error: unknown;
  /** True while other members' changes are arriving live. */
  live: boolean;
  reload: () => void;
}

export function useGroupBudget(tripId: string | null, enabled: boolean): GroupBudgetState {
  const [budget, setBudget] = useState<GroupBudget | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [live, setLive] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const lastVersion = useRef<string | null>(null);

  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    void (async () => {
      try {
        // The first load takes a budget the planner started fetching (its Trip menu), if there's one on its way.
        const loaded = await ((reloadKey === 0 ? takePrefetchedGroupBudget(tripId) : null) ?? getGroupBudget(tripId));
        if (!cancelled) {
          setBudget(loaded);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) setError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tripId, enabled, reloadKey]);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    void (async () => {
      try {
        const [db, { doc, onSnapshot }] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
        if (cancelled) return;
        unsubscribe = onSnapshot(
          doc(db, "trips", tripId, "live", "budget"),
          (snapshot) => {
            if (cancelled) return;
            setLive(true);
            const version = (snapshot.data()?.version as string | undefined) ?? null;
            // The first snapshot is what's there already (loaded through the API); later ones are changes.
            if (lastVersion.current !== null && version !== lastVersion.current) reload();
            lastVersion.current = version ?? "";
          },
          () => {
            if (!cancelled) setLive(false); // the page still works through the API, just not live
          },
        );
      } catch (err) {
        console.warn("Live budget updates are unavailable:", err);
        if (!cancelled) setLive(false);
      }
    })();
    return () => {
      cancelled = true;
      unsubscribe?.();
      lastVersion.current = null;
      setLive(false);
    };
  }, [tripId, enabled, reload]);

  return { budget, loading, error, live, reload };
}
