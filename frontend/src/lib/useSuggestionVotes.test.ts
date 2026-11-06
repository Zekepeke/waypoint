import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { sortByVotes, useSuggestionVotes, voteCount } from "@/lib/useSuggestionVotes";

// The trip's live/votes listener, driven by the tests, and the vote endpoint.
type Listener = { path: string[]; next: (snap: unknown) => void; error: (err: { code: string }) => void };
const listeners: Listener[] = [];
const voteOnSuggestion = vi.fn();

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => path,
  onSnapshot: (path: string[], next: Listener["next"], error: Listener["error"]) => {
    listeners.push({ path, next, error });
    return () => {};
  },
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  voteOnSuggestion: (...args: unknown[]) => voteOnSuggestion(...args),
}));

const push = (data: Record<string, unknown> | undefined) => act(() => listeners.at(-1)!.next({ data: () => data }));
const flush = () => act(async () => {});

async function mount(members?: string[]) {
  const hook = renderHook(() => useSuggestionVotes("trip-1", "me", true, members));
  await flush(); // the listener attaches after the SDK loads
  return hook;
}

describe("useSuggestionVotes", () => {
  beforeEach(() => {
    listeners.length = 0;
    voteOnSuggestion.mockReset();
  });

  it("listens to the trip's live/votes doc and shows everyone's votes", async () => {
    const { result } = await mount();
    expect(listeners[0].path).toEqual(["trips", "trip-1", "live", "votes"]);
    expect(result.current.loaded).toBe(false);

    await push({ votes: { wd_Q1: { me: "up", alex: "down" }, wd_Q2: { alex: "down" } } });

    expect(result.current.loaded).toBe(true);
    expect(result.current.votes).toEqual({ wd_Q1: { me: "up" } }); // anything but a vote for is dropped
  });

  it("counts only current members' votes", async () => {
    const { result } = await mount(["me", "alex"]);
    await push({ votes: { wd_Q1: { alex: "up", gone: "up" }, wd_Q2: { gone: "up" } } });
    expect(result.current.votes).toEqual({ wd_Q1: { alex: "up" } });
  });

  it("shows the caller's vote at once, then the saved votes", async () => {
    let resolve: (value: unknown) => void = () => {};
    voteOnSuggestion.mockReturnValue(new Promise((r) => (resolve = r)));
    const { result } = await mount();
    await push({ votes: { wd_Q1: { alex: "up" } } });

    let done: Promise<void> = Promise.resolve();
    act(() => {
      done = result.current.cast({ placeId: "wd_Q1", name: "Sagrada Família", latitude: 41.4, longitude: 2.17 }, "up").then(() => {});
    });
    expect(voteOnSuggestion).toHaveBeenCalledWith(
      "trip-1",
      { placeId: "wd_Q1", name: "Sagrada Família", latitude: 41.4, longitude: 2.17 },
      "up",
    );
    expect(result.current.votes.wd_Q1).toEqual({ alex: "up", me: "up" });

    await act(async () => {
      resolve({ votes: { wd_Q1: { alex: "up", me: "up" }, wd_Q3: { alex: "up" } } });
      await done;
    });
    expect(result.current.votes).toEqual({ wd_Q1: { alex: "up", me: "up" }, wd_Q3: { alex: "up" } });
  });

  it("takes a vote back, and drops a vote that failed to save", async () => {
    const { result } = await mount();
    await push({ votes: { wd_Q1: { me: "up" } } });

    voteOnSuggestion.mockRejectedValueOnce(new Error("offline"));
    await act(async () => {
      await expect(result.current.cast({ placeId: "wd_Q1" }, null)).rejects.toThrow("offline");
    });
    expect(result.current.votes).toEqual({ wd_Q1: { me: "up" } }); // back to what's stored

    voteOnSuggestion.mockResolvedValueOnce({ votes: {} });
    await act(async () => {
      await result.current.cast({ placeId: "wd_Q1" }, null);
    });
    expect(result.current.votes).toEqual({});
  });

  it("says which suggestions a majority picked, and hands back the vote's answer", async () => {
    const { result } = await mount();
    await push({ votes: { wd_Q1: { alex: "up" } }, picked: { wd_Q9: "osm_W9", bad: 3 } });
    expect(result.current.picked).toEqual({ wd_Q9: "osm_W9" });
    expect([...result.current.vetoed]).toEqual([]);

    await push({ votes: {}, picked: { wd_Q9: "osm_W9", wd_Q8: "osm_W8" }, vetoed: { osm_W9: true } });
    expect([...result.current.vetoed]).toEqual(["wd_Q9"]);

    const answer = {
      votes: { wd_Q1: { alex: "up", me: "up" } },
      picked: { wd_Q1: "osm_W1", wd_Q9: "osm_W9" },
      mustVisitAdded: { placeId: "osm_W1", name: "Sagrada Família", addedByVote: true },
    };
    voteOnSuggestion.mockResolvedValueOnce(answer);
    let returned: unknown;
    await act(async () => {
      returned = await result.current.cast({ placeId: "wd_Q1", name: "Sagrada Família" }, "up");
    });
    expect(returned).toEqual(answer);
    // The answer's picks are merged over what the listener had (it leaves out picks no longer on the list).
    expect(result.current.picked).toEqual({ wd_Q1: "osm_W1", wd_Q8: "osm_W8", wd_Q9: "osm_W9" });
  });

  it("doesn't listen when not enabled", async () => {
    renderHook(() => useSuggestionVotes("trip-1", "me", false));
    await flush();
    expect(listeners).toHaveLength(0);
  });
});

describe("sortByVotes", () => {
  const stops = [
    { name: "A", placeId: "a" },
    { name: "B", placeId: "b" },
    { name: "C", placeId: null },
    { name: "D", placeId: "d" },
    { name: "E", placeId: "e" },
  ];
  const votes = { b: { me: "up" as const }, d: { me: "up" as const, alex: "up" as const }, e: { alex: "up" as const } };

  it("puts the most-voted first and keeps the order of ties", () => {
    expect(sortByVotes(stops, votes, (s) => s.placeId).map((s) => s.name)).toEqual(["D", "B", "E", "A", "C"]);
  });

  it("leaves the order alone with no votes, without changing the list it was given", () => {
    const sorted = sortByVotes(stops, {}, (s) => s.placeId);
    expect(sorted.map((s) => s.name)).toEqual(["A", "B", "C", "D", "E"]);
    expect(sorted).not.toBe(stops);
  });

  it("counts a place's votes", () => {
    expect(voteCount(votes, "d")).toBe(2);
    expect(voteCount(votes, "a")).toBe(0);
    expect(voteCount(votes, null)).toBe(0);
  });
});
