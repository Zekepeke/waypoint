import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { isNotOlder, parsePackingSnapshot, type PackingItem, type PackingList } from "@/lib/packing";
import { usePackingList } from "@/lib/usePackingList";

// The trip's live/packing listener, driven by the tests, and the packing endpoints.
type Listener = { path: string[]; next: (snap: unknown) => void; error: (err: unknown) => void };
const listeners: Listener[] = [];
const getPackingList = vi.fn();
const setPackingItemPacked = vi.fn();

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => path,
  onSnapshot: (path: string[], next: Listener["next"], error: Listener["error"]) => {
    listeners.push({ path, next, error });
    return () => {};
  },
}));
vi.mock("@/lib/packing", async (original) => ({
  ...(await original<typeof import("@/lib/packing")>()),
  getPackingList: (...args: unknown[]) => getPackingList(...args),
  setPackingItemPacked: (...args: unknown[]) => setPackingItemPacked(...args),
}));

/** A Firestore Timestamp stand-in. */
const ts = (iso: string) => ({ toDate: () => new Date(iso) });

function item(id: string, fields: Partial<PackingItem> = {}): PackingItem {
  return { id, name: id, category: "Gear", quantity: 1, source: "suggested", assignee: "everyone", packedBy: {}, ...fields };
}

function apiList(updatedAt: string, items: PackingItem[]): PackingList {
  return { items, sections: [], generatedAt: updatedAt, generatedForVersion: 3, tripVersion: 3, updatedAt, stale: false };
}

/** The live doc, as the backend writes it. */
function liveDoc(updatedAt: string, items: Record<string, Record<string, unknown>>) {
  return { items, generatedAt: ts(updatedAt), generatedForVersion: 3, updatedAt: ts(updatedAt) };
}

const push = (data: Record<string, unknown> | undefined) => act(() => listeners.at(-1)!.next({ data: () => data }));
const flush = () => act(async () => {});

async function mount() {
  const hook = renderHook(() => usePackingList("trip-1", "me", true));
  await flush(); // the API answers and the listener attaches after the SDK loads
  return hook;
}

describe("parsePackingSnapshot", () => {
  it("reads the live doc the way the API answers, sorted by category, suggestion order and time added", () => {
    const list = parsePackingSnapshot(
      {
        items: {
          c_1: { name: "Camera", category: "Electronics", quantity: 1, source: "custom", sort: 99, createdAt: ts("2026-07-02T00:00:00Z") },
          s_socks: { name: "Socks", category: "Clothing", quantity: 4, source: "suggested", sort: 2, assignee: "everyone",
            packedBy: { me: ts("2026-07-03T00:00:00Z"), junk: 5 }, reason: "One for each day" },
          s_underwear: { name: "Underwear", category: "Clothing", quantity: 4, source: "suggested", sort: 1 },
          broken: { category: "Gear" }, // no name: skipped
          weird: { name: "Thing", category: "Snacks", quantity: -2 }, // unknown category and bad quantity: defaults
        },
        generatedForVersion: 2,
        updatedAt: ts("2026-07-03T00:00:00Z"),
      },
      5,
    );
    expect(list.items.map((i) => i.id)).toEqual(["s_underwear", "s_socks", "c_1", "weird"]);
    expect(list.items[1]).toMatchObject({ quantity: 4, assignee: "everyone", packedBy: { me: "2026-07-03T00:00:00.000Z" } });
    expect(list.items[3]).toMatchObject({ category: "Misc", quantity: 1, source: "custom" });
    expect(list.stale).toBe(true); // the trip (v5) moved on since the suggestions (v2)
    expect(list.updatedAt).toBe("2026-07-03T00:00:00.000Z");
  });

  it("reads a missing doc as an empty list", () => {
    expect(parsePackingSnapshot(undefined, 1)).toMatchObject({ items: [], sections: [], generatedAt: null, stale: false });
  });

  it("reads the group's own sections in the order they were made", () => {
    const list = parsePackingSnapshot(
      {
        sections: {
          g_car: { name: "Car stuff", sort: 1, createdBy: "ana" },
          g_camera: { name: "Camera gear", sort: 0 },
          g_broken: { sort: 2 }, // no name: skipped
        },
      },
      1,
    );
    expect(list.sections).toEqual([
      { id: "g_camera", name: "Camera gear", createdBy: null },
      { id: "g_car", name: "Car stuff", createdBy: "ana" },
    ]);
  });

  it("compares lists by when they last changed", () => {
    const older = apiList("2026-07-01T00:00:00Z", []);
    const newer = apiList("2026-07-02T00:00:00Z", []);
    expect(isNotOlder(newer, older)).toBe(true);
    expect(isNotOlder(older, newer)).toBe(false);
    expect(isNotOlder(older, null)).toBe(true);
  });
});

