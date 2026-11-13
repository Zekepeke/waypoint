"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  addPackingItem,
  generatePackingList,
  getPackingList,
  removePackingItem,
  setPackingItemPacked,
  updatePackingItem,
  withPacked,
  type PackingGeneration,
  type PackingItem,
  type PackingItemInput,
  type PackingList,
} from "@/lib/packing";

// The trip's packing list for the /packing page: loaded through the API, and changed through it. Each change shows at
// once and is replaced by the list the backend answers with (it always answers with the whole list); if the request
// fails, the list goes back to the last one the backend sent and `actionError` says why.

export interface PackingListState {
  list: PackingList | null;
  /** True until the first load finishes (or fails). */
  loading: boolean;
  /** Why the list couldn't be loaded (an ApiError with the status, for 403/404). */
  loadError: unknown;
  reload: () => void;
  generating: boolean;
  /** Suggest items from the itinerary; resolves with what changed, or null if it failed (see actionError). */
  generate: () => Promise<PackingGeneration | null>;
  add: (item: PackingItemInput) => Promise<boolean>;
  update: (itemId: string, changes: Partial<PackingItemInput>) => Promise<boolean>;
  remove: (itemId: string) => Promise<boolean>;
  setPacked: (itemId: string, packed: boolean) => Promise<boolean>;
  actionError: string | null;
  /** The API's error code for actionError, when there is one (NO_ITINERARY, INVALID_ASSIGNEE...). */
  actionErrorCode: string | null;
  clearActionError: () => void;
}

function messageOf(err: unknown, fallback: string): string {
  return err instanceof ApiError || err instanceof Error ? err.message || fallback : fallback;
}

export function usePackingList(tripId: string | null, myUid: string | null, enabled: boolean): PackingListState {
  const [list, setList] = useState<PackingList | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [generating, setGenerating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionErrorCode, setActionErrorCode] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  // The last list the backend sent: what a failed change goes back to.
  const confirmed = useRef<PackingList | null>(null);

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    void (async () => {
      setLoading(true);
      setLoadError(null);
      try {
        const loaded = await getPackingList(tripId);
        if (cancelled) return;
        confirmed.current = loaded;
        setList(loaded);
      } catch (err) {
        if (!cancelled) setLoadError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tripId, enabled, reloadKey]);

  const run = useCallback(
    async (optimistic: ((items: PackingItem[]) => PackingItem[]) | null, call: () => Promise<PackingList>, failure: string) => {
      if (!tripId) return null;
      if (optimistic) setList((current) => (current ? { ...current, items: optimistic(current.items) } : current));
      try {
        const saved = await call();
        confirmed.current = saved;
        setList(saved);
        return saved;
      } catch (err) {
        setList(confirmed.current);
        setActionError(messageOf(err, failure));
        setActionErrorCode(err instanceof ApiError ? err.code : null);
        return null;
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
        (items) => items.map((i) => (i.id === itemId ? { ...i, ...changes } : i)),
        () => updatePackingItem(tripId, itemId, changes),
        "Couldn't save that change.",
      )) !== null,
    [run, tripId],
  );

  const remove = useCallback(
    async (itemId: string) =>
      tripId !== null &&
      (await run(
        (items) => items.filter((i) => i.id !== itemId),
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
        (items) => items.map((i) => (i.id === itemId ? withPacked(i, myUid, packed, at) : i)),
        () => setPackingItemPacked(tripId, itemId, packed),
        "Couldn't update that item.",
      );
      return saved !== null;
    },
    [run, tripId, myUid],
  );

  return {
    list,
    loading: Boolean(tripId && enabled) && loading,
    loadError,
    reload: () => setReloadKey((k) => k + 1),
    generating,
    generate,
    add,
    update,
    remove,
    setPacked,
    actionError,
    actionErrorCode,
    clearActionError: () => {
      setActionError(null);
      setActionErrorCode(null);
    },
  };
}
