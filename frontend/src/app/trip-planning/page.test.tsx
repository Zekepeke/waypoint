import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveTripOptions } from "@/lib/useLiveTrip";
import { currentTripVersion } from "@/lib/api";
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
// The flight card above the days as a stand-in: a button that picks the later of the trip's two flights.
vi.mock("@/components/planning/TripFlights", () => ({
  MainFlightCard: ({ onFlightSelect }: { onFlightSelect?: (f: unknown) => void }) => (
    <button type="button" onClick={() => onFlightSelect?.(LATER_FLIGHT)}>Pick the later flight</button>
  ),
  LegFlightCard: () => null,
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
let role: "owner" | "editor" | "viewer" | "visitor"; // visitor: not on the trip (a public one, opened from Browse Trips)
let version: number;
let nameResponse: () => Response;
let mustVisits: unknown[];
let finishedAt: string | null = null;
let suggestions: unknown[];
let hasPlan: boolean;
let planDays: string[]; // the saved plan's days; the trip runs 2026-11-02 to 2026-11-03
let pinnedStop: boolean; // day 1 has the pinned Concert (20:00-22:00) and the trip its pinned item
let flaggedItem: boolean; // the trip has a pinned item outside its dates (no stop)
let pinnedResponse: () => Response;
let generateResponse: () => Response;
let flightRoute: unknown = null; // the trip's flights, when a test gives it some

function flightLanding(id: string, arrivingAt: string) {
  const airport = (iata: string) => ({ iata, name: iata, latitude: 0, longitude: 0 });
  return {
    id, airline: "Iberia", flightNumber: id, originAirport: airport("ORD"), destinationAirport: airport("BCN"),
    durationText: "9h", stops: 0, isLive: true, waypoints: [], priceUsd: 700,
    segments: [{ origin: airport("ORD"), destination: airport("BCN"), airline: "Iberia", flightNumber: id,
                 departingAt: "2026-11-01T22:00:00", arrivingAt, duration: "9h" }],
  };
}
const EARLY_FLIGHT = flightLanding("IB1", "2026-11-02T09:00:00");
const LATER_FLIGHT = flightLanding("IB2", "2026-11-02T15:40:00");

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
    pinnedItems: [
      ...(pinnedStop ? [pinnedItem("p1", "2026-11-02", false)] : []),
      ...(flaggedItem ? [pinnedItem("p9", "2026-12-24", true)] : []),
    ],
    stops: [{ placeId: "osm_R1", name: "Barcelona", location: { lat: 41.38, lng: 2.17 } }],
    preferences: { budget: 1000 },
    mustVisit: mustVisits,
    finishedAt,
    flightRoute,
  };
  const activity = {
    placeId: "osm_N1", name: "Sagrada Família", category: "sights", startTime: "10:00", endTime: "11:30",
    location: { lat: 41.4, lng: 2.17 },
  };
  const plan = hasPlan
    ? {
        tripId: "trip-1", status: "complete", version, legs: [], stops: [], suggestions,
        days: planDays.map((date, i) => ({
          date, dayNumber: i + 1, activities: i === 0 ? [activity, ...(pinnedStop ? [CONCERT] : [])] : [],
        })),
      }
    : { tripId: "trip-1", status: "not_generated", version, legs: [], stops: [], suggestions: [], days: [] };
  return { trip, plan, route: null };
}
const CONCERT = {
  placeId: null, pinnedId: "p1", source: "pinned", name: "Concert", category: "event", startTime: "20:00",
  endTime: "22:00", location: { lat: 41.39, lng: 2.17 }, address: "Palau de la Música",
};
function pinnedItem(id: string, date: string, flagged: boolean) {
  return {
    id, title: id === "p1" ? "Concert" : "New Year show", date, startTime: "20:00", endTime: "22:00",
    venue: { name: "Palau de la Música", lat: 41.39, lng: 2.17 }, kind: "event", addedBy: "uid-1",
    addedAt: "2026-10-01T00:00:00Z", flagged,
  };
}
const EVENTS = {
  date: "2026-11-02", available: true, source: "fixture",
  events: [{
    id: "ev1", name: "Concert", url: "https://www.ticketmaster.com/event/ev1", image: null,
    venue: { name: "Palau de la Música", lat: 41.39, lng: 2.17 }, localDate: "2026-11-02", localTime: "20:00",
    timeTBA: false, classification: "music", priceRange: null,
  }],
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  // jsdom has no layout: the stand-ins the page's scrolling and observers need.
  Element.prototype.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } });
  live = null;
  flightRoute = null;
  mustVisits = [];
  finishedAt = null;
  suggestions = [];
  hasPlan = true;
  planDays = ["2026-11-02", "2026-11-03"];
  pinnedStop = false;
  flaggedItem = false;
  pinnedResponse = () => {
    pinnedStop = true;
    version += 1;
    return json({
      item: pinnedItem("p1", "2026-11-02", false), version,
      displaced: [{ placeId: "osm_N1", name: "Sagrada Família", startTime: "10:00", endTime: "11:30", reason: "suggested" }],
      warnings: ["No time for dinner before Concert (20:00)."],
    }, 201);
  };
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
    if (path === "/trips/trip-1/flight-route/select" && init?.method === "PUT") {
      const { optionIndex } = JSON.parse(init.body as string);
      const route = flightRoute as { options: unknown[] };
      version += 1;
      return Promise.resolve(json({ ...route, flight: route.options[optionIndex], picked: true, tripVersion: version }));
    }
    if (path === "/trips/trip-1/events") return Promise.resolve(json(EVENTS));
    if (path === "/trips/trip-1/pinned-items" && init?.method === "POST") return Promise.resolve(pinnedResponse());
    if (path === "/trips/trip-1/pinned-items/p1" && init?.method === "DELETE") {
      pinnedStop = false;
      version += 1;
      return Promise.resolve(json({ version }));
    }
    if (path.startsWith("/trips/trip-1/plan") && init?.method === "PUT") return Promise.resolve(json({ ...workspace().plan, version: version + 1 }));
    if (path === "/trips/trip-1/start" && init?.method === "POST") {
      return Promise.resolve(json({ ...workspace().trip, finishedAt: "2026-11-01T00:00:00Z", status: "traveling",
                                    currentDay: 1, completedDays: {}, version: version + 1 }));
    }
    if (path === "/trips/trip-1/finished" && init?.method === "PUT") {
      return Promise.resolve(json({ ...workspace().trip, finishedAt: "2026-11-01T00:00:00Z", version: version + 1 }));
    }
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
    // Members stays, in the Trip menu (list and Leave trip); the owner-only controls live behind Share.
    await userEvent.click(screen.getByRole("button", { name: "Trip tools" }));
    expect(screen.getByRole("menuitem", { name: /Members/ })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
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

  it("a member finds them on Additional Activities' Must-Visit tab (the header has no button for them)", async () => {
    mustVisits = [entry("a", "Colosseum"), entry("b", "Pantheon")];
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Open additional activities" }));
    expect(screen.queryByRole("button", { name: /^Must-visits/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Must-Visit/ }));
    expect(await screen.findByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
    expect(screen.getByText("Colosseum")).toBeInTheDocument();
    expect(screen.getByText("Pantheon")).toBeInTheDocument();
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


describe("group votes", () => {
  it("the vote that gives a place a majority puts it on the must-visit list at once, before the trip is fetched again", async () => {
    suggestions = [{ placeId: "osm_N2", name: "Park Güell", category: "nature", location: { lat: 41.41, lng: 2.15 },
                     score: 2.5, status: "suggested", rank: 1 }];
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url: string, init?: RequestInit) => {
      if (new URL(url).pathname === "/trips/trip-1/suggestion-votes" && init?.method === "PUT") {
        return Promise.resolve(json({
          votes: { osm_N2: { "uid-1": "up", other: "up" } }, picked: { osm_N2: "osm_N2" }, vetoed: [],
          mustVisitAdded: { placeId: "osm_N2", name: "Park Güell", id: "mv-1", addedBy: "uid-1",
                            addedByUsername: "traveler", addedByVote: true },
        }));
      }
      return usual(url, init);
    });
    const workspaceReads = () =>
      fetchMock.mock.calls.filter(([u]) => new URL(u).pathname === "/trips/trip-1/workspace").length;
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Open additional activities" }));
    const reads = workspaceReads();
    await userEvent.click(await screen.findByRole("button", { name: "Vote for Park Güell" }));
    await screen.findByText(/Park Güell has a majority vote/);
    await userEvent.click(screen.getByRole("button", { name: /Must-Visit/ }));
    expect(await screen.findByRole("heading", { name: "Must-visit places" })).toBeInTheDocument();
    expect(screen.getByText("Park Güell")).toBeInTheDocument();
    expect(workspaceReads()).toBe(reads); // shown from the vote's answer, not a fetch of the whole trip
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

  it("a removed activity goes straight to excluded: other members' edits wait for that save, not just the plan's", async () => {
    // The plan save moves the trip's version, so the live listener would fetch the trip again; done between the
    // two saves, that showed the place among the suggestions and not yet excluded.
    let answerPreferences: (() => void) | null = null;
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url: string, init?: RequestInit) => {
      if (new URL(url).pathname === "/trips/trip-1/preferences" && init?.method === "PUT") {
        return new Promise((resolve) => {
          answerPreferences = () => resolve(usual(url, init));
        });
      }
      return usual(url, init);
    });
    await openTrip("editor");
    await userEvent.click(await screen.findByRole("button", { name: "Remove Sagrada Família" }));
    await waitFor(() => expect(answerPreferences).not.toBeNull());
    let idle = false;
    void live!.whenIdle!().then(() => { idle = true; });
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(idle).toBe(false); // the exclusion is still saving
    expect(screen.queryByRole("button", { name: "Exclude Sagrada Família" })).not.toBeInTheDocument(); // not offered again
    answerPreferences!();
    await waitFor(() => expect(idle).toBe(true));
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

describe("events and pinned stops", () => {
  const eventsButton = () => screen.queryByRole("button", { name: /^Events near Day 1/ });
  const calls = (method: string, path: string) =>
    fetchMock.mock.calls.filter(([url, init]) => new URL(url as string).pathname === path && init?.method === method);

  it("offers Events on each day to owners and editors only", async () => {
    await openTrip("editor");
    expect(eventsButton()).toBeInTheDocument();
  });

  it("hides Events from a viewer on the trip", async () => {
    role = "viewer";
    render(<TripPlanningPage />);
    await screen.findByRole("heading", { name: "Sagrada Família" });
    expect(eventsButton()).toBeNull();
  });

  it("hides Events in a community trip opened from Browse Trips", async () => {
    role = "visitor";
    setPathname("/trip-planning", "id=trip-1&via=browse");
    render(<TripPlanningPage />);
    await screen.findByRole("button", { name: "Copy to My Trips" });
    expect(eventsButton()).toBeNull();
  });

  it("adds an event to the plan and says what changed", async () => {
    await openTrip("editor");
    await userEvent.click(eventsButton()!);
    const dialog = await screen.findByRole("dialog", { name: "Events nearby" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Add to plan" }));
    const known = currentTripVersion("trip-1");
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));

    const [[url, init]] = calls("POST", "/trips/trip-1/pinned-items");
    expect(new URL(url as string).searchParams.get("expectedVersion")).toBe(String(known));
    expect(JSON.parse(init!.body as string)).toMatchObject({
      title: "Concert", date: "2026-11-02", startTime: "20:00", endTime: "22:30",
      venue: { name: "Palau de la Música" }, sourceRef: { provider: "ticketmaster", id: "ev1" },
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Events nearby" })).toBeNull());
    expect(await screen.findByText(
      "Added Concert to the plan. Moved Sagrada Família to suggestions. No time for dinner before Concert (20:00).",
    )).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Concert" })).toBeInTheDocument();
  });

  it("shows a refusal inside the dialog and keeps it open", async () => {
    pinnedResponse = () => json({ error: { code: "venue_unreachable", field: null,
                                           message: "You'll be about 326 km away from Palau de la Música that day." } }, 422);
    await openTrip("editor");
    await userEvent.click(eventsButton()!);
    const dialog = await screen.findByRole("dialog", { name: "Events nearby" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Add to plan" }));
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You'll be about 326 km away from Palau de la Música that day.");
    expect(screen.getByRole("dialog", { name: "Events nearby" })).toBeInTheDocument();
  });

  it("shows a pinned stop as Pinned, with no drag and no time change, and removes it with its item", async () => {
    pinnedStop = true;
    await openTrip("editor");
    const tile = (await screen.findByRole("heading", { name: "Concert" })).closest("article")!;
    expect(tile).toHaveAttribute("draggable", "false");
    expect(within(tile).getByText("Pinned")).toBeInTheDocument();
    expect(within(tile).queryByRole("button", { name: /Change time/ })).toBeNull();
    expect(within(tile).queryByRole("button", { name: /^\d|PM|AM/ })).toBeNull(); // the time is only text
    const sagrada = screen.getByRole("heading", { name: "Sagrada Família" }).closest("article")!;
    expect(sagrada).toHaveAttribute("draggable", "true");

    const known = currentTripVersion("trip-1");
    await userEvent.click(within(tile).getByRole("button", { name: "Remove pinned event Concert" }));
    const [[url]] = calls("DELETE", "/trips/trip-1/pinned-items/p1");
    expect(new URL(url as string).searchParams.get("expectedVersion")).toBe(String(known));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Concert" })).toBeNull());
  });

  it("another member's add and remove show up without a refresh", async () => {
    await openTrip("editor");
    expect(screen.queryByRole("heading", { name: "Concert" })).toBeNull();
    pinnedStop = true; // someone else pinned it: the version moved and live/state told this page
    version += 1;
    await live!.refetch();
    expect(await screen.findByRole("heading", { name: "Concert" })).toBeInTheDocument();
    pinnedStop = false;
    version += 1;
    await live!.refetch();
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Concert" })).toBeNull());
  });

  it("lists a pinned event left outside the trip dates, with a way to remove it", async () => {
    flaggedItem = true;
    await openTrip("editor");
    const box = await screen.findByRole("region", { name: "Pinned events outside your trip dates" });
    expect(within(box).getByText("1 pinned event is outside your trip dates.")).toBeInTheDocument();
    expect(within(box).getByText("New Year show")).toBeInTheDocument();
    expect(within(box).getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });
});

describe("opening the planner", () => {
  afterEach(() => {
    delete (window as { matchMedia?: unknown }).matchMedia;
  });

  it("opens with the trip assistant closed, even on a wide screen; its pill opens it", async () => {
    window.matchMedia = vi.fn((query: string) => ({ matches: query === "(min-width: 768px)", media: query,
      addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
      onchange: null, dispatchEvent: vi.fn() })) as unknown as typeof window.matchMedia;
    await openTrip("owner");
    await userEvent.click(screen.getByRole("button", { name: "Open the trip assistant" }));
    expect(await screen.findByRole("button", { name: "Close the trip assistant" })).toBeInTheDocument();
  });

  it("has no buttons along the bottom of the itinerary: the calendar, packing list and budget are in the Trip menu", async () => {
    await openTrip("owner");
    expect(screen.queryByRole("button", { name: "View Calendar" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Trip tools" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Packing list/ }));
    expect(router.push).toHaveBeenCalledWith("/packing?id=trip-1");
  });
});

describe("starting the trip", () => {
  it("is offered to an editor at the far right of the header, asks first, then opens the trip on its first day", async () => {
    await openTrip("editor");
    const start = screen.getByRole("button", { name: "Start trip" });
    // After Version history, Members and Share: the last of the header's buttons.
    const row = start.parentElement as HTMLElement;
    expect(row.lastElementChild).toBe(start);
    await userEvent.click(start);
    const dialog = await screen.findByRole("dialog", { name: "Start the trip?" });
    expect(dialog).toHaveTextContent("opens on Day 1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Start trip" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/trip-album?id=trip-1"));
    const call = fetchMock.mock.calls.find(([url]) => new URL(url as string).pathname === "/trips/trip-1/start");
    expect((call?.[1] as RequestInit).method).toBe("POST");
  });

  it("can be put off", async () => {
    await openTrip("owner");
    await userEvent.click(screen.getByRole("button", { name: "Start trip" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep planning" }));
    expect(screen.queryByRole("dialog", { name: "Start the trip?" })).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/start"))).toBe(false);
  });

  it("isn't offered to someone who can only look at the trip", async () => {
    role = "visitor";
    render(<TripPlanningPage />);
    await screen.findByRole("button", { name: "Copy to My Trips" });
    expect(screen.queryByRole("button", { name: "Start trip" })).toBeNull();
  });

  it("sends the people on a finished trip to the trip and its album", async () => {
    finishedAt = "2026-11-01T00:00:00Z";
    role = "editor";
    render(<TripPlanningPage />);
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/trip-album?id=trip-1"));
  });
});



describe("picking another flight", () => {
  beforeEach(() => {
    flightRoute = { hasFlight: true, flight: EARLY_FLIGHT, options: [EARLY_FLIGHT, LATER_FLIGHT] };
    generateResponse = () => json({ tripId: "trip-1", days: [], warnings: [], plan: { ...workspace().plan, version } });
  });

  it("plans the days again around it when it lands at another time", async () => {
    await openTrip("editor");
    await userEvent.click(screen.getByRole("button", { name: "Pick the later flight" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) =>
      new URL(u as string).pathname === "/trips/trip-1/generate" && (i as RequestInit)?.method === "POST")).toBe(true));
    const paths = fetchMock.mock.calls.map(([u]) => new URL(u as string).pathname);
    expect(paths.indexOf("/trips/trip-1/flight-route/select")).toBeLessThan(paths.indexOf("/trips/trip-1/generate"));
    expect(await screen.findByText("Planned around your flight: it lands Mon, Nov 2 at 3:40 PM.")).toBeInTheDocument();
  });

  it("leaves the plan alone when the flight picked lands at the same time", async () => {
    flightRoute = { hasFlight: true, flight: LATER_FLIGHT, options: [EARLY_FLIGHT, LATER_FLIGHT] };
    await openTrip("editor");
    await userEvent.click(screen.getByRole("button", { name: "Pick the later flight" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) =>
      new URL(u as string).pathname === "/trips/trip-1/flight-route/select")).toBe(true));
    expect(fetchMock.mock.calls.some(([u]) => new URL(u as string).pathname === "/trips/trip-1/generate")).toBe(false);
  });
});


describe("the trip's flights in the plan", () => {
  it("shows the flight there on the day it lands, before the day's plans", async () => {
    const morning = { ...EARLY_FLIGHT, segments: [{ ...EARLY_FLIGHT.segments[0], departingAt: "2026-11-02T06:00:00" }] };
    flightRoute = { hasFlight: true, flight: morning, options: [morning] };
    await openTrip("editor");
    const before = await screen.findByTestId("day-flights-before");
    expect(before).toHaveTextContent("Flight ORD → BCN");
    // It comes before the day's first stop.
    const firstStop = screen.getAllByText("Sagrada Família")[0];
    expect(before.compareDocumentPosition(firstStop) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
