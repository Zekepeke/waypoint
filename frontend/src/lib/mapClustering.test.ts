import { describe, expect, it } from "vitest";

import { mergeClustersOnScreen, screenMergeDistancePx, type PinCluster } from "@/lib/mapClustering";

let nextIndex = 0;

/** A group of `count` stops at one spot. */
function group(lat: number, lng: number, count = 1): PinCluster {
  const stops = Array.from({ length: count }, () => {
    const originalIndex = nextIndex++;
    return {
      loc: { id: `loc-${originalIndex}`, name: `Stop ${originalIndex}` } as PinCluster["stops"][number]["loc"],
      coords: { lat, lng },
      originalIndex,
    };
  });
  return {
    id: count > 1 ? `cluster-${stops[0].originalIndex}` : `pin-${stops[0].loc.id}`,
    isCluster: count > 1,
    stops,
    centroid: { lat, lng },
    radiusMiles: 5,
    radiusMeters: 600,
  };
}

const PARIS = { lat: 48.8566, lng: 2.3522 };
const ROME = { lat: 41.9028, lng: 12.4964 };
const BARCELONA = { lat: 41.3874, lng: 2.1686 };
const NEW_YORK = { lat: 40.7128, lng: -74.006 };
const LOS_ANGELES = { lat: 34.0522, lng: -118.2437 };

describe("mergeClustersOnScreen", () => {
  it("merges groups that would overlap when zoomed out to the world", () => {
    const groups = [group(PARIS.lat, PARIS.lng, 13), group(ROME.lat, ROME.lng, 5), group(BARCELONA.lat, BARCELONA.lng, 40)];
    const merged = mergeClustersOnScreen(groups, 1.5);
    expect(merged).toHaveLength(1);
    expect(merged[0].isCluster).toBe(true);
    expect(merged[0].stops).toHaveLength(58);
    expect(merged[0].id.startsWith("merged-")).toBe(true);
    // stops stay in trip order
    const order = merged[0].stops.map((s) => s.originalIndex);
    expect(order).toEqual([...order].sort((a, b) => a - b));
  });

  it("keeps far-apart regions apart when zoomed out to a world view", () => {
    const groups = [
      group(PARIS.lat, PARIS.lng, 13),
      group(ROME.lat, ROME.lng, 5),
      group(NEW_YORK.lat, NEW_YORK.lng, 4),
      group(LOS_ANGELES.lat, LOS_ANGELES.lng, 6),
    ];
    const merged = mergeClustersOnScreen(groups, 2);
    // Paris and Rome (~75px apart) are one bubble; New York and Los Angeles (~250px apart) stay their own
    expect(merged.map((c) => c.stops.length).sort((a, b) => a - b)).toEqual([4, 6, 18]);
    // a continent view (zoom 3) has room for Paris and Rome apart (~150px)
    expect(mergeClustersOnScreen(groups, 3)).toHaveLength(4);
  });

  it("leaves groups alone up close, returning the same array", () => {
    const groups = [group(PARIS.lat, PARIS.lng, 3), group(PARIS.lat + 0.05, PARIS.lng + 0.05, 2)];
    expect(mergeClustersOnScreen(groups, 12)).toBe(groups);
  });

  it("turns single pins that overlap into one group", () => {
    const merged = mergeClustersOnScreen([group(PARIS.lat, PARIS.lng), group(PARIS.lat + 0.2, PARIS.lng + 0.2)], 4);
    expect(merged).toHaveLength(1);
    expect(merged[0].isCluster).toBe(true);
    expect(merged[0].centroid.lat).toBeCloseTo(PARIS.lat + 0.1);
  });

  it("doesn't chain a long line of stops into one group", () => {
    // stops every ~50 km along a line: neighbors overlap at zoom 6, the ends don't
    const line = Array.from({ length: 10 }, (_, i) => group(40, -100 + i * 0.6));
    const merged = mergeClustersOnScreen(line, 6);
    expect(merged.length).toBeGreaterThan(1);
    expect(merged.reduce((n, c) => n + c.stops.length, 0)).toBe(10);
  });

  it("merges more the farther out the map is", () => {
    expect(screenMergeDistancePx(10)).toBe(48);
    expect(screenMergeDistancePx(8)).toBe(48);
    expect(screenMergeDistancePx(3)).toBeGreaterThan(screenMergeDistancePx(6));
  });
});
