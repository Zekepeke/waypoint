import { describe, expect, it } from "vitest";
import { lookupKnownAirportOrCityCoords } from "./cityCoords";

describe("lookupKnownAirportOrCityCoords", () => {
  it("matches whole city names, with or without a region", () => {
    const madrid = lookupKnownAirportOrCityCoords("Madrid");
    expect(madrid).not.toBeNull();
    expect(lookupKnownAirportOrCityCoords("Madrid, Spain")).toEqual(madrid);
    expect(lookupKnownAirportOrCityCoords("Chicago, IL, USA")).not.toBeNull();
  });
  it("does not mistake a city that merely contains an airport code for that airport", () => {
    expect(lookupKnownAirportOrCityCoords("Madison, WI")).toBeNull(); // not "mad" (Madrid)
    expect(lookupKnownAirportOrCityCoords("Cordoba")).toBeNull(); // not "ord" (Chicago)
  });
});
