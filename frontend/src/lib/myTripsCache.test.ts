import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listTrips } from "@/lib/api";
import { auth } from "@/lib/firebase";
import {
  clearCachedTripLists,
  loadTripList,
  prefetchTripList,
  readCachedTripList,
  writeCachedTripList,
} from "@/lib/myTripsCache";

vi.mock("@/lib/api", () => ({ listTrips: vi.fn() }));

const signIn = (uid: string | null) => {
  (auth as { currentUser: { uid: string } | null }).currentUser = uid ? { uid } : null;
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(listTrips).mockResolvedValue([]);
});

afterEach(() => {
  signIn(null);
  vi.useRealTimers();
  // Hand any warm request to a call, so it doesn't leak into the next test.
  void loadTripList().catch(() => undefined);
});

describe("saved trip list", () => {
  it("reads back what was written, per user", () => {
    writeCachedTripList("uid-1", [{ id: "a" }]);
    expect(readCachedTripList("uid-1")).toEqual([{ id: "a" }]);
    expect(readCachedTripList("uid-2")).toBeNull();
    expect(readCachedTripList(undefined)).toBeNull();
  });

  it("ignores a list older than a week, and a corrupt one", () => {
    vi.useFakeTimers();
    writeCachedTripList("uid-1", [{ id: "a" }]);
    vi.advanceTimersByTime(8 * 24 * 60 * 60 * 1000);
    expect(readCachedTripList("uid-1")).toBeNull();
    localStorage.setItem("waypoint_my_trips:uid-2", "{not json");
    expect(readCachedTripList("uid-2")).toBeNull();
  });

  it("clears every user's list and nothing else", () => {
    writeCachedTripList("uid-1", []);
    writeCachedTripList("uid-2", []);
    localStorage.setItem("other", "kept");
    clearCachedTripLists();
    expect(localStorage.getItem("waypoint_my_trips:uid-1")).toBeNull();
    expect(localStorage.getItem("waypoint_my_trips:uid-2")).toBeNull();
    expect(localStorage.getItem("other")).toBe("kept");
  });
});

describe("prefetch", () => {
  it("hands the page the request the nav started, once", async () => {
    signIn("uid-1");
    prefetchTripList();
    prefetchTripList(); // a second hover moments later doesn't ask again
    expect(listTrips).toHaveBeenCalledTimes(1);
    await loadTripList();
    expect(listTrips).toHaveBeenCalledTimes(1);
    await loadTripList(); // used up: the next load asks afresh
    expect(listTrips).toHaveBeenCalledTimes(2);
  });

  it("does nothing when signed out", () => {
    prefetchTripList();
    expect(listTrips).not.toHaveBeenCalled();
  });

  it("does not hand one user's request to another", async () => {
    signIn("uid-1");
    prefetchTripList();
    signIn("uid-2");
    await loadTripList();
    expect(listTrips).toHaveBeenCalledTimes(2);
  });

  it("asks again when the warm request failed", async () => {
    signIn("uid-1");
    vi.mocked(listTrips).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([]);
    prefetchTripList();
    await expect(loadTripList()).resolves.toEqual([]);
    expect(listTrips).toHaveBeenCalledTimes(2);
  });
});
