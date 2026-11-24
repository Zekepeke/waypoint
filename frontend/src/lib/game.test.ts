import { describe, expect, it } from "vitest";

import { closenessWord, formatDistance, groupByCountry, likelyDestination, type GamePlace } from "@/lib/game";

const place = (placeId: string, city: string, country: string): GamePlace => ({
  placeId, name: placeId, summary: "", type: "Landmark", city, country, location: { lat: 0, lng: 0 },
  photoCredit: null, photoCreditUrl: null,
});

describe("game helpers", () => {
  it("formats distances", () => {
    expect(formatDistance(0.4)).toBe("under 1 km");
    expect(formatDistance(38.4)).toBe("38 km");
    expect(formatDistance(12045.2)).toBe("12,045 km");
  });

  it("says how close a guess was", () => {
    expect(closenessWord(5000)).toBe("Spot on!");
    expect(closenessWord(3894)).toBe("So close.");
    expect(closenessWord(10)).toBe("Other side of the world.");
  });

  it("groups the suitcase by country, the biggest first", () => {
    const groups = groupByCountry([place("a", "Lima", "Peru"), place("b", "Kyoto", "Japan"), place("c", "Osaka", "Japan")]);
    expect(groups.map((g) => [g.country, g.places.map((p) => p.placeId)])).toEqual([
      ["Japan", ["b", "c"]], ["Peru", ["a"]]]);
  });

  it("names the city with the most keeps as the destination, the latest on a tie", () => {
    // Newest first, as the suitcase comes from the API.
    expect(likelyDestination([place("a", "Lima", "Peru"), place("b", "Kyoto", "Japan")])).toBe("Lima, Peru");
    expect(likelyDestination([place("a", "Lima", "Peru"), place("b", "Kyoto", "Japan"), place("c", "kyoto", "Japan")]))
      .toBe("Kyoto, Japan");
    expect(likelyDestination([])).toBeNull();
  });
});
