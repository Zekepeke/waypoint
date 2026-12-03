import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AlbumPhoto, TripResponse, TripWorkspace, TripWrappedBenchmark } from "@/lib/api";

import TripWrappedStory, { generateWrappedFinaleImage } from "./TripWrappedStory";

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
    render(
      <TripWrappedStory
        workspace={mockWorkspace}
        benchmark={mockBenchmark}
      />
    );

    expect(screen.getAllByText("Road Trip to Lisbon").length).toBeGreaterThan(0);
    expect(screen.getByText("Your Year in Journeys")).toBeDefined();

    // Click Next until reaching the end
    const nextBtn = screen.getByRole("button", { name: /next/i });
    for (let i = 0; i < 25; i++) {
      if (screen.queryByText(/Official Wrapped Card/i)) break;
      fireEvent.click(nextBtn);
    }

    // Check if official wrapped card finale is rendered!
    expect(screen.getByText("Waypoint • Official Wrapped Card")).toBeDefined();
    // No one reviewed anything: no "top rated" places made up from the plan.
    expect(screen.queryByText("Top Rated Locations")).toBeNull();
    expect(screen.getByText("Share Finale Photo")).toBeDefined();
    expect(screen.getByText("Exit Wrapped")).toBeDefined();
    expect(screen.queryByText("Save Image")).toBeNull();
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
    ] as unknown as TripResponse[];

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

    expect(screen.getByText("Top Rated Locations")).toBeDefined();
    expect(screen.getAllByText("Belém Tower").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Pastéis de Belém").length).toBeGreaterThan(0);
    expect(screen.getByText("Share Finale Photo")).toBeDefined();
    expect(screen.getByText("Exit Wrapped")).toBeDefined();
    expect(screen.queryByText("Save Image")).toBeNull();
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

  it("renders personalized group comparison slides comparing user vs group members", () => {
    const multiMemberWorkspace: TripWorkspace = {
      ...mockWorkspace,
      trip: {
        ...mockWorkspace.trip,
        tripMembers: {
          "user-1": {
            userId: "user-1",
            username: "dylan",
            role: "owner",
            joinedAt: "2026-06-01T00:00:00Z",
            sharingLocation: false,
          },
          "user-2": {
            userId: "user-2",
            username: "sarah",
            role: "editor",
            joinedAt: "2026-06-01T00:00:00Z",
            sharingLocation: false,
          },
        },
      },
    };

    const mockPhotos = [
      {
        id: "p1",
        day: 1,
        takenAt: null,
        location: null,
        caption: null,
        width: 800,
        height: 600,
        uploadedBy: "user-1",
        uploadedByUsername: "dylan",
        createdAt: "2026-06-01T00:00:00Z",
      },
      {
        id: "p2",
        day: 1,
        takenAt: null,
        location: null,
        caption: null,
        width: 800,
        height: 600,
        uploadedBy: "user-1",
        uploadedByUsername: "dylan",
        createdAt: "2026-06-01T00:00:00Z",
      },
      {
        id: "p3",
        day: 2,
        takenAt: null,
        location: null,
        caption: null,
        width: 800,
        height: 600,
        uploadedBy: "user-2",
        uploadedByUsername: "sarah",
        createdAt: "2026-06-02T00:00:00Z",
      },
    ];

    const mockTravel = {
      status: "completed" as const,
      currentDay: null,
      totalDays: 7,
      completedDays: {},
      checkoffs: [
        {
          scope: "group" as const,
          day: 1,
          activityKey: "p1",
          name: "Belém Tower",
          checkedAt: "2026-06-01T10:00:00Z",
          checkedBy: "user-1",
          checkedByUsername: "dylan",
        },
        {
          scope: "group" as const,
          day: 1,
          activityKey: "p2",
          name: "Pastéis de Belém",
          checkedAt: "2026-06-01T12:00:00Z",
          checkedBy: "user-2",
          checkedByUsername: "sarah",
        },
      ],
      version: 1,
    };

    const mockReviews = {
      reviews: [
        {
          activityKey: "p1",
          placeName: "Belém Tower",
          day: 1,
          uid: "user-1",
          username: "dylan",
          stars: 5,
          text: "Phenomenal spot!",
          createdAt: "2026-06-01T12:00:00Z",
          updatedAt: "2026-06-01T12:00:00Z",
        },
        {
          activityKey: "p2",
          placeName: "Pastéis de Belém",
          day: 1,
          uid: "user-2",
          username: "sarah",
          stars: 4,
          text: "Tasty pastries",
          createdAt: "2026-06-01T13:00:00Z",
          updatedAt: "2026-06-01T13:00:00Z",
        },
      ],
      places: {},
    };

    const { container } = render(
      <TripWrappedStory
        workspace={multiMemberWorkspace}
        benchmark={mockBenchmark}
        photos={mockPhotos}
        travel={mockTravel}
        reviews={mockReviews}
        currentUserId="user-1"
        currentUsername="dylan"
      />
    );

    const rightTap = container.querySelector(".cursor-e-resize")!;
    const seen = new Set<string>();
    for (let i = 0; i < 25; i++) {
      for (const sticker of ["SQUAD SHUTTERBUG", "SQUAD TRAILBLAZER", "TASTE ARCHITECT", "SQUAD SUPERLATIVES"]) {
        if (screen.queryByText(sticker)) seen.add(sticker);
      }
      expect(screen.queryByText(/@alex|@jordan/)).toBeNull(); // no made-up travel buddies
      fireEvent.click(rightTap);
    }
    // Group slides show, from the two members' real photos, check-offs and reviews, but no more than three of them
    // while other slides are left to show.
    expect(seen.size).toBeGreaterThanOrEqual(2);
    expect(seen.size).toBeLessThanOrEqual(3);
  });

  /** Every slide's sticker from the intro to the finale, and how many slides there are. */
  function walk(container: HTMLElement): { stickers: string[]; total: number } {
    const total = container.querySelectorAll(".h-1\\.5.flex-1").length;
    const rightTap = container.querySelector(".cursor-e-resize")!;
    const stickers: string[] = [];
    for (let i = 0; i < total; i++) {
      const sticker = container.querySelector(".wrapped-slide-transition .wp-wrapped-sticker");
      stickers.push(sticker?.textContent ?? "");
      fireEvent.click(rightTap);
    }
    return { stickers, total };
  }

  /** Taps forward to the slide whose sticker matches; false if the story has none. */
  function showSlide(container: HTMLElement, sticker: RegExp): boolean {
    const total = container.querySelectorAll(".h-1\\.5.flex-1").length;
    const rightTap = container.querySelector(".cursor-e-resize")!;
    for (let i = 0; i < total; i++) {
      const el = container.querySelector(".wrapped-slide-transition .wp-wrapped-sticker");
      if (sticker.test(el?.textContent ?? "")) return true;
      fireEvent.click(rightTap);
    }
    return false;
  }

  it("always shows the intro and the finale, with at most 8 slides between", () => {
    const manyPhotos = Array.from({ length: 12 }, (_, i) => ({
      id: `ph${i}`, day: (i % 3) + 1, takenAt: null,
      location: { name: ["Belém Tower", "Alfama", "Sintra", "LX Factory"][i % 4], lat: 38.7, lng: -9.1 },
      caption: null, width: 800, height: 600, uploadedBy: "user-1", uploadedByUsername: "dylan",
      createdAt: "2026-06-01T00:00:00Z",
    }));
    const journal = [1, 1, 2, 3].map((day, i) => ({
      id: `j${i}`, text: `Entry ${i}: a long walk along the river and pastries at sunset`, day, location: null,
      createdBy: "user-1", createdByUsername: "dylan", createdAt: "2026-06-01T00:00:00Z",
    }));
    const { container } = render(
      <TripWrappedStory
        workspace={mockWorkspace}
        benchmark={mockBenchmark}
        photos={manyPhotos as unknown as AlbumPhoto[]}
        journal={journal}
        currentUserId="user-1"
      />
    );
    expect(screen.getByText("Your Year in Journeys")).toBeDefined(); // the intro, first
    const { stickers, total } = walk(container);
    expect(total - 2).toBeLessThanOrEqual(8);
    expect(screen.getByText("Waypoint • Official Wrapped Card")).toBeDefined(); // the finale, last
    // Photos: there are four photo slides it could show, but no more than three.
    const photoSlides = stickers.filter((s) => /VISUAL MEMORIES|PHOTO MAP|SHUTTER MAGNET|SQUAD SHUTTERBUG/.test(s));
    expect(photoSlides.length).toBeLessThanOrEqual(3);
    expect(stickers.some((s) => s.includes("DEAR DIARY"))).toBe(true); // the most journaled day (day 1, 2 entries)
  });

  it("shows no group slides on a solo trip", () => {
    const { container } = render(
      <TripWrappedStory workspace={mockWorkspace} benchmark={mockBenchmark} currentUserId="user-1" />
    );
    const { stickers } = walk(container);
    expect(stickers.filter((s) => /SQUAD|TASTE ARCHITECT|GROUP'S/.test(s))).toEqual([]);
  });

  it("shows how far the trip flew, from its airports, the flight home included", () => {
    const flying: TripWorkspace = {
      ...mockWorkspace,
      route: null,
      trip: {
        ...mockWorkspace.trip,
        tripType: "destination",
        flightRoute: {
          hasFlight: true,
          flight: {
            originAirport: { iata: "JFK", name: "JFK", latitude: 40.6413, longitude: -73.7781 },
            destinationAirport: { iata: "LIS", name: "Lisbon", latitude: 38.7742, longitude: -9.1342 },
            airline: "TAP Air Portugal", flightNumber: "TP202", durationText: "7h", stops: 0,
            segments: [], waypoints: [], isLive: false,
          },
        },
      } as TripWorkspace["trip"],
    };
    const { container } = render(<TripWrappedStory workspace={flying} benchmark={mockBenchmark} />);
    expect(showSlide(container, /AIR MILES/)).toBe(true);
    // JFK to Lisbon is about 5,4xx km; a destination trip flies home too, so about 10,8xx km in all.
    expect(screen.getAllByText(/10,8\d\d/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/flown there and back/).length).toBeGreaterThan(0);
    expect(screen.getByText("LIS → JFK", { exact: false })).toBeDefined();
  });

  it("shows the drive, day by day, a round trip's way home included", () => {
    const driving: TripWorkspace = {
      ...mockWorkspace,
      route: { ...(mockWorkspace.route as NonNullable<TripWorkspace["route"]>), distanceMeters: 1_250_000 },
      trip: { ...mockWorkspace.trip, tripType: "road_trip", isRoundTrip: true, flightRoute: null },
      plan: {
        ...mockWorkspace.plan,
        days: [
          { date: "2026-06-01", dayIndex: 0, kind: "transit", stopName: "Chicago → St. Louis", driveMinutes: 300,
            routeFromKm: 0, routeToKm: 480, activities: [] },
          { date: "2026-06-02", dayIndex: 1, kind: "stay", stopName: "St. Louis", activities: [] },
          { date: "2026-06-03", dayIndex: 2, kind: "transit", stopName: "St. Louis → Chicago", driveMinutes: 300,
            routeFromKm: 480, routeToKm: 1250, activities: [] },
        ],
      },
    };
    const { container } = render(<TripWrappedStory workspace={driving} benchmark={mockBenchmark} />);
    expect(showSlide(container, /HIGHWAY ODOMETER/)).toBe(true);
    expect(screen.getAllByText(/1,250/).length).toBeGreaterThan(0);
    expect(screen.getByText(/there and back/)).toBeDefined();
    expect(screen.getByText(/Day 1 · Chicago → St. Louis/)).toBeDefined();
    expect(screen.getByText("770 km")).toBeDefined(); // day 3, the way home
  });

  it("shows the plan's estimate beside what was really spent, from the costs the group logged", () => {
    const spending = { groupCents: 396_000, myShareCents: 132_000, expenses: 14, travelers: 3 };
    const { container } = render(
      <TripWrappedStory workspace={mockWorkspace} benchmark={mockBenchmark} spending={spending} currentUserId="user-1" />
    );
    expect(showSlide(container, /ESTIMATED VS\. REAL COST/)).toBe(true);
    expect(screen.getAllByText("$1,320").length).toBeGreaterThan(0); // the headline: their share of what was spent
    expect(screen.getByText("Estimated")).toBeDefined();
    expect(screen.getAllByText("$1,500").length).toBe(2); // the plan's estimate, per traveler, and their budget
    expect(screen.getByText("$180 under the estimate")).toBeDefined();
    expect(screen.getByText("$3,960")).toBeDefined(); // the group's total
    expect(screen.getByText("3 travelers")).toBeDefined();
  });

  it("shows only the estimate when no costs were logged", () => {
    const { container } = render(<TripWrappedStory workspace={mockWorkspace} benchmark={mockBenchmark} />);
    expect(showSlide(container, /ESTIMATED ITINERARY COST/)).toBe(true);
    expect(screen.queryByText("Actually spent")).toBeNull();
  });

  it("generateWrappedFinaleImage executes draw commands and returns a blob or null without errors", async () => {
    const mockCtx = {
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      arcTo: vi.fn(),
      arc: vi.fn(),
      closePath: vi.fn(),
      fill: vi.fn(),
      stroke: vi.fn(),
      fillText: vi.fn(),
      fillRect: vi.fn(),
      measureText: vi.fn().mockReturnValue({ width: 120 }),
      createLinearGradient: vi.fn().mockReturnValue({ addColorStop: vi.fn() }),
      createRadialGradient: vi.fn().mockReturnValue({ addColorStop: vi.fn() }),
      save: vi.fn(),
      restore: vi.fn(),
      drawImage: vi.fn(),
      roundRect: vi.fn(), bezierCurveTo: vi.fn(), ellipse: vi.fn(), setLineDash: vi.fn(),
    };

    const origGetContext = HTMLCanvasElement.prototype.getContext;
    const origToBlob = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.getContext = vi.fn().mockReturnValue(mockCtx) as unknown as typeof origGetContext;
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => cb(new Blob(["test"], { type: "image/png" }))) as unknown as typeof origToBlob;

    try {
      const blob = await generateWrappedFinaleImage({
        tripName: "day in indianapolis",
        destinationSummary: "Indianapolis, IN, United States of America",
        travelerPersona: {
          title: "The Completionist Cartographer",
          emoji: "🏆",
          tagline: "Unstoppable voyager who leaves no stone unturned.",
        },
        daysCount: 3,
        totalStops: 7,
        completedCount: 7,
        distanceKm: null,
        photosCount: 5,
        lengthPercentile: 13,
        activityPercentile: 25,
        distancePercentile: 50,
        superlatives: ["The Weekender", "Budget Ninja", "Slow Travel Guru"],
        topRatedLocations: [
          { name: "The Eagle", stars: 5, count: 1, isReviewed: true },
          { name: "The Oakmont", stars: 4, count: 1, isReviewed: true },
          { name: "Indiana Statehouse", stars: 4, count: 1, isReviewed: true },
          { name: "Bakersfield", stars: 4, count: 1, isReviewed: true },
          { name: "Garden Table", stars: 3, count: 1, isReviewed: true },
        ],
        backgroundPhotoUrls: [],
      });

      expect(blob).toBeDefined();
      expect(mockCtx.fillText).toHaveBeenCalledWith(
        "WAYPOINT • OFFICIAL WRAPPED CARD",
        expect.any(Number),
        expect.any(Number)
      );
      expect(mockCtx.fillText).toHaveBeenCalledWith(
        "The Eagle",
        expect.any(Number),
        expect.any(Number)
      );
    } finally {
      HTMLCanvasElement.prototype.getContext = origGetContext;
      HTMLCanvasElement.prototype.toBlob = origToBlob;
    }
  });

  it("puts what was spent on the share image, beside the estimate", async () => {
    const texts: string[] = [];
    const mockCtx = {
      beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), arcTo: vi.fn(), arc: vi.fn(), closePath: vi.fn(),
      fill: vi.fn(), stroke: vi.fn(), fillRect: vi.fn(), save: vi.fn(), restore: vi.fn(), drawImage: vi.fn(),
      roundRect: vi.fn(), bezierCurveTo: vi.fn(), ellipse: vi.fn(), setLineDash: vi.fn(), fillText: vi.fn((t: string) => { texts.push(t); }),
      measureText: vi.fn().mockReturnValue({ width: 120 }),
      createLinearGradient: vi.fn().mockReturnValue({ addColorStop: vi.fn() }),
      createRadialGradient: vi.fn().mockReturnValue({ addColorStop: vi.fn() }),
    };
    const origGetContext = HTMLCanvasElement.prototype.getContext;
    const origToBlob = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.getContext = vi.fn().mockReturnValue(mockCtx) as unknown as typeof origGetContext;
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => cb(new Blob(["x"], { type: "image/png" }))) as unknown as typeof origToBlob;
    const top = ["A", "B", "C", "D", "E"].map((name) => ({ name, stars: 4, count: 2, isReviewed: true }));
    try {
      await generateWrappedFinaleImage({
        tripName: "Lisbon", destinationSummary: "Lisbon", travelerPersona: { title: "T", emoji: "x", tagline: "" },
        daysCount: 3, totalStops: 7, completedCount: 7, distanceKm: null, photosCount: 5, superlatives: [],
        topRatedLocations: top, backgroundPhotoUrls: [],
        spending: { estimatedUsd: 1500, spentUsd: 1320, groupUsd: 3960, travelers: 3 },
      });
      expect(texts).toEqual(expect.arrayContaining([
        "💸 WHAT THE TRIP COST", "YOU SPENT", "$1,320", "ESTIMATED", "$1,500", "GROUP TOTAL · 3", "$3,960",
        "$180 under the estimate",
      ]));
      expect(texts).not.toContain("E"); // a place fewer in the top rated, so the card still fits
      texts.length = 0;
      await generateWrappedFinaleImage({
        tripName: "Lisbon", destinationSummary: "Lisbon", travelerPersona: { title: "T", emoji: "x", tagline: "" },
        daysCount: 3, totalStops: 7, completedCount: 7, distanceKm: null, photosCount: 5, superlatives: [],
        topRatedLocations: top, backgroundPhotoUrls: [],
      });
      expect(texts).not.toContain("💸 WHAT THE TRIP COST");
      expect(texts).toContain("E");
    } finally {
      HTMLCanvasElement.prototype.getContext = origGetContext;
      HTMLCanvasElement.prototype.toBlob = origToBlob;
    }
  });

  it("shows the spending on the finale card too", () => {
    const spending = { groupCents: 396_000, myShareCents: 132_000, expenses: 14, travelers: 3 };
    const { container } = render(
      <TripWrappedStory workspace={mockWorkspace} benchmark={mockBenchmark} spending={spending} currentUserId="user-1" />
    );
    walk(container); // to the finale, the last slide
    expect(screen.getByText("Waypoint • Official Wrapped Card")).toBeDefined();
    expect(screen.getByText("💸 What the trip cost")).toBeDefined();
    expect(screen.getByText("You spent")).toBeDefined();
  });

  it("shows the activity most of the group picked as their favorite", () => {
    const review = (uid: string, username: string, key: string, name: string) => ({
      uid, username, stars: 5, text: "", favoriteKey: key, favoriteName: name, favoriteDay: 2, createdAt: "", updatedAt: "",
    });
    const tripReviews = {
      reviews: [review("user-1", "dylan", "p2", "Jerónimos Monastery"), review("user-2", "ana", "p1", "Belém Tower"),
                review("user-3", "sam", "p1", "Belém Tower")],
      mine: review("user-1", "dylan", "p2", "Jerónimos Monastery"),
      average: 5, count: 3,
      favorites: {
        p1: { name: "Belém Tower", day: 2, count: 2, uids: ["user-2", "user-3"] },
        p2: { name: "Jerónimos Monastery", day: 2, count: 1, uids: ["user-1"] },
      },
    };
    const { container } = render(
      <TripWrappedStory workspace={mockWorkspace} benchmark={mockBenchmark} tripReviews={tripReviews} currentUserId="user-1" />
    );
    expect(showSlide(container, /FAN FAVORITE/)).toBe(true);
    expect(screen.getByText("2 of you picked it as the best of the trip")).toBeDefined();
    expect(screen.getByText("@ana, @sam")).toBeDefined();
    expect(screen.getByText("Jerónimos Monastery")).toBeDefined(); // their own, different pick
  });
});
