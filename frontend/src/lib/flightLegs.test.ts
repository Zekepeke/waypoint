import { describe, expect, it } from "vitest";
import { buildFlightLegs, placeFlightLegs } from "./flightLegs";

const pairs = (legs: ReturnType<typeof buildFlightLegs>) => legs.map((l) => `${l.from.split(",")[0]}>${l.to.split(",")[0]}`);

describe("buildFlightLegs", () => {
  it("one extra: a to b, b to c, c to b, b to a", () => {
    expect(pairs(buildFlightLegs({ origin: "Chicago, IL", hub: "Barcelona", extras: ["Madrid"] }))).toEqual([
      "Chicago>Barcelona", "Barcelona>Madrid", "Madrid>Barcelona", "Barcelona>Chicago"]);
  });
  it("several extras chain from the hub and the last returns to it", () => {
    expect(pairs(buildFlightLegs({ origin: "A", hub: "B", extras: ["C", "D"] }))).toEqual([
      "A>B", "B>C", "C>D", "D>B", "B>A"]);
  });
  it("leaves out the extras' flights when they are driven, and home's when none exists", () => {
    expect(pairs(buildFlightLegs({ origin: "A", hub: "B", extras: ["C"], extrasFlown: false }))).toEqual(["A>B", "B>A"]);
    expect(pairs(buildFlightLegs({ origin: "A", hub: "B", extras: ["C"], homeFlightExists: false }))).toEqual(["B>C", "C>B"]);
  });
  it("needs only the cities, and has no legs without a destination", () => {
    expect(buildFlightLegs({ origin: "A" })).toEqual([]);
    expect(buildFlightLegs({ origin: "A", hub: "B" })[0].label).toBe("Flight A → B");
  });
});

describe("placeFlightLegs", () => {
  it("puts each flight before the day it happens on", () => {
    const legs = buildFlightLegs({ origin: "A", hub: "B", extras: ["C"] });
    // days: B, B, C, B, B  (flights: A>B before day 0, B>C before day 2, C>B before day 3, B>A after day 4)
    expect(placeFlightLegs(legs, [0, 0, 1, 0, 0]).map((l) => l.beforeDayIndex)).toEqual([0, 2, 3, 5]);
  });
  it("chains several extras in order and sends unmatched flights to the end", () => {
    const legs = buildFlightLegs({ origin: "A", hub: "B", extras: ["C", "D"] });
    expect(placeFlightLegs(legs, [0, 1, 2, 0]).map((l) => l.beforeDayIndex)).toEqual([0, 1, 2, 3, 4]);
    expect(placeFlightLegs(legs, [0, 0]).map((l) => l.beforeDayIndex)).toEqual([0, 2, 2, 2, 2]);
  });
});
