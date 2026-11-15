"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api";
import { getFirestoreDb } from "@/lib/firebase";
import {
  addPackingItem,
  addPackingSection,
  EVERYONE,
  generatePackingList,
  getPackingList,
  isNotOlder,
  parsePackingSnapshot,
  removePackingItem,
  removePackingItems,
  removePackingSection,
  setPackingItemPacked,
  updatePackingItem,
  withPacked,
  type PackingGeneration,
  type PackingItem,
  type PackingItemInput,
  type PackingList,
  UNASSIGNED_SECTION,
} from "@/lib/packing";

// The trip's packing list for the /packing page, kept live. It loads through the API and also listens to
// trips/{id}/live/packing (members may read it: firestore.rules), so what other members add, assign or check off
// shows up without a refresh, the way useSuggestionVotes shows their votes. Changes go through the API only.
//
// Each change shows at once, and is replaced by the list the backend answers with (it always answers with the whole
// list). While a change is in flight, snapshots are kept but not shown, so the screen doesn't jump back and forth; if
// the change fails, the list goes back to the newest one the backend sent (by API or snapshot) and `actionError`
// says why. A snapshot older than the newest list seen (they can arrive after the API's answer) is dropped.

export interface PackingListState {
  list: PackingList | null;
  /** True until the first load finishes (or fails). */
  loading: boolean;
  /** Why the list couldn't be loaded (an ApiError with the status, for 403/404). */
  loadError: unknown;
  reload: () => void;
  /** True while other members' changes are arriving live. */
  live: boolean;
  generating: boolean;
  /** Suggest items from the itinerary; resolves with what changed, or null if it failed (see actionError). */
  generate: () => Promise<PackingGeneration | null>;
  add: (item: PackingItemInput) => Promise<boolean>;
  update: (itemId: string, changes: Partial<PackingItemInput>) => Promise<boolean>;
  remove: (itemId: string) => Promise<boolean>;
  setPacked: (itemId: string, packed: boolean) => Promise<boolean>;
  /** Remove several items in one change (a whole category of a section). */
  removeMany: (itemIds: string[]) => Promise<boolean>;
  /** Make a section of the group's own. */
  addSection: (name: string) => Promise<boolean>;
  /** Delete a section and everything in it: "everyone", "unassigned", or one of the group's own (its id). */
  removeSection: (sectionKey: string) => Promise<boolean>;
  actionError: string | null;
  /** The API's error code for actionError, when there is one (NO_ITINERARY, INVALID_ASSIGNEE...). */
  actionErrorCode: string | null;
  clearActionError: () => void;
}

/** An optimistic change to just the items. */
function onItems(change: (items: PackingItem[]) => PackingItem[]): (list: PackingList) => PackingList {
  return (list) => ({ ...list, items: change(list.items) });
}

function messageOf(err: unknown, fallback: string): string {
  return err instanceof ApiError || err instanceof Error ? err.message || fallback : fallback;
}