describe("usePackingList", () => {
  beforeEach(() => {
    listeners.length = 0;
    getPackingList.mockReset();
    setPackingItemPacked.mockReset();
  });

  it("loads through the API, then shows other members' changes live", async () => {
    getPackingList.mockResolvedValue(apiList("2026-07-01T00:00:00Z", [item("s_umbrella")]));
    const { result } = await mount();
    expect(listeners[0].path).toEqual(["trips", "trip-1", "live", "packing"]);
    expect(result.current.list?.items.map((i) => i.id)).toEqual(["s_umbrella"]);

    // someone else adds an item
    await push(liveDoc("2026-07-01T00:01:00Z", {
      s_umbrella: { name: "s_umbrella", category: "Gear", source: "suggested", assignee: "everyone" },
      c_1: { name: "Board games", category: "Misc", source: "custom", sort: 99 },
    }));
    expect(result.current.live).toBe(true);
    expect(result.current.list?.items.map((i) => i.name)).toEqual(["s_umbrella", "Board games"]);
  });

  it("drops a snapshot older than the list it already has", async () => {
    getPackingList.mockResolvedValue(apiList("2026-07-01T00:05:00Z", [item("s_umbrella")]));
    const { result } = await mount();
    await push(liveDoc("2026-07-01T00:00:00Z", {}));
    expect(result.current.list?.items.map((i) => i.id)).toEqual(["s_umbrella"]);
  });

  it("shows a check-off at once, holds snapshots while it's saving, then shows the newest list", async () => {
    getPackingList.mockResolvedValue(apiList("2026-07-01T00:00:00Z", [item("s_umbrella"), item("s_hat")]));
    let resolve: (value: PackingList) => void = () => {};
    setPackingItemPacked.mockReturnValue(new Promise<PackingList>((r) => (resolve = r)));
    const { result } = await mount();

    let done: Promise<boolean> = Promise.resolve(false);
    act(() => {
      done = result.current.setPacked("s_umbrella", true);
    });
    expect(setPackingItemPacked).toHaveBeenCalledWith("trip-1", "s_umbrella", true);
    expect(Object.keys(result.current.list!.items[0].packedBy)).toEqual(["me"]);

    // another member's change arrives mid-save: kept, but the screen doesn't jump
    await push(liveDoc("2026-07-01T00:00:30Z", {
      s_umbrella: { name: "s_umbrella", category: "Gear", source: "suggested", assignee: "everyone" },
      s_hat: { name: "s_hat", category: "Gear", source: "suggested", assignee: "everyone", packedBy: { ana: ts("2026-07-01T00:00:30Z") } },
    }));
    expect(Object.keys(result.current.list!.items[0].packedBy)).toEqual(["me"]);

    await act(async () => {
      resolve(apiList("2026-07-01T00:01:00Z", [
        item("s_umbrella", { packedBy: { me: "2026-07-01T00:01:00Z" } }),
        item("s_hat", { packedBy: { ana: "2026-07-01T00:00:30Z" } }),
      ]));
      await done;
    });
    expect(result.current.list!.items.map((i) => Object.keys(i.packedBy))).toEqual([["me"], ["ana"]]);
  });

  it("goes back to the last saved list when a change fails, and says why", async () => {
    getPackingList.mockResolvedValue(apiList("2026-07-01T00:00:00Z", [item("s_umbrella")]));
    setPackingItemPacked.mockRejectedValue(new ApiError(403, "not_a_member", "You are not a member of this trip."));
    const { result } = await mount();

    let ok = true;
    await act(async () => {
      ok = await result.current.setPacked("s_umbrella", true);
    });
    expect(ok).toBe(false);
    expect(result.current.list!.items[0].packedBy).toEqual({});
    expect(result.current.actionError).toBe("You are not a member of this trip.");
    expect(result.current.actionErrorCode).toBe("not_a_member");
  });

  it("reports a list it can't load", async () => {
    getPackingList.mockRejectedValue(new ApiError(403, "not_a_member", "No."));
    const { result } = await mount();
    expect(result.current.loading).toBe(false);
    expect(result.current.loadError).toBeInstanceOf(ApiError);
  });
});
