import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { signedIn } from "@/test/authContext";
import TripsPage from "./page";
import type { TripResponse } from "@/lib/api";

const loadTripList = vi.fn();
vi.mock("@/lib/myTripsCache", () => ({
  readCachedTripList: () => null,
  writeCachedTripList: () => undefined,
  loadTripList: () => loadTripList(),
}));
vi.mock("@/lib/tripPlanCache", () => ({
  readSharedTripWorkspace: () => null,
  prefetchTripWorkspace: () => undefined,
  forgetSharedTripWorkspace: () => undefined,
  renameSharedTripWorkspace: () => undefined,
}));
vi.mock("@/lib/tripAlbumPrefetch", () => ({
  prefetchTripAlbum: () => undefined,
}));
vi.mock("@/components/InviteInbox", () => ({
  default: () => <div data-testid="invite-inbox" />,
}));
vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

function mockTrip(id: string, name: string, ownerUid: string, overrides: Partial<TripResponse> = {}): TripResponse {
  return {
    id,
    userId: ownerUid,
    name,
    tripType: "destination",
    destinationSummary: id === "trip-1" ? "Tokyo, Japan" : "Paris, France",
    additionalStops: [],
    stopsAlongWay: [],
    startDate: id === "trip-1" ? "2026-07-01" : "2026-08-01",
    endDate: id === "trip-1" ? "2026-07-04" : "2026-08-15",
    preferences: { budget: 2000, style: "cultural" },
    isRoundTrip: false,
    visibility: "private",
    shareLink: null,
    tripMembers: {
      [ownerUid]: { userId: ownerUid, username: "owner_user", role: "owner" },
      "uid-1": { userId: "uid-1", username: "traveler", role: ownerUid === "uid-1" ? "owner" : "editor" },
    },
    packingList: [],
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    ...overrides,
  } as TripResponse;
}