export function usePackingList(tripId: string | null, myUid: string | null, enabled: boolean): PackingListState {
  const [list, setList] = useState<PackingList | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [live, setLive] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionErrorCode, setActionErrorCode] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  // The newest list the backend sent, by API or snapshot: what's shown once nothing is in flight.
  const confirmed = useRef<PackingList | null>(null);
  const inFlight = useRef(0);

  /** Take a list from the backend if it's not older than the newest seen; show it unless a change is in flight. */
  const accept = useCallback((next: PackingList) => {
    if (!isNotOlder(next, confirmed.current)) return;
    confirmed.current = next;
    if (inFlight.current === 0) setList(next);
  }, []);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    confirmed.current = null;
    void (async () => {
      setLoading(true);
      setLoadError(null);
      try {
        const loaded = await getPackingList(tripId);
        if (!cancelled) accept(loaded);
      } catch (err) {
        if (!cancelled) setLoadError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tripId, enabled, reloadKey, accept]);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    void (async () => {
      try {
        const [db, { doc, onSnapshot }] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
        if (cancelled) return;
        unsubscribe = onSnapshot(
          doc(db, "trips", tripId, "live", "packing"),
          (snapshot) => {
            if (cancelled) return;
            setLive(true);
            // Before the API's first answer there's no trip version to compare with; that answer brings it.
            if (confirmed.current === null) return;
            accept(parsePackingSnapshot(snapshot.data(), confirmed.current.tripVersion));
          },
          () => {
            if (!cancelled) setLive(false); // the page still works through the API, just not live
          },
        );
      } catch (err) {
        console.warn("Live packing list updates are unavailable:", err);
        if (!cancelled) setLive(false);
      }
    })();
    return () => {
      cancelled = true;
      unsubscribe?.();
      setLive(false);
    };
  }, [tripId, enabled, accept]);

  const run = useCallback(
    async (optimistic: ((list: PackingList) => PackingList) | null, call: () => Promise<PackingList>, failure: string) => {
      if (!tripId) return null;
      inFlight.current += 1;
      if (optimistic) setList((current) => (current ? optimistic(current) : current));
      try {
        const saved = await call();
        if (isNotOlder(saved, confirmed.current)) confirmed.current = saved;
        return saved;
      } catch (err) {
        setActionError(messageOf(err, failure));
        setActionErrorCode(err instanceof ApiError ? err.code : null);
        return null;
      } finally {
        inFlight.current -= 1;
        if (inFlight.current === 0) setList(confirmed.current);
      }
    },
    [tripId],
  );

  const generate = useCallback(async () => {
    if (!tripId) return null;
    setGenerating(true);
    try {
      const saved = await run(null, () => generatePackingList(tripId), "Couldn't suggest a packing list. Please try again.");
      return saved?.generation ?? null;
    } finally {
      setGenerating(false);
    }
  }, [run, tripId]);

  const add = useCallback(
    async (item: PackingItemInput) =>
      tripId !== null && (await run(null, () => addPackingItem(tripId, item), "Couldn't add that item.")) !== null,
    [run, tripId],
  );

  const update = useCallback(
    async (itemId: string, changes: Partial<PackingItemInput>) =>
      tripId !== null &&
      (await run(
        onItems((items) => items.map((i) => (i.id === itemId ? { ...i, ...changes } : i))),
        () => updatePackingItem(tripId, itemId, changes),
        "Couldn't save that change.",
      )) !== null,
    [run, tripId],
  );

  const remove = useCallback(
    async (itemId: string) =>
      tripId !== null &&
      (await run(
        onItems((items) => items.filter((i) => i.id !== itemId)),
        () => removePackingItem(tripId, itemId),
        "Couldn't remove that item.",
      )) !== null,
    [run, tripId],
  );

  const setPacked = useCallback(
    async (itemId: string, packed: boolean) => {
      if (tripId === null || myUid === null) return false;
      const at = new Date().toISOString();
      const saved = await run(
        onItems((items) => items.map((i) => (i.id === itemId ? withPacked(i, myUid, packed, at) : i))),
        () => setPackingItemPacked(tripId, itemId, packed),
        "Couldn't update that item.",
      );
      return saved !== null;
    },
    [run, tripId, myUid],
  );

  const removeMany = useCallback(
    async (itemIds: string[]) => {
      if (tripId === null || itemIds.length === 0) return false;
      const gone = new Set(itemIds);
      const saved = await run(
        onItems((items) => items.filter((i) => !gone.has(i.id))),
        () => removePackingItems(tripId, itemIds),
        "Couldn't remove those items.",
      );
      return saved !== null;
    },
    [run, tripId],
  );

  const addSection = useCallback(
    async (name: string) =>
      tripId !== null &&
      (await run(null, () => addPackingSection(tripId, name), "Couldn't make that section.")) !== null,
    [run, tripId],
  );

  const removeSection = useCallback(
    async (sectionKey: string) => {
      if (tripId === null) return false;
      const inSection = (item: PackingItem) =>
        sectionKey === UNASSIGNED_SECTION ? item.assignee === null : item.assignee === sectionKey;
      const saved = await run(
        (current) => ({
          ...current,
          items: current.items.filter((i) => !inSection(i)),
          sections: current.sections.filter((section) => section.id !== sectionKey),
        }),
        () => removePackingSection(tripId, sectionKey),
        sectionKey === EVERYONE ? "Couldn't clear the Everyone section." : "Couldn't delete that section.",
      );
      return saved !== null;
    },
    [run, tripId],
  );

  return {
    list,
    loading: Boolean(tripId && enabled) && loading,
    loadError,
    reload: () => setReloadKey((k) => k + 1),
    live,
    generating,
    generate,
    add,
    update,
    remove,
    setPacked,
    removeMany,
    addSection,
    removeSection,
    actionError,
    actionErrorCode,
    clearActionError: () => {
      setActionError(null);
      setActionErrorCode(null);
    },
  };
}
