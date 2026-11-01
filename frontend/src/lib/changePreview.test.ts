import { describe, expect, it } from "vitest";

import type { TripLocation } from "@/components/planning/types";
import type { AssistantChangeSet } from "@/lib/assistant";
import { previewLocations } from "@/lib/changePreview";

const trip: TripLocation[] = [
  { id: "v1", placeId: "p_louvre", name: "Louvre Museum", dayNumber: 1, startTime: "09:00", endTime: "11:30", imageUrl: "louvre.jpg", mustVisit: true },
  { id: "v2", placeId: "p_orsay", name: "Musée d'Orsay", dayNumber: 1, startTime: "15:00", endTime: "17:00" },
  { id: "v3", placeId: "p_rodin", name: "Musée Rodin", dayNumber: 3, startTime: "10:00", endTime: "11:30" },
];

const visit = (placeId: string, name: string, start: string, end: string, change: AssistantChangeSet["preview"]["days"][number]["after"][number]["change"] = null) => ({
  placeId, name, category: "museum", start, end, isMeal: false, mustVisit: false, change,
  location: { lat: 48.85, lng: 2.34 },
});

// Orsay moves from day 1 to day 3 at 14:00; Rodin is swapped for Sainte-Chapelle (new to the trip).
const change: AssistantChangeSet = {
  id: "c".repeat(32),
  status: "pending",
  summary: ["Move Musée d'Orsay from day 1 to day 3", "Swap Musée Rodin for Sainte-Chapelle on day 3"],
  createdAt: "2026-10-30T10:00:00Z",
  preview: {
    fields: [],
    days: [
      {
        date: "2026-11-02", dayNumber: 1, stopName: "Paris",
        before: [visit("p_louvre", "Louvre Museum", "09:00", "11:30"), visit("p_orsay", "Musée d'Orsay", "15:00", "17:00", "moved")],
        after: [visit("p_louvre", "Louvre Museum", "09:00", "11:30")],
      },
      {
        date: "2026-11-04", dayNumber: 3, stopName: "Paris",
        before: [visit("p_rodin", "Musée Rodin", "10:00", "11:30", "removed")],
        after: [visit("p_sainte", "Sainte-Chapelle", "10:00", "11:30", "added"), visit("p_orsay", "Musée d'Orsay", "14:00", "16:00", "moved")],
      },
    ],
  },
};

describe("previewLocations", () => {
  it("shows the itinerary as the change would leave it, each changed stop marked", () => {
    const { locations, diffs } = previewLocations(trip, change);
    const byDay = (n: number) => locations.filter((l) => l.dayNumber === n).map((l) => `${l.startTime} ${l.name}`);
    expect(byDay(1)).toEqual(["09:00 Louvre Museum"]);
    expect(byDay(3)).toEqual(["10:00 Sainte-Chapelle", "10:00 Musée Rodin", "14:00 Musée d'Orsay"]);
    expect(diffs).toEqual({ "preview-p_sainte": "added", v2: "moved", v3: "removed" });
  });

  it("keeps a stop's own card data and leaves the trip's stops untouched", () => {
    const { locations } = previewLocations(trip, change);
    const louvre = locations.find((l) => l.placeId === "p_louvre");
    expect(louvre).toMatchObject({ id: "v1", imageUrl: "louvre.jpg", mustVisit: true });
    const orsay = locations.find((l) => l.placeId === "p_orsay");
    expect(orsay).toMatchObject({ id: "v2", dayNumber: 3, planDate: "2026-11-04", startTime: "14:00" });
    expect(trip[1]).toMatchObject({ dayNumber: 1, startTime: "15:00" }); // the trip's own stop isn't changed
    const added = locations.find((l) => l.placeId === "p_sainte");
    expect(added).toMatchObject({ latitude: 48.85, longitude: 2.34, geometry: { location: { lat: 48.85, lng: 2.34 } } });
  });
});
