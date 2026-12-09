import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FRESH_MS, HEARTBEAT_MS, SWEEP_MS, usePresence } from "@/lib/usePresence";

let snapshotNext: ((snap: unknown) => void) | null = null;
const unsubscribe = vi.fn();
const setDoc = vi.fn<(ref: string, data: unknown) => Promise<void>>(() => Promise.resolve());
const deleteDoc = vi.fn<(ref: string) => Promise<void>>(() => Promise.resolve());

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  collection: (_db: unknown, ...path: string[]) => path.join("/"),
  doc: (_db: unknown, ...path: string[]) => path.join("/"),
  serverTimestamp: () => "SERVER_TIME",
  setDoc: (ref: string, data: unknown) => setDoc(ref, data),
  deleteDoc: (ref: string) => deleteDoc(ref),
  onSnapshot: (_ref: unknown, next: (snap: unknown) => void) => {
    snapshotNext = next;
    return unsubscribe;
  },
}));

function snapshot(entries: Record<string, number>) {
  return {
    forEach: (fn: (entry: unknown) => void) =>
      Object.entries(entries).forEach(([id, at]) => fn({ id, data: () => ({ lastSeen: { toMillis: () => at } }) })),
  };
}
const NOW = Date.UTC(2026, 10, 1, 12, 0, 0);
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("usePresence", () => {
  beforeEach(() => {
    vi.useFakeTimers({ now: NOW });
    snapshotNext = null;
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  });
  afterEach(() => vi.useRealTimers());

  async function mount(enabled = true) {
    const hook = renderHook(() => usePresence("trip-1", "me", enabled));
    await advance(0);
    return hook;
  }

  it("does nothing unless enabled", async () => {
    await mount(false);
    expect(setDoc).not.toHaveBeenCalled();
    expect(snapshotNext).toBeNull();
  });

  it("writes only its own presence doc, with only lastSeen, on mount and every heartbeat", async () => {
    await mount();
    expect(setDoc).toHaveBeenCalledWith("trips/trip-1/presence/me", { lastSeen: "SERVER_TIME" });
    expect(setDoc).toHaveBeenCalledTimes(1);
    await advance(HEARTBEAT_MS);
    expect(setDoc).toHaveBeenCalledTimes(2);
    await advance(HEARTBEAT_MS);
    expect(setDoc).toHaveBeenCalledTimes(3);
  });

  it("leaves while the tab is hidden (its doc deleted, so the others see it at once) and is back when it's visible", async () => {
    await mount();
    setVisibility("hidden");
    expect(unsubscribe).toHaveBeenCalledTimes(1);
    expect(deleteDoc).toHaveBeenCalledWith("trips/trip-1/presence/me");
    await advance(HEARTBEAT_MS * 3);
    expect(setDoc).toHaveBeenCalledTimes(1);
    setVisibility("visible");
    expect(setDoc).toHaveBeenCalledTimes(2);
  });

  it("deletes its doc on unmount and on pagehide", async () => {
    const hook = await mount();
    window.dispatchEvent(new Event("pagehide"));
    expect(deleteDoc).toHaveBeenCalledWith("trips/trip-1/presence/me");
    deleteDoc.mockClear();
    hook.unmount();
    expect(deleteDoc).toHaveBeenCalledWith("trips/trip-1/presence/me");
    expect(unsubscribe).toHaveBeenCalled();
  });

  it("reports others seen within FRESH_MS, never me, and drops each within a sweep of going stale", async () => {
    const hook = await mount();
    act(() => snapshotNext!(snapshot({ me: NOW, ana: NOW - 5_000, bo: NOW - 20_000, old: NOW - FRESH_MS - 1_000 })));
    expect(hook.result.current).toEqual(["ana", "bo"]);

    await advance(FRESH_MS - 20_000); // bo's last heartbeat is just FRESH_MS old: still here
    expect(hook.result.current).toEqual(["ana", "bo"]);
    await advance(SWEEP_MS); // past it: bo drops off without a new snapshot; ana is still fresh
    expect(hook.result.current).toEqual(["ana"]);
    await advance(15_000 + SWEEP_MS); // and ana too
    expect(hook.result.current).toEqual([]);
  });

  it("a heartbeat still on its way (no time yet) is ignored until the server answers", async () => {
    const hook = await mount();
    act(() => snapshotNext!({ forEach: (fn: (e: unknown) => void) => fn({ id: "ana", data: () => ({ lastSeen: null }) }) }));
    expect(hook.result.current).toEqual([]);
  });
});
