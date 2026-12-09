import { describe, expect, it } from "vitest";

import type { FlightRouteResult, PinnedItem, PlanDay, StayHotels } from "@/lib/api";
import { buildTripLogistics, placeAroundVisits } from "@/lib/calendarLogistics";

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


describe("buildTripLogistics with imported bookings", () => {
  const booking = (id: string, date: string, startTime: string, endTime: string,
                   b: Partial<NonNullable<PinnedItem["booking"]>>): PinnedItem => ({
    id, title: b.type === "hotel" ? "The Jane" : `Flight ${id}`, date, startTime, endTime, kind: "booking",
    addedBy: "u1", addedAt: "", flagged: false, venue: { name: "x", lat: 0, lng: 0 },
    booking: { type: "flight", ...b },
  });
  const hotel = booking("h1", "2026-06-01", "15:00", "15:30",
                        { type: "hotel", endDate: "2026-06-04", endTime: "11:00", confirmationNumber: "JANE-77" });
  const suggested = { hasHotels: true, destination: "LA", nights: 3, options: [], budgetOptions: [],
                      hotel: { id: "s", name: "Suggested Inn", totalPriceUsd: 500 } } as unknown as StayHotels["hotels"];

  it("checks in and out of a booked hotel at its times, in place of the suggested one", () => {
    const byDay = buildTripLogistics({
      dates: DATES, tripType: "destination", destinationName: "Los Angeles, CA", hotelOptions: suggested,
      pinnedItems: [hotel],
    });
    const all = [...byDay.values()].flat();
    expect(all.some((i) => i.title.includes("Suggested Inn"))).toBe(false);
    expect(byDay.get("2026-06-01")?.find((i) => i.kind === "checkin")).toMatchObject({
      title: "Check in: The Jane", time: "15:00", detail: "3 nights · Booked · Confirmation JANE-77",
    });
    expect(byDay.get("2026-06-02")?.map((i) => i.title)).toEqual(["Night at The Jane"]);
    expect(byDay.get("2026-06-04")?.[0]).toMatchObject({ kind: "checkout", title: "Check out: The Jane", time: "11:00" });
  });

  it("keeps the suggested hotel on the nights a booking doesn't cover, and shows a booking with hotels off", () => {
    const short = booking("h2", "2026-06-01", "15:00", "15:30", { type: "hotel", endDate: "2026-06-02", endTime: "10:00" });
    const byDay = buildTripLogistics({
      dates: DATES, tripType: "destination", destinationName: "LA", hotelOptions: suggested, pinnedItems: [short],
    });
    expect(byDay.get("2026-06-03")?.map((i) => i.title)).toEqual(["Night at Suggested Inn"]);
    expect(byDay.get("2026-06-04")?.[0].title).toBe("Check out: Suggested Inn");
    const off = buildTripLogistics({ dates: DATES, tripType: "destination", hotelsEnabled: false, pinnedItems: [short] });
    expect(off.get("2026-06-02")?.[0].title).toBe("Check out: The Jane");
  });

  it("a booked flight home replaces the return, and a booked flight there says the way home isn't booked", () => {
    const out = booking("out", "2026-06-01", "08:05", "10:40", {
      endTime: "10:40", confirmationNumber: "SKY4R7",
      flight: { fromAirport: "ORD", toAirport: "LAX", airline: "Delta", flightNumber: "DL 1" },
    });
    const bookedHome = { ...flight([]), id: "booking-out", provider: "booking" as const };
    const there = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: bookedHome, pinnedItems: [out] });
    expect(there.get("2026-06-01")).toEqual([expect.objectContaining({
      title: "Flight ORD → LAX", time: "08:05", endTime: "10:40", detail: "Delta DL 1 · Booked · Confirmation SKY4R7",
    })]);
    expect(there.get("2026-06-04")?.[0]).toMatchObject({ title: "Return flight LAX → ORD", detail: "Not booked yet" });

    const back = booking("back", "2026-06-04", "17:00", "23:10", { flight: { fromAirport: "LAX", toAirport: "ORD" } });
    const home = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: bookedHome, pinnedItems: [out, back] });
    expect(home.get("2026-06-04")?.map((i) => i.title)).toEqual(["Flight LAX → ORD"]);
  });
});

describe("an estimated flight in the calendar", () => {
  it("marks its price as an estimate, and a real fare's as not", () => {
    const leg = [{ from: ORD, to: LAX, dep: "2026-06-01T08:05:00", arr: "2026-06-01T10:40:00" }];
    const estimated = buildTripLogistics({
      dates: DATES, tripType: "destination", destinationName: "Los Angeles, CA",
      homeFlight: { ...flight(leg), isLive: false, provider: "estimate", estimated: true },
    });
    expect(estimated.get("2026-06-01")?.[0]).toMatchObject({ priceUsd: 420, priceEstimated: true });

    const real = buildTripLogistics({ dates: DATES, tripType: "destination", destinationName: "Los Angeles, CA",
                                      homeFlight: flight(leg) });
    expect(real.get("2026-06-01")?.[0]).toMatchObject({ priceUsd: 420, priceEstimated: false });
  });
});

describe("placing logistics around the day's visits", () => {
  const DCA = { iata: "DCA", name: "Reagan", latitude: 38.8, longitude: -77.0 };
  const LGA = { iata: "LGA", name: "LaGuardia", latitude: 40.7, longitude: -73.8 };
  // A morning flight, a connection that leaves at 5:59 PM, and a visit at 8:45 PM after landing.
  const connecting = flight([
    { from: ORD, to: DCA, dep: "2026-06-01T06:00:00", arr: "2026-06-01T07:54:00" },
    { from: DCA, to: LGA, dep: "2026-06-01T17:59:00", arr: "2026-06-01T19:11:00" },
  ]);
  const day = (startTime: string) =>
    ({ date: "2026-06-01", dayIndex: 0, kind: "stay", stopName: "New York",
       activities: [{ startTime, endTime: "21:45" }] }) as unknown as PlanDay;

  it("puts an evening flight before a visit that starts after it", () => {
    const byDay = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: connecting,
                                       hotelsEnabled: false, planDays: [day("20:45")] });
    expect(byDay.get("2026-06-01")?.map((i) => [i.title, i.when])).toEqual([
      ["Flight ORD → DCA", "start"],
      ["Flight DCA → LGA", "start"],
    ]);
  });

  it("keeps a flight after the visits when it leaves after the first one starts", () => {
    const byDay = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: connecting,
                                       hotelsEnabled: false, planDays: [day("10:00")] });
    expect(byDay.get("2026-06-01")?.map((i) => i.when)).toEqual(["start", "end"]);
  });

  it("leaves untimed items and days without visits as they were", () => {
    const items = buildTripLogistics({ dates: DATES, tripType: "destination", homeFlight: connecting,
                                       hotelsEnabled: false }).get("2026-06-01") ?? [];
    expect(items.map((i) => i.when)).toEqual(["start", "end"]);
    const untimed = { id: "x", kind: "checkin" as const, date: "2026-06-01", when: "end" as const, title: "Check in" };
    expect(placeAroundVisits([untimed], ["20:45"])[0].when).toBe("end");
  });
});
