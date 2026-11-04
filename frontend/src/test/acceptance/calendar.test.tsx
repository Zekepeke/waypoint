/**
 * Acceptance: the calendar shows the trip's flights and travel times and its hotels.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LogisticsChips, LogisticsTimeline } from "@/components/calendar/TripLogistics";
import type { PlanDay, SideTripFlights, StayHotels } from "@/lib/api";
import { buildTripLogistics } from "@/lib/calendarLogistics";

import { flight, hotel } from "./fixtures";

const DATES = ["2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"];

function stay(name: string, checkInDate: string, checkOutDate: string, dates: string[], hotelName: string): StayHotels {
  const chosen = hotel(hotelName, 200 * dates.length);
  return {
    kind: "stop", name, latitude: 0, longitude: 0, checkInDate, checkOutDate, nights: dates.length, dates,
    hotels: { hasHotels: true, options: [chosen], hotel: chosen },
  } as unknown as StayHotels;
}

const sideTrips = {
  mode: "flight",
  legs: [{
    index: 0, kind: "round_trip", origin: "Los Angeles, CA", destination: "San Diego, CA",
    departDate: "2026-12-06", returnDate: "2026-12-07", hasFlight: true,
    flight: flight("Alaska Airlines", 120, { departingAt: "2026-12-06T17:30:00", arrivingAt: "2026-12-06T18:25:00" }),
  }],
} as unknown as SideTripFlights;

const logistics = buildTripLogistics({
  dates: DATES,
  tripType: "destination",
  homeFlight: flight("Delta Air Lines", 500),
  originName: "Chicago, IL",
  destinationName: "Los Angeles, CA",
  sideTripFlights: sideTrips,
  stays: [
    stay("Los Angeles, CA", "2026-12-04", "2026-12-06", ["2026-12-04", "2026-12-05"], "Downtown Inn"),
    stay("San Diego, CA", "2026-12-06", "2026-12-07", ["2026-12-06"], "Harbor Hotel"),
    stay("Los Angeles, CA", "2026-12-07", "2026-12-08", ["2026-12-07"], "Downtown Inn"),
  ],
});

describe("the calendar's flights, travel and hotels", () => {
  it("shows the flight there at its times, and the hotel checked into that evening", () => {
    render(<LogisticsTimeline items={logistics.get("2026-12-04") ?? []} />);
    expect(screen.getByText("Flight ORD → LAX")).toBeInTheDocument();
    expect(screen.getByText(/8:05 AM – 10:40 AM/)).toBeInTheDocument();
    expect(screen.getByText("Check in: Downtown Inn")).toBeInTheDocument();
  });

  it("shows a side trip's flight on its day, after checking out of the hotel before it", () => {
    const day = logistics.get("2026-12-06") ?? [];
    expect(day.map((i) => i.kind)).toEqual(["checkout", "flight", "checkin"]);
    render(<LogisticsChips items={day} />);
    expect(screen.getByText("Check out: Downtown Inn")).toBeInTheDocument();
    expect(screen.getByText("Check in: Harbor Hotel")).toBeInTheDocument();
  });

  it("shows the flight home on the last day", () => {
    const last = logistics.get("2026-12-08") ?? [];
    expect(last.some((i) => i.kind === "flight" && i.title === "Return flight LAX → ORD")).toBe(true);
  });

  it("shows each night of a stay", () => {
    expect((logistics.get("2026-12-05") ?? []).map((i) => i.title)).toEqual(["Night at Downtown Inn"]);
  });

  it("shows a road trip's long drives with their times", () => {
    const planDays = [{ date: "2026-12-05", dayIndex: 1, kind: "transit", stopName: "Phoenix", driveMinutes: 384,
                        routeFromKm: 0, routeToKm: 620, activities: [] }] as unknown as PlanDay[];
    const road = buildTripLogistics({ dates: DATES, tripType: "road_trip", planDays });
    render(<LogisticsTimeline items={road.get("2026-12-05") ?? []} />);
    expect(screen.getByText("Drive to Phoenix")).toBeInTheDocument();
    expect(screen.getByText(/6 hr 24 min/)).toBeInTheDocument();
  });
});


describe("a destination trip's day home", () => {
  // Los Angeles, then San Diego, and the last day only the way home: back from San Diego, then home from Los Angeles.
  const dayHome = buildTripLogistics({
    dates: DATES,
    tripType: "destination",
    homeFlight: flight("Delta Air Lines", 500),
    originName: "Chicago, IL",
    destinationName: "Los Angeles, CA",
    sideTripFlights: {
      mode: "flight",
      legs: [{
        index: 0, kind: "round_trip", origin: "Los Angeles, CA", destination: "San Diego, CA",
        departDate: "2026-12-06", returnDate: "2026-12-08", hasFlight: true,
        flight: flight("Alaska Airlines", 120, { departingAt: "2026-12-06T09:30:00", arrivingAt: "2026-12-06T10:25:00" }),
      }],
    } as unknown as SideTripFlights,
    stays: [
      stay("Los Angeles, CA", "2026-12-04", "2026-12-06", ["2026-12-04", "2026-12-05"], "Downtown Inn"),
      stay("San Diego, CA", "2026-12-06", "2026-12-08", ["2026-12-06", "2026-12-07"], "Harbor Hotel"),
    ],
  });

  it("checks out, flies back from the additional destination, then flies home, in that order", () => {
    const day = dayHome.get("2026-12-08") ?? [];
    // the side trip's way back first (leg0-return), the flight home last (home-return)
    expect(day.map((i) => i.id)).toEqual(["stay-2026-12-06-stop-out", "leg0-return", "home-return"]);
    expect(day[0].title).toBe("Check out: Harbor Hotel");
    expect(day[2].detail).toMatch(/Delta Air Lines/);
  });
});
