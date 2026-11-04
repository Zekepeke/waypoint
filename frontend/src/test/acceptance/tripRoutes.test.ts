/**
 * Acceptance: a destination trip's flights between its places, one pill each in the day bar, in the order flown
 * (A→B, B→C, C→B, B→A), placed between the days they're flown; and a road trip's driving day drawn to its hotel.
 */
import { describe, expect, it } from "vitest";

import { buildDaySequence, haversineKm, sliceRouteByKm, usesRouteAsDriven, withHotelEnds } from "@/lib/dayRoute";
import { buildFlightLegs, placeFlightLegs } from "@/lib/flightLegs";

describe("the flights of a trip with an additional destination", () => {
  const legs = buildFlightLegs({ origin: "Chicago", hub: "Los Angeles", extras: ["San Diego"] });

  it("flies there, to the additional destination, back to the main one, and home", () => {
    expect(legs.map((l) => `${l.from}→${l.to}`)).toEqual([
      "Chicago→Los Angeles",
      "Los Angeles→San Diego",
      "San Diego→Los Angeles",
      "Los Angeles→Chicago",
    ]);
  });

  it("places each flight between the days it's flown", () => {
    const placed = placeFlightLegs(legs, [0, 0, 1, 1, 0]);
    expect(placed.map((l) => l.beforeDayIndex)).toEqual([0, 2, 4, 5]);
  });

  it("puts the flight back from the additional destination on the day home, with the flight home, after that day", () => {
    // Los Angeles, Los Angeles, San Diego, San Diego, then the day home (back to Los Angeles, and home from there)
    const placed = placeFlightLegs(legs, [0, 0, 1, 1, 0], ["explore", "explore", "explore", "explore", "departure"]);
    expect(placed.map((l) => l.beforeDayIndex)).toEqual([0, 2, 5, 5]);
    expect(placed.slice(2).map((l) => l.label)).toEqual(["Flight San Diego → Los Angeles", "Flight Los Angeles → Chicago"]);
  });

  it("draws no flight home when there's none to show, but still the flights between the places", () => {
    const without = buildFlightLegs({ origin: "Chicago", hub: "Los Angeles", extras: ["San Diego"], homeFlightExists: false });
    expect(without.map((l) => `${l.from}→${l.to}`)).toEqual(["Los Angeles→San Diego", "San Diego→Los Angeles"]);
  });
});

describe("a road trip's driving day on the map", () => {
  // A road east along latitude 35; the day drives its first ~450 km; tonight's hotel is in a town ~45 km off the road.
  const road = Array.from({ length: 101 }, (_, i) => ({ lat: 35, lng: -100 + i * 0.1 }));
  const span = { fromKm: 0, toKm: 455, totalKm: 910 };
  const roadEnd = { lat: 35, lng: -95 };
  const hotelInTown = { lat: 35.4, lng: -95 }; // ~44 km north of where the road ends tonight

  it("ends at tonight's hotel when it's in the area, even off the road", () => {
    const seq = buildDaySequence({ pins: [], hotelAfter: hotelInTown, span, route: road, isFirstDay: true,
                                   destinationTrip: false });
    expect(seq[seq.length - 1]).toEqual(hotelInTown);
    expect(usesRouteAsDriven({ hotelAfter: hotelInTown, span, route: road, destinationTrip: false })).toBe(false);
  });

  it("joins the drawn stretch of road to the hotels at either end", () => {
    const lastNight = { lat: 34.8, lng: -100 };
    const stretch = sliceRouteByKm(road, span.fromKm, span.toKm, span.totalKm);
    const joined = withHotelEnds(stretch, lastNight, hotelInTown);
    expect(joined[0]).toEqual(lastNight);
    expect(joined[joined.length - 1]).toEqual(hotelInTown);
    expect(haversineKm(joined[joined.length - 2], roadEnd)).toBeLessThan(5); // through where the road ends
  });

  it("doesn't go to a hotel that isn't anywhere near where the day ends", () => {
    const farAway = { lat: 37, lng: -95 }; // ~220 km off: a lookup gone wrong
    const seq = buildDaySequence({ pins: [], hotelAfter: farAway, span, route: road, isFirstDay: true,
                                   destinationTrip: false });
    expect(haversineKm(seq[seq.length - 1], roadEnd)).toBeLessThan(5);
    expect(withHotelEnds([road[0], roadEnd], null, farAway).at(-1)).toEqual(roadEnd);
  });
});
