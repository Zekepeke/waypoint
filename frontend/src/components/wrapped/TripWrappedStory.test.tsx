import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { TripWorkspace, TripWrappedBenchmark } from "@/lib/api";

import TripWrappedStory from "./TripWrappedStory";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/lib/albumPhoto", () => ({
  albumImage: vi.fn().mockResolvedValue("blob:http://localhost/test-photo.jpg"),
}));

describe("TripWrappedStory", () => {
  const mockWorkspace: TripWorkspace = {
    trip: {
      id: "trip-1",
      name: "Road Trip to Lisbon",
      startDate: "2026-06-01",
      endDate: "2026-06-07",
      tripType: "road_trip",
      destinationSummary: "Lisbon & Sintra",
      preferences: {
        budget: 1500,
      },
      stops: [
        { name: "Belém Tower", placeId: "p1" },
        { name: "Jerónimos Monastery", placeId: "p2" },
      ],
      createdAt: "2026-06-01T00:00:00Z",
      updatedAt: "2026-06-01T00:00:00Z",
      version: 1,
      ownerId: "user-1",
      members: [],
    },
    plan: {
      id: "plan-1",
      tripId: "trip-1",
      days: [
        {
          dayIndex: 1,
          date: "2026-06-01",
          activities: [
            {
              name: "Belém Tower",
              category: "historic",
              startTime: "09:00",
              endTime: "11:00",
            },
            {
              name: "Pastéis de Belém",
              category: "food",
              startTime: "11:30",
              endTime: "12:30",
              isMeal: true,
            },
          ],
        },
      ],
      budget: {
        totalUsd: 1500,
        currency: "USD",
      },
    },
    route: {
      distanceMeters: 650000,
      durationSeconds: 24000,
      geometry: "",
    },
  };

  const mockBenchmark: TripWrappedBenchmark = {
    tripId: "trip-1",
    benchmarks: {
      length: {
        metric: "length_days",
        value: 7,
        platformAverage: 4.5,
        percentile: 80,
        rankMessage: "Epic multi-day expedition",
      },
      cost: {
        metric: "budget_usd",
        value: 1500,
        platformAverage: 850,
        percentile: 75,
        rankMessage: "High value luxury",
      },
      activities: {
        metric: "activities_count",
        value: 15,
        platformAverage: 12,
        percentile: 65,
        rankMessage: "High pace",
      },
      distance: {
        metric: "distance_km",
        value: 650,
        platformAverage: 420,
        percentile: 85,
        rankMessage: "Road warrior mileage",
      },
    },
    superlatives: ["Road Warrior", "High Roller"],
  };

  it("renders slide 0 intro and navigates through to the finale card", async () => {
    const { container } = render(
      <TripWrappedStory
        workspace={mockWorkspace}
        benchmark={mockBenchmark}
      />
    );

    expect(screen.getAllByText("Road Trip to Lisbon").length).toBeGreaterThan(0);
    expect(screen.getByText("Your Year in Journeys")).toBeDefined();

    // Click Next until reaching the end
    const nextBtn = screen.getByRole("button", { name: /next/i });
    for (let i = 0; i < 15; i++) {
      if (screen.queryByText(/Official Wrapped Card/i)) break;
      fireEvent.click(nextBtn);
    }

    // Check if official wrapped card finale is rendered!
    expect(screen.getByText("Waypoint • Official Wrapped Card")).toBeDefined();
    expect(screen.getByText("Top 5 Rated Locations")).toBeDefined();
    expect(screen.getByText("Share Finale Photo")).toBeDefined();
    expect(screen.getByText("Save Image")).toBeDefined();
  });

  it("renders with exact benchmark and trip data from backend", () => {
    const backendBenchmark = {
      tripId: "jhOC7WGktXW9PQ0y0wld",
      benchmarks: {
        length: {
          metric: "length_days",
          value: 5.0,
          platformAverage: 0.0,
          percentile: 50.0,
          rankMessage: "A classic trip: right around the platform median of 0 days",
        },
      },
      superlatives: [],
    } as unknown as TripWrappedBenchmark;

    const realWorkspace: TripWorkspace = {
      trip: {
        id: "jhOC7WGktXW9PQ0y0wld",
        name: "My Lisbon Trip",
        startDate: "2026-06-01",
        endDate: "2026-06-05",
        tripType: "destination",
        createdAt: "2026-06-01T00:00:00Z",
        updatedAt: "2026-06-01T00:00:00Z",
        version: 1,
        ownerId: "user-1",
        members: [],
      },
    };

    const { container } = render(
      <TripWrappedStory
        workspace={realWorkspace}
        benchmark={backendBenchmark}
      />
    );

    const rightTap = container.querySelector(".cursor-e-resize")!;
    for (let i = 0; i < 20; i++) {
      if (screen.queryByText("Waypoint • Official Wrapped Card")) break;
      fireEvent.click(rightTap);
    }

    expect(screen.getByText("Waypoint • Official Wrapped Card")).toBeDefined();
  });

  it("renders personal user comparison averages when userTrips are provided", () => {
    const pastTrips = [
      {
        id: "trip-1",
        name: "Lisbon Trip",
        startDate: "2026-06-01",
        endDate: "2026-06-07", // 7 days
        preferences: { budget: 1500 },
      },
      {
        id: "trip-2",
        name: "Porto Trip",
        startDate: "2026-07-01",
        endDate: "2026-07-03", // 3 days
        preferences: { budget: 500 },
      },
    ] as any;

    const { container } = render(
      <TripWrappedStory
        workspace={mockWorkspace}
        benchmark={mockBenchmark}
        userTrips={pastTrips}
      />
    );

    // Slide 1 should have Your Avg
    const rightTap = container.querySelector(".cursor-e-resize")!;
    fireEvent.click(rightTap);

    expect(screen.getAllByText("Your Avg").length).toBeGreaterThan(0);
    expect(screen.getByText("5.0 Days")).toBeDefined();
    expect(screen.getByText("Waypoint Avg")).toBeDefined();
  });

  it("renders top 5 rated locations with reviews on the finale card", async () => {
    const mockReviews = {
      reviews: [
        {
          activityKey: "a1",
          placeName: "Belém Tower",
          day: 1,
          uid: "u1",
          stars: 5,
          text: "Incredible architecture!",
          createdAt: "2026-06-01T12:00:00Z",
          updatedAt: "2026-06-01T12:00:00Z",
        },
        {
          activityKey: "a2",
          placeName: "Pastéis de Belém",
          day: 1,
          uid: "u1",
          stars: 5,
          text: "Best custard tarts in the world",
          createdAt: "2026-06-01T13:00:00Z",
          updatedAt: "2026-06-01T13:00:00Z",
        },
      ],
      places: {},
    };

    const mockPhotos = [
      {
        id: "p1",
        name: "tower.jpg",
        caption: "Sunset at Belem",
        uploadedBy: "u1",
        uploadedAt: "2026-06-01T18:00:00Z",
      },
    ];

    const { container } = render(
      <TripWrappedStory
        workspace={mockWorkspace}
        benchmark={mockBenchmark}
        reviews={mockReviews}
        photos={mockPhotos}
      />
    );

    const rightTap = container.querySelector(".cursor-e-resize")!;
    for (let i = 0; i < 20; i++) {
      if (screen.queryByText("Waypoint • Official Wrapped Card")) break;
      fireEvent.click(rightTap);
    }

    expect(screen.getByText("Top 5 Rated Locations")).toBeDefined();
    expect(screen.getAllByText("Belém Tower").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Pastéis de Belém").length).toBeGreaterThan(0);
    expect(screen.getByText("Share Finale Photo")).toBeDefined();
    expect(screen.getByText("Save Image")).toBeDefined();
    // Buttons removed per user request:
    expect(screen.queryByText(/View Trip Album & Map/i)).toBeNull();
    expect(screen.queryByText(/Itinerary Planner/i)).toBeNull();

    // Clicking Share Finale Photo opens social sharing modal with Instagram
    const shareBtn = screen.getByText("Share Finale Photo");
    fireEvent.click(shareBtn);
    expect(await screen.findByText("Instagram Story & Feed")).toBeDefined();
    expect(screen.getByText("Share Trip Wrapped")).toBeDefined();
    expect(screen.getByText("Post on X (Twitter)")).toBeDefined();
    expect(screen.getByText("WhatsApp")).toBeDefined();
  });
});
