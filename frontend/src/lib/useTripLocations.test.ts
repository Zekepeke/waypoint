import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useTripLocations } from "@/lib/useTripLocations";

// The trip's live/state listener, driven by the tests, and the locations endpoint they count calls to.
type Listener = { next: (snap: unknown) => void; error: (err: { code: string }) => void };
const listeners: Listener[] = [];
const getTripLocations = vi.fn();

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => path,
  onSnapshot: (_path: string[], next: Listener["next"], error: Listener["error"]) => {
    listeners.push({ next, error });
    return () => {};
  },
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getTripLocations: (tripId: string) => getTripLocations(tripId),
}));

const ALEX = { userId: "alex", username: "alex", latitude: 1, longitude: 2, accuracy: null, updatedAt: null };
const state = (data: Record<string, unknown> | undefined) => ({ data: () => data });
const tick = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
// A snapshot from live/state, delivered as the SDK would: inside React's act, so the hook sees it at once.
const push = (listener: Listener, data: Record<string, unknown> | undefined) => act(() => listener.next(state(data)));

describe("useTripLocations", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    listeners.length = 0;
    getTripLocations.mockReset();
    getTripLocations.mockResolvedValue([ALEX]);
  });
  afterEach(() => vi.useRealTimers());

  async function mount() {
    const hook = renderHook(() => useTripLocations("trip-1", true));
    await tick();
    return hook;
  }

  it("doesn't poll while nobody shares", async () => {
    const hook = await mount();
    await push(listeners[0], { version: 3, sharing: 0 });
    await tick(120_000);
    expect(getTripLocations).not.toHaveBeenCalled();
    expect(hook.result.current).toEqual([]);
  });

  it("polls from the moment someone shares, every 30 s, and stops when they stop", async () => {
    const hook = await mount();
    await push(listeners[0], { version: 3, sharing: 0 });
    await tick();
    await push(listeners[0], { version: 3, sharing: 1 });
    await tick();
    expect(getTripLocations).toHaveBeenCalledTimes(1);
    expect(hook.result.current).toEqual([ALEX]);
    await tick(30_000);
    expect(getTripLocations).toHaveBeenCalledTimes(2);

    await push(listeners[0], { version: 3, sharing: 0 });
    await tick(120_000);
    expect(getTripLocations).toHaveBeenCalledTimes(2);
    expect(hook.result.current).toEqual([]); // gone at once, not on a next poll
  });

  it("polls as before when live/state doesn't say how many share (or can't be read)", async () => {
    await mount();
    await push(listeners[0], { version: 3 });
    await tick();
    expect(getTripLocations).toHaveBeenCalledTimes(1);

    getTripLocations.mockClear();
    renderHook(() => useTripLocations("trip-2", true));
    await tick();
    await act(() => listeners[1].error({ code: "unavailable" }));
    await tick();
    expect(getTripLocations).toHaveBeenCalledTimes(1);
  });

  it("waits for live/state before the first poll", async () => {
    await mount();
    await tick(5_000);
    expect(getTripLocations).not.toHaveBeenCalled();
  });
});
