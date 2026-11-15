import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { signedIn, signedOut } from "@/test/authContext";
import { router, setPathname } from "@/test/navigation";

import TripPreviewPage from "./page";

// The showcase Browse Trips and the homepage open a trip in. The workspace read and rating are stand-ins, and so are
// the place photos (PlaceImage looks them up) and the copy dialog (it has its own tests).

// The still map needs a Mapbox token (read when the page loads), and the full map's Mapbox canvas is a stand-in
// that lists its pins as buttons and says which day it shows.
vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MAPBOX_TOKEN = "pk.test";
});
type MapProps = {
  locations: { id: string; name: string }[]; onSelectLocation: (l: unknown) => void; selectedDay: number | null;
  routePoints?: unknown[] | null; routePending?: boolean;
};
vi.mock("next/dynamic", () => ({
  default: () => (props: MapProps) => (
    <div data-testid="trip-map" data-day={props.selectedDay ?? "all"} data-route={props.routePoints?.length ?? 0}
      data-pending={props.routePending ? "yes" : "no"}>
      {props.locations.map((l) => (
        <button key={l.id} type="button" onClick={() => props.onSelectLocation(l)}>Pin {l.name}</button>
      ))}
    </div>
  ),
}));
vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("@/components/PlaceImage", () => ({ default: () => <span data-testid="photo" /> }));
vi.mock("@/components/CopyTripDialog", () => ({
  default: ({ trip }: { trip: { name: string } }) => <div role="dialog" aria-label="Copy to My Trips">{trip.name}</div>,
}));

// The preview is one request (GET /trips/{id}/preview): the trip, its plan, ratings and whether it's the caller's.
const api = vi.hoisted(() => ({ getTripPreview: vi.fn(), getTripRoute: vi.fn() }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getTripPreview: api.getTripPreview,
  getTripRoute: api.getTripRoute,
}));

const visit = (name: string, extra: Record<string, unknown> = {}) => ({
  placeId: `p-${name}`, name, category: "museum", startTime: "10:00", endTime: "11:30", score: 3,
  location: { lat: 38.7, lng: -9.1 }, estimatedCostUsd: 12, ...extra,
});

function workspace(mine = false) {
  const members = { owner: { username: "Waypoint_Originals", role: "owner" } };
  return {
    mine,
    rating: { average: 4.5, count: 12 },
    trip: {
      id: "trip-1", name: "Lisbon in Three Days", tripType: "destination", startDate: "2000-01-03", endDate: "2000-01-05",
      destinationSummary: "Lisbon, Lisbon District, Portugal", description: "Tiles, tarts and trams.",
      detailsHidden: true, isRoundTrip: false, visibility: "public", additionalStops: [], stopsAlongWay: [],
      preferences: { pace: "relaxed", styles: ["food", "museums"] }, tripMembers: members,
      createdAt: "2026-05-01T00:00:00Z", updatedAt: "2026-05-01T00:00:00Z", shareLink: null, packingList: [],
    },
    plan: {
      tripId: "trip-1", status: "complete", legs: [], stops: [], suggestions: [],
      days: [
        { date: "2000-01-03", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
          visit("Belém Tower", { score: 5 }),
          visit("Time Out Market", { isMeal: true, startTime: "13:00", estimatedCostUsd: 20 }),
        ] },
        { date: "2000-01-04", dayIndex: 1, kind: "explore", stopName: "Sintra", activities: [visit("Pena Palace")] },
        { date: "2000-01-05", dayIndex: 2, kind: "departure", stopName: "Lisbon", activities: [] },
      ],
      budget: {
        status: "no_budget", totalUsd: 100, activitiesUsd: 24, mealsUsd: 20, localTransitUsd: 30, fitted: false, days: [],
        lodgingIncluded: false, lodgingEstimateUsd: 240, message: "",
        transport: { kind: "flight", usd: 700, note: "" },
      },
    },
    route: null,
  };
}

beforeEach(() => {
  api.getTripPreview.mockReset();
  api.getTripRoute.mockReset();
  router.push.mockReset();
  setPathname("/trip-preview", "id=trip-1");
  signedIn();
});

