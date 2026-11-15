import { describe, expect, it } from "vitest";

import { albumPlaces, dayOfTrip, nearestPlace } from "@/lib/albumPhoto";
import type { PlanDay, PlanStop } from "@/lib/api";

const TRIP = { startDate: "2026-06-01", endDate: "2026-06-05" };

const day = (date: string, activities: Partial<PlanDay["activities"][number]>[]): PlanDay =>
  ({ date, dayIndex: 0, kind: "explore", stopName: "Lisbon", activities }) as unknown as PlanDay;
const DAYS = [
  day("2026-06-01", [
    { placeId: "belem", name: "Belém Tower", location: { lat: 38.6916, lng: -9.216 } },
    { placeId: "lunch", name: "Pastéis de Belém", isMeal: true, location: { lat: 38.6975, lng: -9.2032 } },
  ]),
  day("2026-06-02", [
    { placeId: "castle", name: "São Jorge Castle", location: { lat: 38.7139, lng: -9.1335 } },
    { placeId: "belem", name: "Belém Tower", location: { lat: 38.6916, lng: -9.216 } }, // again: listed once
  ]),
];
const STOPS = [{ index: 0, query: "Lisbon", name: "Lisbon", placeId: "lisbon", location: { lat: 38.7223, lng: -9.1393 },
  radiusKm: 10 }] as PlanStop[];

describe("filling in a photo's day and place", () => {
  it("counts the trip's days from the date it was taken", () => {
    expect(dayOfTrip(TRIP, "2026-06-01T09:00:00")).toBe(1);
    expect(dayOfTrip(TRIP, "2026-06-05T23:59:00")).toBe(5);
    expect(dayOfTrip(TRIP, "2026-05-31T23:00:00")).toBeNull(); // before the trip
    expect(dayOfTrip(TRIP, "2026-06-06T00:10:00")).toBeNull();
    expect(dayOfTrip(TRIP, null)).toBeNull();
  });

  it("offers each planned place once, by its day, then the destinations; never meals", () => {
    const places = albumPlaces(DAYS, STOPS);
    expect(places.map((p) => [p.name, p.day ?? null])).toEqual([
      ["Belém Tower", 1], ["São Jorge Castle", 2], ["Lisbon", null]]);
  });

  it("picks the planned place a photo was taken at, else the city around it, else none", () => {
    const places = albumPlaces(DAYS, STOPS);
    expect(nearestPlace(places, { lat: 38.6920, lng: -9.2150 })?.name).toBe("Belém Tower"); // a few hundred metres
    expect(nearestPlace(places, { lat: 38.7369, lng: -9.1427 })?.name).toBe("Lisbon"); // in the city, near no place
    expect(nearestPlace(places, { lat: 41.1579, lng: -8.6291 })).toBeNull(); // Porto: not on this trip
    expect(nearestPlace(places, null)).toBeNull();
  });

  it("lists a place planned on two days under both, and tells which days a place can be picked for", async () => {
    const { onDay } = await import("@/lib/albumPhoto");
    const places = albumPlaces(DAYS, STOPS);
    const belem = places.find((p) => p.name === "Belém Tower")!;
    expect(belem.days).toEqual([1, 2]); // on day 1 and again on day 2
    const castle = places.find((p) => p.name === "São Jorge Castle")!;
    const lisbon = places.find((p) => p.name === "Lisbon")!;
    expect([onDay(castle, 1), onDay(castle, 2), onDay(castle, null)]).toEqual([false, true, true]);
    expect([onDay(belem, 2), onDay(lisbon, 1), onDay(lisbon, 2)]).toEqual([true, true, true]); // destinations: any day
  });
});

