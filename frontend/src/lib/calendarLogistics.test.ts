import { describe, expect, it } from "vitest";

import type { FlightRouteResult, PlanDay, StayHotels } from "@/lib/api";
import { buildTripLogistics } from "@/lib/calendarLogistics";

const DATES = ["2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04"];
const ORD = { iata: "ORD", name: "O'Hare", latitude: 41.9, longitude: -87.9 };
const LAX = { iata: "LAX", name: "LAX", latitude: 33.9, longitude: -118.4 };

function flight(segments: { from: typeof ORD; to: typeof ORD; dep: string; arr: string }[]): FlightRouteResult {
  return {
    airline: "Delta", flightNumber: "DL1", originAirport: ORD, destinationAirport: LAX, durationText: "4h 30m",
    priceUsd: 420, stops: segments.length - 1, isLive: true, provider: "ignav", waypoints: [],
    segments: segments.map((s, i) => ({
      origin: s.from, destination: s.to, airline: "Delta", flightNumber: `DL${i + 1}`,
      departingAt: s.dep, arrivingAt: s.arr, duration: "2h",
    })),
  } as FlightRouteResult;
}

function stay(name: string, checkIn: string, checkOut: string, dates: string[]): StayHotels {
  return {
    kind: "stop", name, latitude: 0, longitude: 0, checkInDate: checkIn, checkOutDate: checkOut, nights: dates.length,
    dates,
    hotels: { hasHotels: true, options: [], hotel: { id: "h", name: `${name} Inn`, totalPriceUsd: 300 } },
  } as unknown as StayHotels;
}

describe("buildTripLogistics", () => {
  it("puts each flight segment on the day it leaves, at its time, and the return on the last day", () => {
    const byDay = buildTripLogistics({
      dates: DATES,
      tripType: "destination",
      homeFlight: flight([{ from: ORD, to: LAX, dep: "2026-06-01T08:05:00", arr: "2026-06-01T10:40:00" }]),
      destinationName: "Los Angeles, CA",
    });
    const first = byDay.get("2026-06-01") ?? [];
    expect(first[0]).toMatchObject({ kind: "flight", title: "Flight ORD → LAX", time: "08:05", endTime: "10:40", when: "start" });
    expect(byDay.get("2026-06-04")?.[0]).toMatchObject({ kind: "flight", when: "end", title: "Return flight LAX → ORD" });
  });

  it("shows the flight home at its own times when the round trip kept them", () => {
    const home = flight([{ from: ORD, to: LAX, dep: "2026-06-01T08:05:00", arr: "2026-06-01T10:40:00" }]);
    home.returnSegments = [{ origin: LAX, destination: ORD, airline: "Delta", flightNumber: "DL9",
                             departingAt: "2026-06-04T13:10:00", arrivingAt: "2026-06-04T19:05:00", duration: "3h 55m" }];
    const byDay = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: home, destinationName: "Los Angeles, CA" });
    expect(byDay.get("2026-06-04")?.[0]).toMatchObject({
      kind: "flight", title: "Flight LAX → ORD", time: "13:10", endTime: "19:05", detail: "Delta DL9",
    });
  });

  it("an evening flight goes after the day's visits", () => {
    const byDay = buildTripLogistics({
      dates: DATES, tripType: "destination",
      homeFlight: flight([{ from: ORD, to: LAX, dep: "2026-06-01T18:30:00", arr: "2026-06-01T21:00:00" }]),
    });
    expect(byDay.get("2026-06-01")?.[0].when).toBe("end");
  });

  it("checks in, sleeps and checks out of each stay, and shows each driving day's drive", () => {
    const planDays = [
      { date: "2026-06-03", dayIndex: 2, kind: "transit", stopName: "Nice", driveMinutes: 200, activities: [],
        routeFromKm: 0, routeToKm: 300 },
    ] as unknown as PlanDay[];
    const byDay = buildTripLogistics({
      dates: DATES, tripType: "road_trip", planDays,
      stays: [stay("Paris", "2026-06-01", "2026-06-03", ["2026-06-01", "2026-06-02"]),
              stay("Nice", "2026-06-03", "2026-06-04", ["2026-06-03"])],
    });
    expect(byDay.get("2026-06-01")?.map((i) => i.kind)).toEqual(["checkin"]);
    expect(byDay.get("2026-06-02")?.map((i) => i.title)).toEqual(["Night at Paris Inn"]);
    const third = byDay.get("2026-06-03") ?? [];
    expect(third.map((i) => i.kind)).toEqual(["checkout", "drive", "checkin"]);
    expect(third[1]).toMatchObject({ title: "Drive to Nice", durationText: "3 hr 20 min" });
  });

  it("leaves hotels out when the trip doesn't suggest them", () => {
    const byDay = buildTripLogistics({
      dates: DATES, tripType: "road_trip", hotelsEnabled: false,
      stays: [stay("Paris", "2026-06-01", "2026-06-03", ["2026-06-01", "2026-06-02"])],
    });
    expect(byDay.size).toBe(0);
  });
});
