import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import TripShelf from "@/components/landing/TripShelf";
import type { FeaturedTrip } from "@/lib/api";

const api = vi.hoisted(() => ({ listFeaturedTrips: vi.fn(), listBrowseTrips: vi.fn() }));
vi.mock("@/lib/api", () => api);

const trip = (slug: string, days: number, stops: number): FeaturedTrip => ({
  id: `premade-${slug}`,
  name: slug,
  tripType: "destination",
  destinationSummary: slug,
  days,
  stops,
  route: [{ lat: 38.7, lng: -9.1 }, { lat: 38.8, lng: -9.4 }],
});

const FEATURED = [trip("lisbon", 5, 17), trip("pch", 7, 22), trip("smokies", 3, 7)];
const WITH_PHOTOS = [trip("yosemite", 4, 11), trip("italy", 9, 27)];
const noop = () => {};
const filters = { region: "all", style: "all" as const, duration: "all" };

beforeEach(() => {
  api.listBrowseTrips.mockResolvedValue([]);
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

describe("TripShelf premade trips", () => {
  it("shows placeholders while the trips load, then a card per real trip", async () => {
    let resolve: (t: FeaturedTrip[]) => void = noop;
    api.listFeaturedTrips.mockReturnValue(new Promise((r) => (resolve = r)));
    renderShelf();
    expect(screen.getByRole("list", { name: "Premade trips" })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("link", { name: /Lisbon/ })).not.toBeInTheDocument();

    await act(async () => resolve(FEATURED));
    expect(screen.getByRole("list", { name: "Premade trips" })).toHaveAttribute("aria-busy", "false");
    expect(screen.getAllByRole("link", { name: /Lisbon|Pacific Coast|Smoky/ })).toHaveLength(3);
  });

  it("links every card to the trip's read-only view and takes its numbers from the trip", async () => {
    api.listFeaturedTrips.mockResolvedValue(FEATURED);
    renderShelf();
    const lisbon = await screen.findByRole("link", { name: /Five days in Lisbon/ });
    expect(lisbon).toHaveAttribute("href", "/trip-planning?id=premade-lisbon");
    expect(within(lisbon).getByText("5 days")).toBeInTheDocument();
    expect(within(lisbon).getByText(/17 stops/)).toBeInTheDocument();
    for (const link of screen.getAllByRole("link", { name: /Lisbon|Pacific Coast|Smoky/ })) {
      expect(link.getAttribute("href")).toMatch(/^\/trip-planning\?id=premade-[a-z0-9-]+$/);
    }
  });

  it("shows all ten trips, each linking to its own read-only trip", async () => {
    const slugs = ["lisbon", "pch", "smokies", "tokyo", "route66", "chicago", "yosemite", "mexico-city", "italy", "kyoto"];
    api.listFeaturedTrips.mockResolvedValue(slugs.map((slug, i) => trip(slug, i + 2, 10 + i)));
    renderShelf();
    await screen.findByRole("link", { name: /Five days in Lisbon/ });
    const hrefs = screen.getAllByRole("link").map((a) => a.getAttribute("href")).filter((h) => h?.startsWith("/trip-planning"));
    expect(hrefs).toEqual(slugs.map((slug) => `/trip-planning?id=premade-${slug}`));
  });

  it("shows no ratings, review counts or prices", async () => {
    api.listFeaturedTrips.mockResolvedValue(FEATURED);
    const { container } = renderShelf();
    await screen.findByRole("link", { name: /Lisbon/ });
    expect(container.textContent).not.toMatch(/★|\(\d+\)|reviews|\$/);
  });

  it("names the photographer on the card, with the license, for every photo that asks for it", async () => {
    api.listFeaturedTrips.mockResolvedValue(WITH_PHOTOS);
    renderShelf();
    const yosemite = await screen.findByRole("link", { name: /Four days in Yosemite/ });
    const credit = within(yosemite).getByText("Diliff, CC BY-SA 3.0");
    expect(credit).toHaveClass("wp-card-credit");
    const italy = screen.getByRole("link", { name: /Tuscany to the Amalfi Coast/ });
    expect(within(italy).getByText("Bernard Gagnon, CC BY 4.0")).toHaveClass("wp-card-credit");
  });

  it("filters by the real trip's length", async () => {
    api.listFeaturedTrips.mockResolvedValue(FEATURED);
    renderShelf({ ...filters, duration: "weekend" });
    expect(await screen.findByRole("link", { name: /Smoky/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Lisbon/ })).not.toBeInTheDocument();
  });

  it("shows a calm fallback, never a made-up card, when the trips can't load, and retries", async () => {
    api.listFeaturedTrips.mockRejectedValueOnce(new Error("503")).mockResolvedValueOnce(FEATURED);
    vi.spyOn(console, "warn").mockImplementation(noop);
    renderShelf();
    const note = await screen.findByRole("status");
    expect(within(note).getByText("Premade trips aren't loading right now")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Lisbon/ })).not.toBeInTheDocument();
    expect(within(note).getByRole("link", { name: "Plan your own" })).toBeInTheDocument();

    await userEvent.click(within(note).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: /Lisbon/ })).toBeInTheDocument();
    expect(api.listFeaturedTrips).toHaveBeenCalledTimes(2);
  });

  it("treats an empty answer (nothing seeded yet) like a failure", async () => {
    api.listFeaturedTrips.mockResolvedValue([]);
    renderShelf();
    expect(await screen.findByText("Premade trips aren't loading right now")).toBeInTheDocument();
  });

  it("asks for only as many community trips as it shows", async () => {
    api.listFeaturedTrips.mockResolvedValue(FEATURED);
    renderShelf();
    await waitFor(() => expect(api.listBrowseTrips).toHaveBeenCalledWith(12));
  });

  it("says no trips match when filters rule out every premade trip", async () => {
    api.listFeaturedTrips.mockResolvedValue(FEATURED);
    renderShelf({ ...filters, region: "asia" });
    expect(await screen.findByText("No trips match those filters")).toBeInTheDocument();
  });
});
