import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import TripShelf from "@/components/landing/TripShelf";
import type { BrowseTrip } from "@/lib/api";

const api = vi.hoisted(() => ({ listBrowseTrips: vi.fn(), browseSuggested: vi.fn() }));
vi.mock("@/lib/api", () => api);
const auth = vi.hoisted(() => ({ user: null as { uid: string } | null }));
vi.mock("@/context/AuthContext", () => ({ useAuth: () => ({ firebaseUser: auth.user, loading: false }) }));

const trip = (id: string, overrides: Partial<BrowseTrip> = {}): BrowseTrip => ({
  id,
  name: id,
  tripType: "destination",
  startDate: "2026-06-01",
  endDate: "2026-06-05",
  destinationSummary: "Lisbon, Portugal",
  ownerUsername: "maria",
  pace: "moderate",
  styles: ["museums"],
  updatedAt: "2026-05-01T00:00:00Z",
  ...overrides,
});

const LISTED = [
  trip("Lisbon Tiles", { description: "Five days of tiles and tarts." }),
  trip("West Coast Drive", {
    tripType: "road_trip",
    destinationSummary: "San Diego, CA, United States of America → Seattle, WA, United States of America",
    startDate: "2026-07-01",
    endDate: "2026-07-02",
  }),
  trip("Kyoto Weekend", { destinationSummary: "Kyoto, Japan", endDate: "2026-06-02" }),
];
const noop = () => {};
const filters = { region: "all", style: "all" as const, duration: "all" };

beforeEach(() => {
  api.listBrowseTrips.mockReset();
  api.browseSuggested.mockReset();
  auth.user = null;
  // jsdom has no scrolling.
  Element.prototype.scrollTo = vi.fn();
  Element.prototype.scrollBy = vi.fn();
  window.matchMedia = vi.fn().mockReturnValue({ matches: false }) as unknown as typeof window.matchMedia;
  window.IntersectionObserver = class {
    observe() {}
    disconnect() {}
    unobserve() {}
    takeRecords() { return []; }
  } as unknown as typeof IntersectionObserver;
});

const renderShelf = (f = filters) => render(<TripShelf filters={f} setStyle={noop} clearFilters={noop} />);

describe("TripShelf: travelers' trips only", () => {
  it("shows placeholders while the trips load, then a card per listed trip", async () => {
    let resolve: (t: BrowseTrip[]) => void = noop;
    api.listBrowseTrips.mockReturnValue(new Promise((r) => (resolve = r)));
    renderShelf();
    expect(screen.getByRole("list", { name: "Travelers' trips" })).toHaveAttribute("aria-busy", "true");

    await act(async () => resolve(LISTED));
    expect(screen.getByRole("list", { name: "Travelers' trips" })).toHaveAttribute("aria-busy", "false");
    expect(screen.getAllByRole("link", { name: /Lisbon Tiles|West Coast Drive|Kyoto Weekend/ })).toHaveLength(3);
  });

  it("has no premade (hardcoded) trips", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    await screen.findByRole("link", { name: /Lisbon Tiles/ });
    expect(screen.queryByText(/Five days in Lisbon|Pacific Coast Highway/)).not.toBeInTheDocument();
  });

  it("shortens where a trip goes and shows its description", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    const drive = await screen.findByRole("link", { name: /West Coast Drive/ });
    expect(within(drive).getByText("San Diego → Seattle")).toBeInTheDocument();
    expect(drive).toHaveAttribute("href", "/trip-preview?id=West%20Coast%20Drive");
    const lisbon = screen.getByRole("link", { name: /Lisbon Tiles/ });
    expect(within(lisbon).getByText("Five days of tiles and tarts.")).toBeInTheDocument();
  });

  it("filters by region and by length", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    const { unmount } = renderShelf({ ...filters, region: "asia" });
    expect(await screen.findByRole("link", { name: /Kyoto Weekend/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Lisbon Tiles/ })).not.toBeInTheDocument();
    unmount();

    renderShelf({ ...filters, duration: "weekend" });
    expect(await screen.findByRole("link", { name: /Kyoto Weekend/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /West Coast Drive/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Lisbon Tiles/ })).not.toBeInTheDocument();
  });

  it("shows a calm fallback when the trips can't load, and retries", async () => {
    api.listBrowseTrips.mockRejectedValueOnce(new Error("503")).mockResolvedValueOnce(LISTED);
    vi.spyOn(console, "warn").mockImplementation(noop);
    renderShelf();
    const note = await screen.findByRole("status");
    expect(within(note).getByText("Trips aren't loading right now")).toBeInTheDocument();
    await userEvent.click(within(note).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: /Lisbon Tiles/ })).toBeInTheDocument();
    expect(api.listBrowseTrips).toHaveBeenCalledTimes(2);
  });

  it("says there are no shared trips yet when none are listed", async () => {
    api.listBrowseTrips.mockResolvedValue([]);
    renderShelf();
    expect(await screen.findByText("No shared trips yet")).toBeInTheDocument();
  });

  it("asks for only as many trips as it shows", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    await waitFor(() => expect(api.listBrowseTrips).toHaveBeenCalledWith(12));
  });

  it("says no trips match when filters rule out every listed trip", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf({ ...filters, region: "oceania" });
    expect(await screen.findByText("No trips match those filters")).toBeInTheDocument();
  });

  it("labels Waypoint_Originals' trips as curated and everyone else's as community", async () => {
    api.listBrowseTrips.mockResolvedValue([
      trip("Team Lisbon", { ownerUsername: "Waypoint_Originals" }),
      trip("Maria's Lisbon", { ownerUsername: "maria" }),
    ]);
    renderShelf();
    const curated = await screen.findByRole("link", { name: /Team Lisbon/ });
    expect(within(curated).getByText("Curated by Waypoint")).toBeInTheDocument();
    expect(within(curated).getByText(/· Curated trip$/)).toBeInTheDocument();
    const community = screen.getByRole("link", { name: /Maria's Lisbon/ });
    expect(within(community).getByText("Shared by a traveler")).toBeInTheDocument();
    expect(within(community).getByText(/· Community trip$/)).toBeInTheDocument();
  });

  it("ends every card with View itinerary", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    await screen.findByRole("link", { name: /Lisbon Tiles/ });
    for (const card of screen.getAllByRole("link", { name: /Lisbon Tiles|West Coast Drive|Kyoto Weekend/ })) {
      const cta = within(card).getByText("View itinerary");
      expect(cta.parentElement?.lastElementChild).toBe(cta); // last in the card's body, pinned to its bottom
    }
  });

  it("links to Browse Trips, where the shelf's trips (and more) are", async () => {
    api.listBrowseTrips.mockResolvedValue([]);
    renderShelf();
    expect(screen.getByRole("link", { name: "Browse the full collection" })).toHaveAttribute("href", "/browse");
  });
});

