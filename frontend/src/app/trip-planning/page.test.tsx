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
const signIn = vi.hoisted(() => ({ signedIn: true }));
vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({
    firebaseUser: signIn.signedIn ? { uid: "uid-1", getIdToken: async () => "token" } : null,
    profile: { userId: "uid-1", username: "traveler", email: "t@example.com", profilePictureUrl: null, authProvider: "password" },
    loading: false,
    needsProfile: false,
  }),
}));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
// The map itself is a stand-in; the panels the page lays over it (Additional Activities, the assistant) are its children.
vi.mock("@/components/planning/PlanningMapArea", () => ({
  default: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/TripMap", () => ({ default: () => null }));
vi.mock("@/lib/usePresence", () => ({ usePresence: () => [] }));

let live: LiveTripOptions | null = null;
vi.mock("@/lib/useLiveTrip", () => ({
  useLiveTrip: (_tripId: string | null, options: LiveTripOptions) => {
    live = options;
  },
}));

const fetchMock = vi.fn();
let role: "owner" | "editor" | "visitor"; // visitor: not on the trip (a public one, opened from Browse Trips)
let version: number;
let nameResponse: () => Response;
let mustVisits: unknown[];
let suggestions: unknown[];
let hasPlan: boolean;
let planDays: string[]; // the saved plan's days; the trip runs 2026-11-02 to 2026-11-03
let generateResponse: () => Response;

function member(r: string, username: string) {
  return { userId: "x", username, role: r, joinedAt: "2026-10-01T00:00:00Z", sharingLocation: false };
}
function workspace() {
  const trip = {
    id: "trip-1", name: "Barcelona", tripType: "destination", startDate: "2026-11-02", endDate: "2026-11-03",
    version, visibility: role === "visitor" ? "public" : "private", isPublic: role === "visitor",
    tripMembers: role === "visitor"
      ? { other: member("owner", "friend") }
      : { "uid-1": member(role, "traveler"), other: member(role === "owner" ? "editor" : "owner", "friend") },
    stops: [{ placeId: "osm_R1", name: "Barcelona", location: { lat: 41.38, lng: 2.17 } }],
    preferences: { budget: 1000 },
    mustVisit: mustVisits,
  };
  const activity = {
    placeId: "osm_N1", name: "Sagrada Família", category: "sights", startTime: "10:00", endTime: "11:30",
    location: { lat: 41.4, lng: 2.17 },
  };
  const plan = hasPlan
    ? {
        tripId: "trip-1", status: "complete", version, legs: [], stops: [], suggestions,
        days: planDays.map((date, i) => ({ date, dayNumber: i + 1, activities: i === 0 ? [activity] : [] })),
      }
    : { tripId: "trip-1", status: "not_generated", version, legs: [], stops: [], suggestions: [], days: [] };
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
  mustVisits = [];
  suggestions = [];
  hasPlan = true;
  planDays = ["2026-11-02", "2026-11-03"];
  generateResponse = () => json({ error: { code: "plan_generation_failed", message: "We couldn't generate your plan. Try again." } }, 502);
  role = "editor";
  version = 4;
  nameResponse = () => json({ ...workspace().trip, name: "Renamed", version: version + 1 });
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    if (path === "/trips/trip-1/workspace") return Promise.resolve(json(workspace()));
    if (path === "/trips/trip-1/name" && init?.method === "PUT") return Promise.resolve(nameResponse());
    if (path === "/trips/trip-1/preferences" && init?.method === "PUT") {
      const changes = JSON.parse(init.body as string);
      return Promise.resolve(json({ ...workspace().trip, preferences: { budget: 1000, ...changes }, version: version + 1 }));
    }
    if (path === "/trips/trip-1/generate" && init?.method === "POST") return Promise.resolve(generateResponse());
    if (path.startsWith("/trips/trip-1/plan") && init?.method === "PUT") return Promise.resolve(json({ ...workspace().plan, version: version + 1 }));
    return Promise.resolve(json({ error: { code: "not_found", message: "nothing here" } }, 404));
  });
  setPathname("/trip-planning", "id=trip-1");
  signIn.signedIn = true;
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

describe("finding the must-visits", () => {
  const entry = (placeId: string, name: string) => ({
    placeId, name, id: `id-${placeId}`, addedBy: "uid-1", addedByUsername: "traveler",
  });

  it("a member gets a Must-visits (N) button in the header that opens the Must-visit tab", async () => {
    mustVisits = [entry("a", "Colosseum"), entry("b", "Pantheon")];
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Must-visits (2)" }));
    expect(await screen.findByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
    expect(screen.getByText("Colosseum")).toBeInTheDocument();
    expect(screen.getByText("Pantheon")).toBeInTheDocument();
  });

  it("opens the tab even when the Additional Activities panel is already open on another tab", async () => {
    await openTrip("owner");
    await userEvent.click(await screen.findByRole("button", { name: "Open additional activities" }));
    expect(screen.queryByRole("heading", { name: "Must-visit places" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Must-visits (0)" }));
    expect(await screen.findByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
    // Clicking again keeps it open rather than closing it.
    await userEvent.click(screen.getByRole("button", { name: "Must-visits (0)" }));
    expect(screen.getByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
  });

  it("'Add a place' with no matching suggestion offers Add as a must-visit, which searches for the typed text", async () => {
    await openTrip("editor");
    await userEvent.click(await screen.findByText(/\+ Add a place to Day 1/));
    await userEvent.type(await screen.findByRole("searchbox"), "Cafe de Flore");
    expect(screen.getByText(/This only searches the places suggested for this trip\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add as a must-visit" }));
    expect(await screen.findByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
    await waitFor(() => {
      const search = fetchMock.mock.calls.find(([u]) => new URL(u).pathname === "/locations/must-visit/search");
      expect(search).toBeDefined();
      expect(JSON.parse(search![1].body as string).q).toBe("cafe de flore"); // the picker searches in lower case
    });
    expect(screen.queryByRole("dialog", { name: /Add a place/ })).not.toBeInTheDocument(); // the picker closed
  });
});


describe("US1 AC5: activities are excluded from the planning page, without replanning", () => {
  const preferenceSaves = () =>
    fetchMock.mock.calls.filter(([u, init]) => new URL(u).pathname === "/trips/trip-1/preferences" && init?.method === "PUT");
  const generated = () => fetchMock.mock.calls.some(([u]) => new URL(u).pathname.endsWith("/generate"));

  it("a suggested activity is excluded from the suggestions list", async () => {
    suggestions = [{ placeId: "osm_N2", name: "Park Güell", category: "nature", location: { lat: 41.41, lng: 2.15 },
                     score: 2.5, status: "suggested", rank: 1 }];
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Open additional activities" }));
    await userEvent.click(await screen.findByRole("button", { name: "Exclude Park Güell" }));
    await waitFor(() => expect(preferenceSaves()).toHaveLength(1));
    const saved = JSON.parse(preferenceSaves()[0][1].body as string);
    expect(saved.excludedActivities.map((p: { placeId: string }) => p.placeId)).toEqual(["osm_N2"]);
    expect(screen.queryByRole("button", { name: "Exclude Park Güell" })).not.toBeInTheDocument();  // off the list
    expect(generated()).toBe(false);  // added to the list for later replans, not a replan now
  });

  it("an activity in the itinerary is taken out and excluded", async () => {
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Remove Sagrada Família" }));
    await waitFor(() => expect(preferenceSaves()).toHaveLength(1));
    const saved = JSON.parse(preferenceSaves()[0][1].body as string);
    expect(saved.excludedActivities.map((p: { name: string }) => p.name)).toEqual(["Sagrada Família"]);
    expect(generated()).toBe(false);
  });
});


describe("Copy to My Trips", () => {
  async function openAsVisitor() {
    role = "visitor";
    render(<TripPlanningPage />);
    return screen.findByRole("button", { name: "Copy to My Trips" });
  }

  it("is offered on a trip you aren't on, and opens the copy dialog", async () => {
    await userEvent.click(await openAsVisitor());
    expect(await screen.findByRole("dialog", { name: "Copy to My Trips" })).toBeInTheDocument();
    expect(screen.getByLabelText("Start date")).toBeInTheDocument();
  });

  it.each(["owner", "editor"] as const)("isn't offered on a trip you're on (%s)", async (as) => {
    await openTrip(as);
    expect(screen.queryByRole("button", { name: "Copy to My Trips" })).toBeNull();
  });

  it("asks someone signed out to sign in first, and comes back to the trip with the dialog open", async () => {
    signIn.signedIn = false;
    await userEvent.click(await openAsVisitor());
    expect(router.push).toHaveBeenCalledWith(
      `/login?next=${encodeURIComponent("/trip-planning?id=trip-1&copy=1")}`,
    );
    expect(screen.queryByRole("dialog", { name: "Copy to My Trips" })).toBeNull();
  });

  it("opens the dialog by itself on the way back from signing in", async () => {
    setPathname("/trip-planning", "id=trip-1&copy=1");
    await openAsVisitor();
    expect(await screen.findByRole("dialog", { name: "Copy to My Trips" })).toBeInTheDocument();
  });

  it("shows a visitor no save status, and a Share that's only the link", async () => {
    await userEvent.click(await openAsVisitor());
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText(/saved to cloud|save to cloud|saving to cloud/i)).toBeNull();
    expect(screen.queryByText("Route Updated")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Share" }));
    expect(await screen.findByRole("button", { name: /Copy Link/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Export" })).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
  });
});

describe("a community trip opened from Browse Trips", () => {
  async function openAsVisitor(search: string) {
    role = "visitor";
    setPathname("/trip-planning", search);
    render(<TripPlanningPage />);
    await screen.findByRole("button", { name: "Copy to My Trips" });
  }

  it("leaves out the traveler count", async () => {
    await openAsVisitor("id=trip-1&via=browse");
    expect(screen.queryByText(/\d+ travelers?/)).toBeNull();
  });

  it("keeps it on a trip opened from a share link", async () => {
    await openAsVisitor("id=trip-1");
    expect(screen.getByText(/1 traveler/)).toBeInTheDocument();
  });

  it("keeps where it came from through signing in to copy it", async () => {
    signIn.signedIn = false;
    await openAsVisitor("id=trip-1&via=browse");
    await userEvent.click(screen.getByRole("button", { name: "Copy to My Trips" }));
    expect(router.push).toHaveBeenCalledWith(
      `/login?next=${encodeURIComponent("/trip-planning?id=trip-1&via=browse&copy=1")}`,
    );
  });
});

describe("someone who can only look at the trip", () => {
  async function openAs(as: "visitor" | "editor") {
    role = as;
    render(<TripPlanningPage />);
    await screen.findByRole("heading", { name: "Sagrada Família" });
  }

  it("gets no planning controls: no Additional Activities, a time that's only text, nothing to remove", async () => {
    await openAs("visitor");
    expect(screen.queryByRole("button", { name: "Open additional activities" })).toBeNull();
    expect(screen.queryByRole("button", { name: /10:00/ })).toBeNull();
    expect(screen.getAllByText(/10:00/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Remove Sagrada Família" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Change time of Sagrada Família" })).toBeNull();
  });

  it("is unlike an editor's, who has them all", async () => {
    await openAs("editor");
    expect(screen.getByRole("button", { name: "Open additional activities" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /10:00/ }).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Remove Sagrada Família" })).toBeInTheDocument();
  });
});

describe("a plan that can't be generated", () => {
  const generateCalls = () => fetchMock.mock.calls.filter(([url]) => new URL(url as string).pathname === "/trips/trip-1/generate");

  it("says so on a trip with no plan yet, and Try again makes the plan", async () => {
    hasPlan = false;
    await openTrip("editor");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't generate your plan. Try again.");
    expect(generateCalls()).toHaveLength(1);

    generateResponse = () => {
      hasPlan = true;
      version += 1;
      return json({ tripId: "trip-1", warnings: [], plan: workspace().plan });
    };
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    await waitFor(() => expect(screen.queryByText("We couldn't generate your plan. Try again.")).toBeNull());
    expect(generateCalls()).toHaveLength(2);
    expect((await screen.findAllByText("Sagrada Família")).length).toBeGreaterThan(0);
  });

  it("keeps offering Try again while it still fails", async () => {
    hasPlan = false;
    await openTrip("editor");
    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(generateCalls()).toHaveLength(2));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("offers Try again when the saved plan's days don't match the trip's dates, and replans", async () => {
    planDays = ["2026-10-30", "2026-10-31"]; // the dates moved but the replan that should have followed didn't happen
    await openTrip("editor");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your plan doesn't match your trip dates. Try again to update it.");

    generateResponse = () => {
      planDays = ["2026-11-02", "2026-11-03"];
      version += 1;
      return json({ tripId: "trip-1", warnings: [], plan: workspace().plan });
    };
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    await waitFor(() => expect(screen.queryByText(/doesn't match your trip dates/)).toBeNull());
    expect(generateCalls()).toHaveLength(1);
  });
});
