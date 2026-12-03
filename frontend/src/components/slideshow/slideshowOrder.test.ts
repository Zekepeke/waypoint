import { describe, expect, it } from "vitest";

import { buildSlideshow } from "@/components/slideshow/slideshowOrder";
import type { AlbumPhoto, PlanDay, PlanStop } from "@/lib/api";

const TRIP = { startDate: "2026-06-01", endDate: "2026-06-03" };

const activity = (name: string, placeId: string) =>
  ({ placeId, name, category: "sight", startTime: "09:00", endTime: "10:00" });
const PLAN = {
  days: [
    { date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon",
      activities: [activity("Belém Tower", "belem"), activity("Jerónimos", "jero"), activity("Alfama", "alfama")] },
    { date: "2026-06-02", dayIndex: 1, kind: "explore", stopName: "Lisbon",
      activities: [activity("Sintra", "sintra"), activity("Cabo da Roca", "cabo")] },
  ] as unknown as PlanDay[],
  stops: [{ index: 0, query: "Lisbon", name: "Lisbon", placeId: "lisbon", location: { lat: 0, lng: 0 }, radiusKm: 10 }] as unknown as PlanStop[],
};

let n = 0;
const photo = (id: string, extra: Partial<AlbumPhoto> = {}): AlbumPhoto => ({
  id, day: 1, takenAt: null, location: null, caption: null, width: 800, height: 600, uploadedBy: "u1",
  uploadedByUsername: "ana", createdAt: `2026-06-10T00:00:${String(n++).padStart(2, "0")}Z`, ...extra,
} as AlbumPhoto);
const at = (name: string, placeId?: string) => ({ name, placeId: placeId ?? null });
const ids = (photos: AlbumPhoto[]) => buildSlideshow(photos, PLAN, TRIP).map((s) => s.photo.id);

describe("the slideshow's order", () => {
  it("goes day by day, through each day's places in the order the trip visited them", () => {
    const photos = [
      photo("alfama", { location: at("Alfama", "alfama"), takenAt: "2026-06-01T18:00:00" }),
      photo("sintra", { day: 2, location: at("Sintra", "sintra"), takenAt: "2026-06-02T10:00:00" }),
      photo("belem-2", { location: at("Belém Tower", "belem"), takenAt: "2026-06-01T09:40:00" }),
      photo("belem-1", { location: at("Belém Tower", "belem"), takenAt: "2026-06-01T09:10:00" }),
      photo("jero", { location: at("jerónimos") }), // matched by name, no time
    ];
    const slides = buildSlideshow(photos, PLAN, TRIP);
    expect(slides.map((s) => s.photo.id)).toEqual(["belem-1", "belem-2", "jero", "alfama", "sintra"]);
    expect(slides.map((s) => [s.day, s.place, s.firstOfDay, s.firstOfPlace])).toEqual([
      [1, "Belém Tower", true, true], [1, "Belém Tower", false, false], [1, "Jerónimos", false, true],
      [1, "Alfama", false, true], [2, "Sintra", true, true],
    ]);
  });

  it("shows a day's other photos between its places, where their time puts them", () => {
    const photos = [
      photo("belem", { location: at("Belém Tower", "belem"), takenAt: "2026-06-01T09:00:00" }),
      photo("alfama", { location: at("Alfama", "alfama"), takenAt: "2026-06-01T17:00:00" }),
      photo("lunch", { takenAt: "2026-06-01T13:00:00" }),
      photo("tram", { location: at("Lisbon", "lisbon"), takenAt: "2026-06-01T15:00:00" }), // the city, not a stop
      photo("breakfast", { takenAt: "2026-06-01T07:30:00" }),
      photo("night", { takenAt: "2026-06-01T23:00:00" }),
    ];
    const slides = buildSlideshow(photos, PLAN, TRIP);
    expect(slides.map((s) => s.photo.id)).toEqual(["breakfast", "belem", "lunch", "tram", "alfama", "night"]);
    expect(slides.filter((s) => s.between).map((s) => s.photo.id)).toEqual(["breakfast", "lunch", "tram", "night"]);
  });

  it("spreads photos with no time evenly between the day's places", () => {
    const photos = [
      photo("belem", { location: at("Belém Tower", "belem") }),
      photo("jero", { location: at("Jerónimos", "jero") }),
      photo("alfama", { location: at("Alfama", "alfama") }),
      photo("x1"), photo("x2"), photo("x3"), photo("x4"),
    ];
    expect(ids(photos)).toEqual(["belem", "x1", "x2", "jero", "x3", "x4", "alfama"]);
  });

  it("puts a day's photos after its only place, and a day with no places in order of time", () => {
    expect(ids([photo("x1"), photo("belem", { location: at("Belém Tower", "belem") })])).toEqual(["belem", "x1"]);
    expect(ids([
      photo("late", { day: 3, takenAt: "2026-06-03T20:00:00" }),
      photo("early", { day: 3, takenAt: "2026-06-03T08:00:00" }),
    ])).toEqual(["early", "late"]);
  });

  it("takes a photo's day from its date when it has none, and leaves undated ones for the end", () => {
    const photos = [
      photo("loose", { day: null }),
      photo("cabo", { day: null, takenAt: "2026-06-02T19:00:00", location: at("Cabo da Roca", "cabo") }),
      photo("belem", { location: at("Belém Tower", "belem") }),
    ];
    const slides = buildSlideshow(photos, PLAN, TRIP);
    expect(slides.map((s) => [s.photo.id, s.day, s.place])).toEqual([
      ["belem", 1, "Belém Tower"], ["cabo", 2, "Cabo da Roca"], ["loose", null, null],
    ]);
  });

  it("only counts a place on the day it's planned for", () => {
    // Sintra is day 2's: a day-1 photo tagged with it goes between day 1's places.
    const slides = buildSlideshow([photo("s", { location: at("Sintra", "sintra") })], PLAN, TRIP);
    expect(slides[0]).toMatchObject({ day: 1, place: null, between: true });
  });
});
