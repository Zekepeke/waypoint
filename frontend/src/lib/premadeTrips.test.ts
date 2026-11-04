import { describe, expect, it } from "vitest";

import { matchesFilters, type TripFilters } from "@/components/landing/filters";
import type { FeaturedTrip } from "@/lib/api";
import { contentFor, durationBucket, premadeContent, routeMotif, shelfTrips } from "@/lib/premadeTrips";

/**
 * The seeded trips' lengths (backend/app/premade/data.py; its test pins the same numbers). The shelf reads them from
 * the API, so the filter counts below are only as true as this table.
 */
const SEEDED_DAYS: Record<string, number> = {
  lisbon: 5, pch: 7, smokies: 3, tokyo: 6, chicago: 3, route66: 10, yosemite: 4, "mexico-city": 5, italy: 9, kyoto: 4,
};

const featured: FeaturedTrip[] = Object.entries(SEEDED_DAYS).map(([slug, days]) => ({
  id: `premade-${slug}`,
  name: slug,
  tripType: "destination",
  destinationSummary: slug,
  days,
  stops: days * 3,
  route: [{ lat: 10, lng: 10 }, { lat: 11, lng: 12 }],
}));

const ALL: TripFilters = { region: "all", style: "all", duration: "all" };
const count = (f: Partial<TripFilters>) => shelfTrips(featured).filter((t) => matchesFilters(t, { ...ALL, ...f })).length;

describe("the premade shelf's filters", () => {
  it("has ten trips, one curated entry for each seeded trip", () => {
    expect(premadeContent.map((c) => c.slug).sort()).toEqual(Object.keys(SEEDED_DAYS).sort());
    expect(shelfTrips(featured)).toHaveLength(10);
  });

  it("shows at least two trips for every region, style and length", () => {
    for (const region of ["europe", "asia", "north-america"]) expect(count({ region }), region).toBeGreaterThanOrEqual(2);
    for (const style of ["city", "road", "outdoors", "food"] as const) expect(count({ style }), style).toBeGreaterThanOrEqual(2);
    for (const duration of ["weekend", "short", "week", "extended"]) expect(count({ duration }), duration).toBeGreaterThanOrEqual(2);
  });

  it("counts match the table in the plan", () => {
    expect([count({ region: "europe" }), count({ region: "asia" }), count({ region: "north-america" })]).toEqual([2, 2, 6]);
    expect([count({ style: "city" }), count({ style: "road" }), count({ style: "outdoors" }), count({ style: "food" })]).toEqual([3, 3, 2, 2]);
    expect([count({ duration: "weekend" }), count({ duration: "short" }), count({ duration: "week" }), count({ duration: "extended" })]).toEqual([2, 4, 2, 2]);
  });

  it("filters by the real trip's length, not a stored number", () => {
    const longer = featured.map((t) => (t.id === "premade-chicago" ? { ...t, days: 10 } : t));
    const chicago = shelfTrips(longer).find((t) => t.content.slug === "chicago")!;
    expect(matchesFilters(chicago, { ...ALL, duration: "extended" })).toBe(true);
    expect(matchesFilters(chicago, { ...ALL, duration: "weekend" })).toBe(false);
  });

  it("combines filters", () => {
    expect(count({ region: "europe", style: "road" })).toBe(1);
    expect(count({ region: "asia", duration: "week" })).toBe(1);
  });
});

describe("shelfTrips and contentFor", () => {
  it("ignores trips with no curated content and keeps the curated order", () => {
    const withStranger = [{ ...featured[0], id: "premade-unknown" }, ...[...featured].reverse()];
    const slugs = shelfTrips(withStranger).map((t) => t.content.slug);
    expect(slugs).toEqual(premadeContent.map((c) => c.slug));
  });

  it("finds content by trip id only for premade ids", () => {
    expect(contentFor("premade-kyoto")?.title).toBe("Kyoto in four days");
    expect(contentFor("kyoto")).toBeUndefined();
    expect(contentFor("premade-nowhere")).toBeUndefined();
  });

  it("buckets lengths as the hero's Duration menu words them", () => {
    expect([2, 3, 4, 5, 6, 8, 9, 14].map(durationBucket)).toEqual(
      ["weekend", "weekend", "short", "short", "week", "week", "extended", "extended"]);
  });
});

describe("routeMotif", () => {
  it("fits the path in the card's box, west to east when the trip runs that way", () => {
    const m = routeMotif([{ lat: 41.9, lng: -87.6 }, { lat: 38.6, lng: -90.2 }, { lat: 34, lng: -118.5 }]);
    expect(m.d.startsWith("M")).toBe(true);
    for (const [x, y] of [m.start, m.end]) {
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(300);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(200);
    }
    expect(m.start[0]).toBeGreaterThan(m.end[0]); // Chicago is east of Santa Monica
    const nums = (m.d.match(/-?\d+(\.\d+)?/g) ?? []).map(Number);
    expect(nums.every((n) => n >= -40 && n <= 340)).toBe(true);
  });

  it("gives a trip with one point, or one spot, a straight line", () => {
    expect(routeMotif([{ lat: 1, lng: 1 }]).d).toBe("M80 100 L220 100");
    expect(routeMotif([{ lat: 1, lng: 1 }, { lat: 1, lng: 1 }]).d).toBe("M80 100 L220 100");
  });
});