describe("TripShelf: a signed-in traveler's suggestions", () => {
  const SUGGESTED = [trip("Porto Food Week", { styles: ["food"] }), trip("Seville Tapas")];

  it("mirrors their Suggested for You when there's enough to suggest from", async () => {
    auth.user = { uid: "me" };
    api.browseSuggested.mockResolvedValue({
      items: SUGGESTED.map((t) => ({ trip: t, reason: "Because you like food" })), nextOffset: null, why: null,
    });
    renderShelf();
    expect(await screen.findByRole("link", { name: /Porto Food Week/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Seville Tapas/ })).toBeInTheDocument();
    expect(screen.getByText("Suggested for you")).toBeInTheDocument();
    expect(api.listBrowseTrips).not.toHaveBeenCalled();
  });

  it.each(["no_taste", "no_match"] as const)(
    "shows the newest listed trips when there's too little to suggest from (%s)",
    async (why) => {
      auth.user = { uid: "me" };
      api.browseSuggested.mockResolvedValue({ items: [{ trip: trip("Stand-in"), reason: "" }], nextOffset: null, why });
      api.listBrowseTrips.mockResolvedValue(LISTED);
      renderShelf();
      expect(await screen.findByRole("link", { name: /Lisbon Tiles/ })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /Stand-in/ })).not.toBeInTheDocument();
      expect(screen.getByText("Shared by travelers")).toBeInTheDocument();
    },
  );

  it("shows the newest listed trips when the suggestions can't be loaded", async () => {
    auth.user = { uid: "me" };
    api.browseSuggested.mockRejectedValue(new Error("down"));
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    expect(await screen.findByRole("link", { name: /Lisbon Tiles/ })).toBeInTheDocument();
  });

  it("never asks for suggestions signed out", async () => {
    api.listBrowseTrips.mockResolvedValue(LISTED);
    renderShelf();
    expect(await screen.findByRole("link", { name: /Lisbon Tiles/ })).toBeInTheDocument();
    expect(api.browseSuggested).not.toHaveBeenCalled();
  });

  it("marks an arrow that can't move unavailable without a disabled attribute (Firefox restores those on reload)", async () => {
    api.listBrowseTrips.mockResolvedValue([]);
    renderShelf();
    const previous = screen.getByRole("button", { name: "Previous trips" });
    expect(previous).toHaveAttribute("aria-disabled", "true"); // at the start of the row
    expect(previous).not.toHaveAttribute("disabled");
    await userEvent.click(previous);
    expect(Element.prototype.scrollBy).not.toHaveBeenCalled(); // does nothing
  });
});