describe("TripsPage top heading and navigation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    signedIn();
    localStorage.clear();
  });

  it("renders the top panel with eyebrow, styled title, search input, plan button, and segmented tabs", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      mockTrip("trip-2", "Paris Getaway", "friend-uid"),
    ]);

    render(<TripsPage />);

    // Top heading and eyebrow matching browse page style
    expect(await screen.findByText("Tokyo Adventure")).toBeInTheDocument();
    expect(screen.getByText("Manage and revisit your custom itineraries")).toBeInTheDocument();
    const heading = screen.getByRole("heading", { level: 1 });
    expect(heading).toHaveTextContent("Your Journeys");
    expect(heading.querySelector(".wp-emphasis")).toHaveTextContent("Journeys");

    // Search and action button
    expect(screen.getByRole("searchbox", { name: "Search trips" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Plan a trip" })).toBeInTheDocument();

    // Segmented tabs with counts in order: All, Created by You, Trips You're Added To, Planned Trips, Finished Trips
    const tablist = screen.getByRole("tablist", { name: "Which trips to show" });
    expect(tablist).toBeInTheDocument();
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs.map((t) => t.textContent?.trim())).toEqual([
      "All Journeys (2)",
      "In Planning (1)",
      "Planned (0)",
      "Finished (0)",
      "Invited to (1)",
    ]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");

    // Filter controls from browse curated page
    expect(screen.getByRole("group", { name: "Filter your trips" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Location/ })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Length" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sort by/ })).toBeInTheDocument();
  });

  it("updates eyebrow and heading when switching tabs and filters content", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      mockTrip("trip-2", "Paris Getaway", "friend-uid"),
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    // Switch to 'In Planning'
    const inPlanningTab = screen.getByRole("tab", { name: "In Planning (1)" });
    await userEvent.click(inPlanningTab);

    expect(inPlanningTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Trips currently being planned")).toBeInTheDocument();
    const heading = screen.getByRole("heading", { level: 1 });
    expect(heading).toHaveTextContent("In Planning");
    expect(heading.querySelector(".wp-emphasis")).toHaveTextContent("Planning");

    expect(screen.getByText("Tokyo Adventure")).toBeInTheDocument();
    expect(screen.queryByText("Paris Getaway")).not.toBeInTheDocument();

    // Switch to 'Invited to'
    const invitedTab = screen.getByRole("tab", { name: "Invited to (1)" });
    await userEvent.click(invitedTab);

    expect(invitedTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Trips where you have been invited to collaborate")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Invited to");

    expect(screen.queryByText("Tokyo Adventure")).not.toBeInTheDocument();
    expect(screen.getByText("Paris Getaway")).toBeInTheDocument();
  });

  it("filters trips using the search input in the top header", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      mockTrip("trip-2", "Paris Getaway", "friend-uid"),
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    const searchInput = screen.getByRole("searchbox", { name: "Search trips" });
    await userEvent.type(searchInput, "Paris");

    expect(screen.queryByText("Tokyo Adventure")).not.toBeInTheDocument();
    expect(screen.getByText("Paris Getaway")).toBeInTheDocument();

    // Search with no matches shows empty state with Reset button
    await userEvent.clear(searchInput);
    await userEvent.type(searchInput, "Nonexistent");

    expect(screen.getByText(/No trips match/)).toBeInTheDocument();
    const clearBtn = screen.getByRole("button", { name: "Reset all filters" });
    await userEvent.click(clearBtn);

    expect(screen.getByText("Tokyo Adventure")).toBeInTheDocument();
    expect(screen.getByText("Paris Getaway")).toBeInTheDocument();
  });

  it("filters trips by location and clears filter", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      mockTrip("trip-2", "Paris Getaway", "friend-uid"),
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    // Filter by Asia (Tokyo is in Japan -> Asia)
    await userEvent.click(screen.getByRole("button", { name: /Location/ }));
    await userEvent.click(screen.getByRole("option", { name: "Asia" }));

    expect(screen.getByText("Tokyo Adventure")).toBeInTheDocument();
    expect(screen.queryByText("Paris Getaway")).not.toBeInTheDocument();

    // Clear filters
    const clearBtn = screen.getByRole("button", { name: "Clear filters" });
    expect(clearBtn).toBeEnabled();
    await userEvent.click(clearBtn);

    expect(screen.getByText("Tokyo Adventure")).toBeInTheDocument();
    expect(screen.getByText("Paris Getaway")).toBeInTheDocument();
  });

  it("filters trips by trip length range", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"), // 4 days
      mockTrip("trip-2", "Paris Getaway", "friend-uid"), // 15 days
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    // Set longest trip to 5 days
    const longestInput = screen.getByRole("textbox", { name: "Longest trip, days (type)" });
    fireEvent.change(longestInput, { target: { value: "5" } });
    fireEvent.blur(longestInput);

    await waitFor(() => {
      expect(screen.getByText("Tokyo Adventure")).toBeInTheDocument();
      expect(screen.queryByText("Paris Getaway")).not.toBeInTheDocument();
    });
  });

  it("navigates an ended trip to the trip review/wrapped page and filters finished trips in tab", async () => {
    loadTripList.mockResolvedValue([
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      mockTrip("trip-2", "Paris Getaway", "friend-uid", { endedAt: "2026-08-16T12:00:00Z" }),
      mockTrip("trip-3", "Rome Holiday", "uid-1", { finishedAt: "2026-09-01T12:00:00Z", endedAt: "2026-09-05T12:00:00Z" }),
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    // Finished tab has 2 finished/ended trips
    const tablist = screen.getByRole("tablist", { name: "Which trips to show" });
    const finishedTab = within(tablist).getByRole("tab", { name: "Finished (2)" });
    expect(finishedTab).toBeInTheDocument();

    // Ended trip has 'Ended' badge and links to its review on the album page
    expect(screen.getAllByText("Ended").length).toBeGreaterThan(0);
    const reviewHrefs = screen.getAllByRole("link", { name: "View review & recap" }).map((l) => l.getAttribute("href"));
    expect(reviewHrefs).toContain("/trip-album?id=trip-2");
    expect(reviewHrefs).toContain("/trip-album?id=trip-3");

    // Switch to finished trips tab
    await userEvent.click(finishedTab);
    expect(finishedTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Revisit your completed journeys and Trip Wrapped recaps")).toBeInTheDocument();
    expect(screen.getByText("Paris Getaway")).toBeInTheDocument();
    expect(screen.getByText("Rome Holiday")).toBeInTheDocument();
    expect(screen.queryByText("Tokyo Adventure")).not.toBeInTheDocument();
  });

  it("separates planned vs finished trips on All Journeys and locks finished trips from edits", async () => {
    loadTripList.mockResolvedValue([
      // Planned trip in planning stage
      mockTrip("trip-1", "Tokyo Adventure", "uid-1"),
      // Planned trip in traveling stage (finishedAt set, but NOT endedAt)
      mockTrip("trip-2", "Kyoto Journey", "uid-1", { finishedAt: "2026-06-01T12:00:00Z" }),
      // Finished trip (post planning and post completion)
      mockTrip("trip-3", "Paris Getaway", "uid-1", { finishedAt: "2026-05-01T12:00:00Z", endedAt: "2026-05-10T12:00:00Z" }),
    ]);

    render(<TripsPage />);
    await screen.findByText("Tokyo Adventure");

    const tablist = screen.getByRole("tablist", { name: "Which trips to show" });
    expect(within(tablist).getByRole("tab", { name: "All Journeys (3)" })).toBeInTheDocument();
    expect(within(tablist).getByRole("tab", { name: "In Planning (1)" })).toBeInTheDocument();
    expect(within(tablist).getByRole("tab", { name: "Planned (1)" })).toBeInTheDocument();
    expect(within(tablist).getByRole("tab", { name: "Finished (1)" })).toBeInTheDocument();
    expect(within(tablist).getByRole("tab", { name: "Invited to (0)" })).toBeInTheDocument();

    // On All Journeys tab, verify groupings are ordered: In Planning, Planned, Finished, Invited to
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent?.trim());
    expect(headings).toEqual([
      "In Planning (1)",
      "Planned (1)",
      "Finished (1)",
      "Invited to (0)",
    ]);

    // Verify editable controls: planned trips have rename and photo buttons
    expect(screen.getByRole("button", { name: "Change photo: Tokyo Adventure" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename trip: Tokyo Adventure" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change photo: Kyoto Journey" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename trip: Kyoto Journey" })).toBeInTheDocument();

    // Finished trip is locked: no rename or photo buttons
    expect(screen.queryByRole("button", { name: "Change photo: Paris Getaway" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rename trip: Paris Getaway" })).not.toBeInTheDocument();

    // Switch to Planned tab
    const plannedTab = within(tablist).getByRole("tab", { name: "Planned (1)" });
    await userEvent.click(plannedTab);
    expect(plannedTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Kyoto Journey")).toBeInTheDocument();
    expect(screen.queryByText("Tokyo Adventure")).not.toBeInTheDocument();
    expect(screen.queryByText("Paris Getaway")).not.toBeInTheDocument();
  });
});
