import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TripWorkspace, TripWrappedBenchmark } from "@/lib/api";
import * as api from "@/lib/api";
import * as travelApi from "@/lib/travel";

import TripWrappedPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams({ id: "trip-1" }),
}));

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({ firebaseUser: { getIdToken: vi.fn().mockResolvedValue("test-token") } }),
}));

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getTripWorkspace: vi.fn(),
  getTripBenchmark: vi.fn(),
  getTripAlbum: vi.fn(),
  listTrips: vi.fn(),
}));

vi.mock("@/lib/travel", () => ({
  getTravelState: vi.fn(),
  getPlaceReviews: vi.fn(),
}));

describe("TripWrappedPage", () => {
  const mockTripActive = {
    id: "trip-1",
    name: "Lisbon Journey",
    startDate: "2026-06-01",
    endDate: "2026-06-07",
    tripType: "destination" as const,
    destinationSummary: "Lisbon",
    createdAt: "2026-06-01T00:00:00Z",
    updatedAt: "2026-06-01T00:00:00Z",
    version: 1,
    ownerId: "user-1",
    members: [],
  };

  const mockBenchmark: TripWrappedBenchmark = {
    tripId: "trip-1",
    benchmarks: {
      length: {
        metric: "length_days",
        value: 7,
        platformAverage: 4.5,
        percentile: 80,
        rankMessage: "Epic expedition",
      },
    },
    superlatives: ["The Modern Nomad"],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getTripAlbum).mockResolvedValue({ photos: [] });
    vi.mocked(api.listTrips).mockResolvedValue([]);
    vi.mocked(travelApi.getPlaceReviews).mockResolvedValue({ reviews: [], places: {} });
  });

  it("denies access to Trip Wrapped and shows locked screen if the trip has not ended", async () => {
    const activeWorkspace: TripWorkspace = {
      trip: mockTripActive,
    };
    vi.mocked(api.getTripWorkspace).mockResolvedValue(activeWorkspace);
    vi.mocked(api.getTripBenchmark).mockResolvedValue(mockBenchmark);
    vi.mocked(travelApi.getTravelState).mockResolvedValue({
      status: "traveling",
      currentDay: 2,
      totalDays: 7,
      completedDays: {},
      checkoffs: [],
      version: 1,
    });

    render(<TripWrappedPage />);

    expect(await screen.findByText("Trip Wrapped Unlocks Once Completed")).toBeInTheDocument();
    expect(screen.getByText("Trip in Progress")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Back to Trip Album" })).toHaveAttribute(
      "href",
      "/trip-album?id=trip-1"
    );
    expect(screen.queryByText("Waypoint • Official Wrapped Card")).toBeNull();
  });

  it("allows access and renders Trip Wrapped when the trip has endedAt set", async () => {
    const endedWorkspace: TripWorkspace = {
      trip: {
        ...mockTripActive,
        endedAt: "2026-06-07T18:00:00Z",
      },
    };
    vi.mocked(api.getTripWorkspace).mockResolvedValue(endedWorkspace);
    vi.mocked(api.getTripBenchmark).mockResolvedValue(mockBenchmark);
    vi.mocked(travelApi.getTravelState).mockResolvedValue({
      status: "completed",
      currentDay: 7,
      totalDays: 7,
      completedDays: {},
      checkoffs: [],
      version: 1,
    });

    render(<TripWrappedPage />);

    expect(await screen.findByText("Your Year in Journeys")).toBeInTheDocument();
    expect(screen.getAllByText("Lisbon Journey").length).toBeGreaterThan(0);
    expect(screen.queryByText("Trip Wrapped Unlocks Once Completed")).toBeNull();
  });
});