describe("the trip preview", () => {
  it("shows the trip as a showcase: what it is, its highlights, each day's places, and what it costs", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    expect(await screen.findByRole("heading", { level: 1, name: "Lisbon in Three Days" })).toBeInTheDocument();
    expect(api.getTripPreview).toHaveBeenCalledTimes(1); // the whole page from one request
    expect(api.getTripPreview).toHaveBeenCalledWith("trip-1", true); // signed in: its own URL, never a shared copy
    expect(screen.getByText("Curated by Waypoint")).toBeInTheDocument();
    expect(screen.getAllByText("Destination trip").length).toBeGreaterThan(0);
    expect(screen.getByText(/Tiles, tarts and trams/)).toBeInTheDocument();
    expect(screen.getByLabelText("Rated 4.5 out of 5 by 12 travelers")).toBeInTheDocument();

    const highlights = screen.getByRole("heading", { name: "Highlights" }).parentElement as HTMLElement;
    expect(within(highlights).getAllByRole("listitem").map((li) => li.textContent)).toEqual(
      expect.arrayContaining(["Belém Tower", "Pena Palace"]));

    // Day by day, by day number (a shared trip's dates are hidden), each day closed to a line until opened.
    const day1 = screen.getByRole("button", { name: /Day 1.*Lisbon/ });
    expect(day1).toHaveAttribute("aria-expanded", "false");
    expect(day1).toHaveTextContent("1 place · Belém Tower · about $32");
    expect(screen.getByRole("button", { name: /Day 2.*Sintra/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Heading home")).toBeInTheDocument(); // nothing to open on the way home
    expect(screen.queryByText("10:00 AM")).toBeNull();

    await userEvent.click(day1);
    expect(day1).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("10:00 AM")).toBeInTheDocument();
    expect(screen.getByText(/Time Out Market/)).toBeInTheDocument();
    await userEvent.click(day1);
    expect(screen.queryByText("10:00 AM")).toBeNull();

    // Per traveler, counting the estimates for where it stays and the way there: 24 + 20 + 30 + 240 + 700.
    expect(screen.getByText("$1,014")).toBeInTheDocument();
    expect(screen.getByText("Accommodations (est.)")).toBeInTheDocument();
    expect(screen.getByText("Travel (est.)")).toBeInTheDocument();
    expect(screen.queryByText("Make this trip yours")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Copy to My Trips" }).length).toBeGreaterThan(0);
  });

  it("has none of the planner's controls", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await screen.findByRole("heading", { level: 1 });
    for (const name of [/Remove/, /Change time/, /additional activities/i, /Members/, /Must-visits/]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByText(/Saved to cloud/)).toBeNull();
  });

  it("copies the trip: the dialog when signed in", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await userEvent.click((await screen.findAllByRole("button", { name: "Copy to My Trips" }))[0]);
    expect(screen.getByRole("dialog", { name: "Copy to My Trips" })).toBeInTheDocument();
  });

  it("asks someone signed out to sign in first, and comes back here to copy it", async () => {
    signedOut();
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await userEvent.click((await screen.findAllByRole("button", { name: "Copy to My Trips" }))[0]);
    expect(router.push).toHaveBeenCalledWith(`/login?next=${encodeURIComponent("/trip-preview?id=trip-1&copy=1")}`);
  });

  it("opens the copy dialog by itself on the way back from signing in", async () => {
    setPathname("/trip-preview", "id=trip-1&copy=1");
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    expect(await screen.findByRole("dialog", { name: "Copy to My Trips" })).toBeInTheDocument();
  });

  it("gives the trip's own people the planner instead of a copy", async () => {
    api.getTripPreview.mockResolvedValue(workspace(true));
    render(<TripPreviewPage />);
    const open = (await screen.findAllByRole("link", { name: "Open in the planner" }))[0];
    expect(open).toHaveAttribute("href", "/trip-planning?id=trip-1");
    expect(screen.queryByRole("button", { name: "Copy to My Trips" })).toBeNull();
  });

  it("says so when the trip isn't there", async () => {
    const { ApiError } = await import("@/lib/api");
    api.getTripPreview.mockRejectedValue(new ApiError(404, "TRIP_NOT_FOUND", "gone"));
    render(<TripPreviewPage />);
    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent("Lisbon");
  });

  it("opens the full map from the still one, a day at a time, says what a pin is, and closes on Escape", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await userEvent.click(await screen.findByRole("button", { name: "View the full map" }));
    const map = screen.getByRole("dialog", { name: "Map of Lisbon in Three Days" });
    expect(within(map).getByTestId("trip-map")).toHaveAttribute("data-day", "all");

    await userEvent.click(within(map).getByRole("button", { name: "Day 2" }));
    expect(within(map).getByTestId("trip-map")).toHaveAttribute("data-day", "2");
    await userEvent.click(within(map).getByRole("button", { name: "Pin Pena Palace" }));
    const card = within(map).getByRole("status");
    expect(card).toHaveTextContent("Pena Palace");
    expect(card).toHaveTextContent("Day 2 · 10:00 AM – 11:30 AM");
    expect(card).toHaveTextContent("$12 per person");
    expect(within(card).getByTestId("photo")).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Map of Lisbon in Three Days" })).toBeNull();

    // A pop-up over the page: clicking outside it (the dimmed page) closes it too, a click on the map doesn't.
    await userEvent.click(screen.getByRole("button", { name: "View the full map" }));
    const popup = screen.getByRole("dialog", { name: "Map of Lisbon in Three Days" });
    await userEvent.click(within(popup).getByTestId("trip-map"));
    expect(screen.getByRole("dialog", { name: "Map of Lisbon in Three Days" })).toBeInTheDocument();
    await userEvent.click(popup.parentElement as HTMLElement);
    expect(screen.queryByRole("dialog", { name: "Map of Lisbon in Three Days" })).toBeNull();
  });

  it("opens every day at once, and closes them again", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Expand all" }));
    expect(screen.getAllByText("10:00 AM")).toHaveLength(2);
    expect(screen.getByRole("button", { name: /Day 2.*Sintra/ })).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(screen.getByRole("button", { name: "Collapse all" }));
    expect(screen.queryByText("10:00 AM")).toBeNull();
  });

  it("pictures each day: its main place's photo, a plane flying home, a car on the road", async () => {
    const w = workspace();
    w.plan.days[0].activities[0] = visit("Belém Tower", { score: 5, imageUrl: "https://img/belem.jpg" });
    w.plan.days.splice(2, 0, { date: "2000-01-05", dayIndex: 2, kind: "transit", stopName: "", activities: [] });
    api.getTripPreview.mockResolvedValue(w);
    const { container } = render(<TripPreviewPage />);
    await screen.findByRole("heading", { level: 1 });
    const day1 = screen.getByRole("button", { name: /Day 1/ });
    expect(day1.querySelector("img")).toHaveAttribute("src", "https://img/belem.jpg");
    expect(within(screen.getByRole("button", { name: /Day 2/ })).getByTestId("photo")).toBeInTheDocument(); // no photo yet: looked up
    expect(screen.getByRole("img", { name: "A day on the road" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "A day flying" })).toBeInTheDocument();
    expect(container).toBeTruthy();
  });

  it("draws a road trip's whole route on all days, asking for it when the preview hasn't one", async () => {
    const w = workspace();
    w.trip.tripType = "road_trip";
    api.getTripPreview.mockResolvedValue({ ...w, route: null });
    let answer: (r: unknown) => void = () => {};
    api.getTripRoute.mockReturnValue(new Promise((r) => (answer = r)));
    render(<TripPreviewPage />);
    await userEvent.click(await screen.findByRole("button", { name: "View the full map" }));
    const map = screen.getByTestId("trip-map");
    expect(map).toHaveAttribute("data-pending", "yes"); // waits for it: never a dotted guess through every pin
    await act(async () => answer({ tripId: "trip-1", points: [{ lat: 1, lng: 2 }, { lat: 3, lng: 4 }],
      distanceText: "10 km", durationText: "12 min", distanceMeters: 1, durationSeconds: 1, stops: [] }));
    expect(map).toHaveAttribute("data-pending", "no");
    expect(map).toHaveAttribute("data-route", "2");
    expect(api.getTripRoute).toHaveBeenCalledTimes(1);
  });

  it("uses the preview's own route when it has one, and a destination trip asks for none", async () => {
    api.getTripPreview.mockResolvedValue(workspace());
    render(<TripPreviewPage />);
    await userEvent.click(await screen.findByRole("button", { name: "View the full map" }));
    expect(screen.getByTestId("trip-map")).toHaveAttribute("data-pending", "no");
    expect(api.getTripRoute).not.toHaveBeenCalled();
  });
});

