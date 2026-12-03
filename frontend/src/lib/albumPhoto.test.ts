import { describe, expect, it } from "vitest";

import { albumPlaces, dayOfTrip, nearestPlace } from "@/lib/albumPhoto";
import type { TripLocation } from "@/components/planning/types";
import type { AlbumPhoto, JournalEntry, PlanDay, PlanStop } from "@/lib/api";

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

  it("matches album photos to an itinerary location by placeId or name and day", async () => {
    const { photosForLocation } = await import("@/lib/albumPhoto");
    const photos = [
      { id: "p1", day: 1, location: { name: "Belém Tower", placeId: "belem" }, caption: "Tower morning" },
      { id: "p2", day: 2, location: { name: "Belém Tower", placeId: "belem" }, caption: "Tower evening" },
      { id: "p3", day: 1, location: { name: "São Jorge Castle", placeId: "castle" }, caption: "Castle view" },
      { id: "p4", day: null, location: { name: "belém tower", placeId: null }, caption: "Loose match" },
    ] as unknown as AlbumPhoto[];

    const belemLocDay1 = { id: "l1", name: "Belém Tower", placeId: "belem", dayNumber: 1 } as unknown as TripLocation;
    const belemLocDay2 = { id: "l2", name: "Belém Tower", placeId: "belem", dayNumber: 2 } as unknown as TripLocation;
    const castleLoc = { id: "l3", name: "São Jorge Castle", placeId: "castle", dayNumber: 1 } as unknown as TripLocation;

    expect(photosForLocation(photos, belemLocDay1).map((p) => p.id)).toEqual(["p1", "p2", "p4"]);
    expect(photosForLocation(photos, belemLocDay2).map((p) => p.id)).toEqual(["p1", "p2", "p4"]);
    expect(photosForLocation(photos, castleLoc).map((p) => p.id)).toEqual(["p3"]);
  });

  it("matches journal entries to an itinerary location by placeId or name and day", async () => {
    const { entriesForLocation } = await import("@/lib/albumPhoto");
    const entries = [
      { id: "e1", day: 1, location: { name: "Belém Tower", placeId: "belem" }, text: "Loved the climb", createdByUsername: "ana" },
      { id: "e2", day: 2, location: { name: "São Jorge Castle", placeId: "castle" }, text: "Peacocks everywhere", createdByUsername: "ana" },
    ] as unknown as JournalEntry[];

    const belemLoc = { id: "l1", name: "Belém Tower", placeId: "belem", dayNumber: 1 } as unknown as TripLocation;
    const castleLoc = { id: "l2", name: "São Jorge Castle", placeId: "castle", dayNumber: 2 } as unknown as TripLocation;

    expect(entriesForLocation(entries, belemLoc).map((e) => e.id)).toEqual(["e1"]);
    expect(entriesForLocation(entries, castleLoc).map((e) => e.id)).toEqual(["e2"]);
  });
});

