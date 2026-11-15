import { describe, expect, it } from "vitest";

import type { TripLocation } from "@/app/trip-planning/page";
import type { PinnedItemAdded } from "@/lib/api";
import {
  insertVisit,
  isPinned,
  removeVisit,
  replaceVisit,
  retimeVisit,
  toPlanEdit,
  visitsOn,
} from "@/lib/itineraryEdits";
import { defaultEnd, priceLabel, summarizeAdded } from "@/lib/pinnedEvents";
import type { PlanDaySummary } from "@/lib/tripAdapter";

const DAYS: PlanDaySummary[] = [
  { dayNumber: 1, planDate: "2026-11-02", dayTitle: "Day 1 · Barcelona", dayDate: "Mon, Nov 2" },
  { dayNumber: 2, planDate: "2026-11-03", dayTitle: "Day 2 · Barcelona", dayDate: "Tue, Nov 3" },
];

function visit(id: string, start: string, end: string, extra: Partial<TripLocation> = {}): TripLocation {
  return { id, placeId: id, name: id, dayNumber: 1, planDate: "2026-11-02", startTime: start, endTime: end, ...extra };
}

const OPERA: TripLocation = visit("pin-p1", "20:00", "22:00", {
  placeId: null, name: "Opera", source: "pinned", pinnedId: "p1",
});

const day1 = (locations: TripLocation[]) =>
  visitsOn(locations, 1).map((l) => [l.name, l.startTime, l.endTime] as const);

describe("pinned stops in the traveler's edits", () => {
  it("an inserted visit that would overlap a pinned stop goes after it, and the save leaves the stop's times alone", () => {
    const plan = [visit("museum", "17:30", "19:30"), OPERA, visit("bar", "22:30", "23:15")];
    const added = visit("tower", "", "", { startTime: null, endTime: null });
    // In the slot after the museum: it would start 19:45 and run into the opera.
    const result = insertVisit(plan, DAYS, 1, 1, added);
    expect(day1(result.locations)).toEqual([
      ["museum", "17:30", "19:30"],
      ["Opera", "20:00", "22:00"],
      ["tower", "22:15", "23:45"],
      ["bar", "23:44", "23:59"], // pushed past midnight, so squeezed in at the end
    ]);
    expect(result.overran).toBe(true);
    const saved = toPlanEdit(result.locations, DAYS)[0].activities;
    expect(saved.find((a) => a.pinnedId === "p1")).toEqual({
      placeId: null, pinnedId: "p1", name: "Opera", isMeal: false, startTime: "20:00", endTime: "22:00",
    });
    expect(saved.map((a) => a.startTime)).toEqual([...saved.map((a) => a.startTime)].sort());
  });

  it("inserting before a pinned stop never pushes it, even when everything after moves", () => {
    const plan = [OPERA, visit("bar", "22:15", "23:00")];
    const result = insertVisit(plan, DAYS, 1, 0, visit("early", "", "", { startTime: null, endTime: null }));
    const opera = result.locations.find((l) => l.id === OPERA.id)!;
    expect([opera.startTime, opera.endTime]).toEqual(["20:00", "22:00"]);
  });

  it("can't be moved, retimed, swapped or removed by an edit", () => {
    const plan = [visit("museum", "10:00", "11:00"), OPERA];
    expect(insertVisit(plan, DAYS, 2, 0, OPERA).locations).toBe(plan);
    expect(retimeVisit(plan, DAYS, OPERA.id, "18:00", "19:00").locations).toBe(plan);
    expect(replaceVisit(plan, OPERA.id, visit("other", "", ""))).toEqual(plan);
    expect(removeVisit(plan, OPERA.id)).toEqual(plan);
    expect(removeVisit(plan, "museum").map((l) => l.id)).toEqual([OPERA.id]);
  });

  it("knows a pinned stop by its source or its item", () => {
    expect(isPinned(OPERA)).toBe(true);
    expect(isPinned({ source: "pinned", pinnedId: null })).toBe(true);
    expect(isPinned({ source: "user", pinnedId: null })).toBe(false);
    expect(isPinned({})).toBe(false);
  });

  it("without pinned stops, inserting pushes later visits exactly as before", () => {
    const plan = [visit("a", "09:00", "10:00"), visit("b", "10:15", "11:00")];
    const result = insertVisit(plan, DAYS, 1, 1, visit("new", "", "", { startTime: null, endTime: null }));
    expect(day1(result.locations)).toEqual([["a", "09:00", "10:00"], ["new", "10:15", "11:45"], ["b", "12:00", "12:45"]]);
    expect(toPlanEdit(result.locations, DAYS)[0].activities.every((a) => a.pinnedId === null)).toBe(true);
  });
});

describe("pinning events", () => {
  it("ends 2.5 hours after the start by default, never past 23:59", () => {
    expect(defaultEnd("19:30")).toBe("22:00");
    expect(defaultEnd("22:00")).toBe("23:59");
    expect(defaultEnd("")).toBe("");
  });

  it("shows a price range, a single price, or none", () => {
    const base = { id: "e", name: "E", venue: { name: "V", lat: 0, lng: 0 }, localDate: "2026-11-02", timeTBA: false,
                   classification: "music" as const };
    expect(priceLabel({ ...base, priceRange: { min: 35, max: 120, currency: "USD" } })).toBe("$35–$120");
    expect(priceLabel({ ...base, priceRange: { min: 15, max: 15, currency: "USD" } })).toBe("$15");
    expect(priceLabel({ ...base, priceRange: null })).toBeNull();
  });

  it("says what adding one changed", () => {
    const added = {
      item: { id: "p1", title: "Opera" }, version: 5, warnings: ["No time for lunch before Opera (12:00)."],
      displaced: [
        { name: "Picasso Museum", startTime: "19:00", endTime: "21:00", reason: "suggested" },
        { name: "Bar Mut", startTime: "18:30", endTime: "19:45", reason: "meal_moved", newStartTime: "17:00", newEndTime: "18:15" },
        { name: "Cafe Zurich", startTime: "12:00", endTime: "13:00", reason: "meal_dropped" },
      ],
    } as unknown as PinnedItemAdded;
    expect(summarizeAdded(added)).toEqual([
      "Moved Picasso Museum to suggestions.",
      "Moved Bar Mut to 17:00.",
      "Dropped Cafe Zurich.",
      "No time for lunch before Opera (12:00).",
    ]);
  });
});
