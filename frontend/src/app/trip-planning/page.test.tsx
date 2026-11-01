import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveTripOptions } from "@/lib/useLiveTrip";
import { router, setPathname } from "@/test/navigation";

import TripPlanningPage from "./page";

// The trip page as a member sees it (Story 12): role badges and owner-only controls, the conflict toast on a 409,
// and what happens when the live listener is refused. The real api.ts talks to a fake backend through fetch; the
// map, the live listener and presence are stand-ins (useLiveTrip and usePresence have their own tests).

vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({
    firebaseUser: { uid: "uid-1", getIdToken: async () => "token" },
    profile: { userId: "uid-1", username: "traveler", email: "t@example.com", profilePictureUrl: null, authProvider: "password" },
    loading: false,
    needsProfile: false,
  }),
}));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("@/components/planning/PlanningMapArea", () => ({ default: () => null }));
vi.mock("@/components/TripMap", () => ({ default: () => null }));
vi.mock("@/lib/usePresence", () => ({ usePresence: () => [] }));

let live: LiveTripOptions | null = null;
vi.mock("@/lib/useLiveTrip", () => ({
  useLiveTrip: (_tripId: string | null, options: LiveTripOptions) => {
    live = options;
  },
}));

const fetchMock = vi.fn();
let role: "owner" | "editor";
let version: number;
let nameResponse: () => Response;

function member(r: string, username: string) {
  return { userId: "x", username, role: r, joinedAt: "2026-10-01T00:00:00Z", sharingLocation: false };
}
function workspace() {
  const trip = {
    id: "trip-1", name: "Barcelona", tripType: "destination", startDate: "2026-11-02", endDate: "2026-11-03",
    version, visibility: "private", isPublic: false,
    tripMembers: { "uid-1": member(role, "traveler"), other: member(role === "owner" ? "editor" : "owner", "friend") },
    stops: [{ placeId: "osm_R1", name: "Barcelona", location: { lat: 41.38, lng: 2.17 } }],
    preferences: { budget: 1000 },
  };
  const activity = {
    placeId: "osm_N1", name: "Sagrada Família", category: "sights", startTime: "10:00", endTime: "11:30",
    location: { lat: 41.4, lng: 2.17 },
  };
  const plan = {
    tripId: "trip-1", status: "complete", version, legs: [], stops: [], suggestions: [],
    days: [{ date: "2026-11-02", dayNumber: 1, activities: [activity] }],
  };
  return { trip, plan, route: null };
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  // jsdom has no layout: the stand-ins the page's scrolling and observers need.
  Element.prototype.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } });
  live = null;
  role = "editor";
  version = 4;
  nameResponse = () => json({ ...workspace().trip, name: "Renamed", version: version + 1 });
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    if (path === "/trips/trip-1/workspace") return Promise.resolve(json(workspace()));
    if (path === "/trips/trip-1/name" && init?.method === "PUT") return Promise.resolve(nameResponse());
    return Promise.resolve(json({ error: { code: "not_found", message: "nothing here" } }, 404));
  });
  setPathname("/trip-planning", "id=trip-1");
});

async function openTrip(as: "owner" | "editor") {
  role = as;
  render(<TripPlanningPage />);
  await screen.findByRole("button", { name: /Rename trip/ });
}

describe("role gating", () => {
  it("an editor sees the Editor badge, can read the members but not manage them", async () => {
    await openTrip("editor");
    expect(await screen.findByText("Editor")).toBeInTheDocument();
    expect(screen.queryByText("Owner")).toBeNull();
    // The Members button stays (list and Leave trip); the owner-only controls live behind Share.
    expect(screen.getByRole("button", { name: "Members" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Share" }));
    await screen.findByText("Export"); // the Share modal is open
    expect(screen.queryByRole("button", { name: "Manage members" })).toBeNull();
  });

  it("the owner sees the Owner badge and Manage members", async () => {
    await openTrip("owner");
    expect(await screen.findByText("Owner")).toBeInTheDocument();
    expect(screen.queryByText("Editor")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Share" }));
    expect(await screen.findByRole("button", { name: "Manage members" })).toBeInTheDocument();
  });
});

describe("a conflicting edit", () => {
  it("shows the conflict toast and loads the latest trip", async () => {
    await openTrip("editor");
    nameResponse = () => json({ error: { code: "trip_conflict", message: "stale", currentVersion: 6 } }, 409);
    await userEvent.click(screen.getByRole("button", { name: /Rename trip/ }));
    const input = await screen.findByRole("textbox", { name: "Trip name" });
    await userEvent.clear(input);
    await userEvent.type(input, "Mine{Enter}");

    const toast = await screen.findByRole("status");
    expect(toast).toHaveTextContent("This trip was just updated by someone else. Showing the latest version.");
    await waitFor(() =>
      expect(fetchMock.mock.calls.filter(([u]) => new URL(u).pathname === "/trips/trip-1/workspace")).toHaveLength(2),
    );
  });
});

describe("losing access", () => {
  it("shows the access-denied page when the live listener is refused on first load", async () => {
    await openTrip("editor");
    expect(live).not.toBeNull();
    live!.onAccessDenied();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("You don't have access to this trip")).toBeInTheDocument();
  });

  it("sends you to My Trips with a message when access is lost after it was working", async () => {
    await openTrip("editor");
    live!.onRemoved();
    expect(router.replace).toHaveBeenCalledWith("/trips");
    expect(sessionStorage.getItem("waypoint_flash_message")).toBe("You no longer have access to this trip.");
  });
});
