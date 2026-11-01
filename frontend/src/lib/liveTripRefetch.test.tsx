import { act, renderHook } from "@testing-library/react";
import { StrictMode, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getTripWorkspace, rememberTripVersion } from "@/lib/api";
import { useLiveTrip } from "@/lib/useLiveTrip";

// The live-update loop end to end with the real api.ts: a version bump on live/state must cost exactly one
// GET /workspace and one listener, however often the page re-renders or StrictMode mounts it twice.
const snapshots: Array<(snap: unknown) => void> = [];
const unsubscribes: Array<ReturnType<typeof vi.fn>> = [];

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: () => ({}),
  onSnapshot: (_ref: unknown, next: (snap: unknown) => void) => {
    snapshots.push(next);
    const unsubscribe = vi.fn();
    unsubscribes.push(unsubscribe);
    return unsubscribe;
  },
}));

const live = (version: number) => ({ data: () => ({ version }) });
const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(1000); });

describe("live updates and GET /workspace", () => {
  const fetchMock = vi.fn();
  let tripId: string;
  let n = 0;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
    snapshots.length = 0;
    unsubscribes.length = 0;
    tripId = `trip-ws-${++n}`;
    rememberTripVersion(tripId, 3);
    // The backend answers with the trip at version 5.
    fetchMock.mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify({ trip: { id: tripId, version: 5 }, plan: {} }), { status: 200 })),
    );
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function mount(wrapper?: ({ children }: { children: ReactNode }) => ReactNode) {
    // Fresh option objects and callbacks on every render, as the page passes them.
    return renderHook(
      () =>
        useLiveTrip(tripId, {
          enabled: true,
          whenIdle: () => Promise.resolve(),
          refetch: async () => { await getTripWorkspace(tripId); },
          onAccessDenied: () => {},
          onRemoved: () => {},
        }),
      { wrapper },
    );
  }

  it("one bump is one refetch, and the refetch ends the 'newer version' state", async () => {
    const hook = mount();
    await settle();
    snapshots[0](live(5));
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toContain(`/trips/${tripId}/workspace`);

    hook.rerender();
    hook.rerender();
    snapshots[0](live(5)); // the same snapshot delivered again
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(snapshots).toHaveLength(1); // re-rendering never re-subscribes
  });

  it("StrictMode's double mount leaves one listener, and a bump is still one refetch", async () => {
    mount(({ children }) => <StrictMode>{children}</StrictMode>);
    await settle();
    const active = unsubscribes.filter((u) => u.mock.calls.length === 0);
    expect(active).toHaveLength(1);
    snapshots[snapshots.length - 1](live(5));
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("two reads asked for at the same moment share one request", async () => {
    const id = `trip-share-${n}`;
    fetchMock.mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify({ trip: { id, version: 1 }, plan: {} }), { status: 200 })),
    );
    const [a, b] = await Promise.all([getTripWorkspace(id), getTripWorkspace(id)]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(a).toBe(b);
    await getTripWorkspace(id); // not in flight any more: a fresh read
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
