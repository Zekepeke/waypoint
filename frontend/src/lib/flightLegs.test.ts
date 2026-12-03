import { describe, expect, it } from "vitest";
import type { AirportLocation, FlightRouteResult, SideTripLeg } from "@/lib/api";
import { nearestKnownAirport } from "@/lib/cityCoords";
import { airportPoint, attachAirports, buildFlightLegs, matchSideLeg, placeFlightLegs, type FlightLegView } from "./flightLegs";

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

const airport = (iata: string, latitude: number, longitude: number): AirportLocation => ({
  iata, name: `${iata} Airport`, latitude, longitude,
});
const flight = (from: AirportLocation, to: AirportLocation): FlightRouteResult =>
  ({ originAirport: from, destinationAirport: to, airline: "Test Air", flightNumber: "TA 1", durationText: "1h", stops: 0,
    segments: [], waypoints: [], isLive: true }) as FlightRouteResult;
const IND = airport("IND", 39.7173, -86.2944);
const BCN = airport("BCN", 41.2974, 2.0833);
const MAD = airport("MAD", 40.4839, -3.568);
const ends = (legs: ReturnType<typeof attachAirports>) =>
  legs.map((l) => `${l.fromAirport?.iata ?? "?"}>${l.toAirport?.iata ?? "?"}`);

describe("attachAirports", () => {
  const legs = buildFlightLegs({ origin: "West Lafayette, IN", hub: "Barcelona, Spain", extras: ["Madrid"] });

  it("puts the home flight's airports on the way out and, reversed, on the way back", () => {
    const withAirports = attachAirports(legs, { homeFlight: flight(IND, BCN) });
    expect(ends(withAirports)).toEqual(["IND>BCN", "?>?", "?>?", "BCN>IND"]);
    expect(withAirports[0].fromAirport).toEqual({ iata: "IND", name: "IND Airport", lat: 39.7173, lng: -86.2944 });
  });

  it("matches side-trip flights to the legs between destinations, a round trip's way back reversed", () => {
    const side: SideTripLeg[] = [{ index: 0, kind: "round_trip", origin: "Barcelona", destination: "Madrid, Spain",
      departDate: "2026-07-03", hasFlight: true, flight: flight(BCN, MAD) }];
    expect(ends(attachAirports(legs, { homeFlight: flight(IND, BCN), sideTrips: side }))).toEqual([
      "IND>BCN", "BCN>MAD", "MAD>BCN", "BCN>IND"]);
  });

  it("leaves a leg without a flight with no airports, for the map's nearest-airport fallback", () => {
    expect(ends(attachAirports(legs, { homeFlight: null, sideTrips: [] }))).toEqual(["?>?", "?>?", "?>?", "?>?"]);
  });

  it("ignores an airport with no real position", () => {
    expect(airportPoint(airport("XXX", 0, 0))).toBeNull();
    expect(airportPoint(null)).toBeNull();
  });
});

describe("nearestKnownAirport", () => {
  it("finds the airport serving a city, and nothing when none is within reach", () => {
    expect(nearestKnownAirport({ lat: 41.3879, lng: 2.1699 })?.code).toBe("BCN"); // central Barcelona
    expect(nearestKnownAirport({ lat: 41.8781, lng: -87.6298 })?.code).toBe("ORD"); // downtown Chicago
    expect(nearestKnownAirport({ lat: 0, lng: -150 })).toBeNull(); // the middle of the Pacific
  });
});

describe("matchSideLeg", () => {
  const side = (index: number, origin: string, destination: string, kind = "one_way") =>
    ({ index, kind, origin, destination, departDate: "2026-06-03", hasFlight: true }) as SideTripLeg;
  const between = (from: string, to: string) =>
    ({ id: `${from}>${to}`, from, to, kind: "between", label: `Flight ${from} → ${to}` }) as FlightLegView;

  it("finds the flight that flies a leg between destinations, by its cities", () => {
    const legs = [side(0, "Madrid, Spain", "Paris, France"), side(1, "Paris, France", "Rome, Italy")];
    expect(matchSideLeg(between("Paris", "Rome"), legs)).toEqual({ leg: legs[1], reversed: false });
  });

  it("matches a round trip's way back, reversed", () => {
    const legs = [side(0, "Madrid", "Paris", "round_trip")];
    expect(matchSideLeg(between("Paris", "Madrid"), legs)).toEqual({ leg: legs[0], reversed: true });
  });

  it("matches nothing for the flights to and from home, or a leg with no flight", () => {
    const legs = [side(0, "Madrid", "Paris")];
    expect(matchSideLeg({ ...between("Chicago", "Madrid"), kind: "out" }, legs)).toBeNull();
    expect(matchSideLeg(between("Paris", "Madrid"), legs)).toBeNull(); // one way: no way back on it
  });
});
