import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import { rememberTripVersion } from "@/lib/api";
import { useLiveTrip, type LiveTripOptions } from "@/lib/useLiveTrip";

// One fake live/state listener at a time: tests push snapshots and errors through it.
type Listener = { next: (snap: unknown) => void; error: (err: { code: string }) => void; unsubscribe: ReturnType<typeof vi.fn> };
const listeners: Listener[] = [];
const watched: string[][] = [];

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => path,
  onSnapshot: (path: string[], next: Listener["next"], error: Listener["error"]) => {
    watched.push(path);
    const listener = { next, error, unsubscribe: vi.fn() };
    listeners.push(listener);
    return listener.unsubscribe;
  },
}));

const live = (version: number | null) => ({ data: () => (version === null ? undefined : { version }) });
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(400); });

describe("useLiveTrip", () => {
  let refetch: Mock<() => Promise<void>>;
  let whenIdle: Mock<() => Promise<void>>;
  let onAccessDenied: Mock<() => void>;
  let onRemoved: Mock<() => void>;
  let tripId: string;
  let n = 0;

  function options(overrides: Partial<LiveTripOptions> = {}): LiveTripOptions {
    return { enabled: true, whenIdle, refetch, onAccessDenied, onRemoved, ...overrides };
  }
  async function mount(overrides: Partial<LiveTripOptions> = {}) {
    const hook = renderHook((props: { id: string | null; opts: LiveTripOptions }) => useLiveTrip(props.id, props.opts), {
      initialProps: { id: tripId as string | null, opts: options(overrides) },
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    return hook;
  }

  beforeEach(() => {
    vi.useFakeTimers();
    listeners.length = 0;
    watched.length = 0;
    tripId = `trip-live-${++n}`;
    rememberTripVersion(tripId, 3);
    whenIdle = vi.fn<() => Promise<void>>(() => Promise.resolve());
    // A refetch that works: the loader remembers the version it got.
    refetch = vi.fn<() => Promise<void>>(() => { rememberTripVersion(tripId, 5); return Promise.resolve(); });
    onAccessDenied = vi.fn<() => void>();
    onRemoved = vi.fn<() => void>();
  });
  afterEach(() => vi.useRealTimers());

  it("listens to the trip's live/state only", async () => {
    await mount();
    expect(watched).toEqual([["trips", tripId, "live", "state"]]);
  });

  it("does not subscribe unless enabled (public and link viewers)", async () => {
    await mount({ enabled: false });
    expect(listeners).toHaveLength(0);
  });

  it("re-fetches when live/state is newer than the version this tab has", async () => {
    await mount();
    listeners[0].next(live(5));
    await flush();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("ignores its own saves (same version) and a trip with no live/state yet", async () => {
    await mount();
    listeners[0].next(live(3));
    listeners[0].next(live(null));
    await flush();
    expect(refetch).not.toHaveBeenCalled();
  });

  it("skips the re-fetch when the response to its own save catches up first", async () => {
    await mount();
    listeners[0].next(live(4));
    rememberTripVersion(tripId, 4); // the save's response lands before the settle delay ends
    await flush();
    expect(refetch).not.toHaveBeenCalled();
  });

  it("fetches another member's edit at once, and waits a moment only on its own (its save's answer may land first)", async () => {
    await mount({ myUid: "me" });
    listeners[0].next({ data: () => ({ version: 5, updatedBy: "ana" }) });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(refetch).toHaveBeenCalledTimes(1); // no pause

    listeners[0].next({ data: () => ({ version: 6, updatedBy: "me" }) });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(refetch).toHaveBeenCalledTimes(1); // its own edit: the settle pause first
    await flush();
    expect(refetch).toHaveBeenCalledTimes(2);
  });

  it("waits for pending saves before re-fetching", async () => {
    let finishSave!: () => void;
    whenIdle.mockImplementation(() => new Promise<void>((resolve) => { finishSave = resolve; }));
    await mount();
    listeners[0].next(live(5));
    await flush();
    expect(refetch).not.toHaveBeenCalled();
    finishSave();
    await flush();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("does not re-fetch again if the save that just settled brought the version up to date", async () => {
    let finishSave!: () => void;
    whenIdle.mockImplementation(() => new Promise<void>((resolve) => { finishSave = resolve; }));
    await mount();
    listeners[0].next(live(4));
    await flush();
    rememberTripVersion(tripId, 4);
    finishSave();
    await flush();
    expect(refetch).not.toHaveBeenCalled();
  });

  it("stops after a failed re-fetch and tries again on the next bump", async () => {
    refetch.mockImplementationOnce(() => Promise.resolve()); // version unchanged: it failed
    await mount();
    listeners[0].next(live(5));
    await flush();
    expect(refetch).toHaveBeenCalledTimes(1);
    listeners[0].next(live(6));
    await flush();
    expect(refetch).toHaveBeenCalledTimes(2);
  });

  it("re-checks a bump that arrived before the trip finished loading", async () => {
    const id = `trip-live-late-${n}`; // not loaded yet: no version known
    tripId = id;
    const hook = await mount();
    listeners[0].next(live(2));
    await flush();
    expect(refetch).not.toHaveBeenCalled();
    rememberTripVersion(id, 1); // the load lands on an older version
    hook.rerender({ id, opts: options({ shownVersion: 1 }) });
    await flush();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("treats permission-denied on the first read as no access", async () => {
    await mount();
    listeners[0].error({ code: "permission-denied" });
    expect(onAccessDenied).toHaveBeenCalledTimes(1);
    expect(onRemoved).not.toHaveBeenCalled();
  });

  it("treats permission-denied after it was working as being removed", async () => {
    await mount();
    listeners[0].next(live(3));
    listeners[0].error({ code: "permission-denied" });
    expect(onRemoved).toHaveBeenCalledTimes(1);
    expect(onAccessDenied).not.toHaveBeenCalled();
  });

  it("ignores other errors", async () => {
    await mount();
    listeners[0].error({ code: "unavailable" });
    expect(onAccessDenied).not.toHaveBeenCalled();
    expect(onRemoved).not.toHaveBeenCalled();
  });

  it("unsubscribes on unmount and when the trip changes", async () => {
    const hook = await mount();
    hook.rerender({ id: "other-trip", opts: options() });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(listeners[0].unsubscribe).toHaveBeenCalledTimes(1);
    expect(listeners).toHaveLength(2);
    hook.unmount();
    expect(listeners[1].unsubscribe).toHaveBeenCalledTimes(1);
  });

  it("does not re-fetch after unmount", async () => {
    const hook = await mount();
    listeners[0].next(live(5));
    hook.unmount();
    await flush();
    expect(refetch).not.toHaveBeenCalled();
  });
});
