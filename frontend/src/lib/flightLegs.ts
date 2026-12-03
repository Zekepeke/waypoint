import type { AirportLocation, FlightRouteResult, SideTripLeg } from "@/lib/api";

/** One flight of a destination trip, from city to city (the legs in the day bar and on the map). */
export type FlightPoint = { lat: number; lng: number };

/** An airport a flight leaves from or lands at: where its pin goes on the map. */
export interface AirportPoint {
  iata: string;
  name: string;
  lat: number;
  lng: number;
}

export interface FlightLegView {
  id: string;
  from: string;
  to: string;
  /** "Flight Chicago → Barcelona" */
  label: string;
  /** Where the two cities are, when the trip's own plan says (the map looks them up by name otherwise). */
  fromCoords?: FlightPoint | null;
  toCoords?: FlightPoint | null;
  /** The airports the flight actually leaves from and lands at (from the trip's chosen flights), when known. */
  fromAirport?: AirportPoint | null;
  toAirport?: AirportPoint | null;
  /** Home to the main destination, between destinations, or the main destination back home. */
  kind: "out" | "between" | "back";
  /** Where the flight sits in the day bar: just before the day at this index (the number of days: after the last). */
  beforeDayIndex?: number;
}

const city = (name: string): string => name.split(",")[0].trim();

/**
 * The flights a destination trip makes, in order: home to the main destination (the hub), then each additional
 * destination from the hub and back (one extra: hub → extra → hub; several: hub → extra 1 → … → extra n → hub), then
 * home again. The flights to the extras are left out when they are driven instead, and the ones to and from home
 * when no flight exists for them. Built from the trip's cities alone, not from any flight found for them.
 */
export function buildFlightLegs(opts: {
  origin?: string | null;
  hub?: string | null;
  extras?: string[] | null;
  homeFlightExists?: boolean;
  extrasFlown?: boolean;
  /** Known places by name, e.g. from the plan's stops: used for the legs' ends instead of a lookup. */
  coordsByName?: Record<string, FlightPoint | null | undefined>;
}): FlightLegView[] {
  const { origin, hub, extras = [], homeFlightExists = true, extrasFlown = true, coordsByName = {} } = opts;
  if (!hub) return [];
  const pairs: [string, string, FlightLegView["kind"]][] = [];
  if (origin && homeFlightExists) pairs.push([origin, hub, "out"]);
  if (extrasFlown) {
    const stops = (extras ?? []).filter((e) => e && city(e).toLowerCase() !== city(hub).toLowerCase());
    if (stops.length > 0) {
      const chain = [hub, ...stops, hub];
      for (let i = 0; i < chain.length - 1; i++) pairs.push([chain[i], chain[i + 1], "between"]);
    }
  }
  if (origin && homeFlightExists) pairs.push([hub, origin, "back"]);
  return pairs.map(([from, to, kind], i) => ({
    id: `${i}:${city(from)}>${city(to)}`, from, to, kind, label: `Flight ${city(from)} → ${city(to)}`,
    fromCoords: coordsByName[from] ?? null, toCoords: coordsByName[to] ?? null,
  }));
}

/**
 * Puts each flight where it happens among the plan's days. `dayStops` is each day's stop (0 the main destination, 1… the
 * extras): the flight out is before the first day, the one home after the last, and each flight between destinations
 * where the days move from one stop to another. A flight with no such change to match goes after the last day.
 * `dayKinds`, each day's kind: a "departure" day (the last, only the way home) is no move of its own, so the flight back
 * from the last extra destination is that day's, with the flight home, both just after it.
 */
export function placeFlightLegs(
  legs: FlightLegView[],
  dayStops: (number | null | undefined)[],
  dayKinds: (string | null | undefined)[] = []
): FlightLegView[] {
  const stops = dayStops.map((s, i) => (dayKinds[i] === "departure" && i > 0 ? dayStops[i - 1] : s));
  const changes: number[] = [];
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1];
    const b = stops[i];
    if (a != null && b != null && a !== b) changes.push(i);
  }
  let between = 0;
  return legs.map((leg) => {
    if (leg.kind === "out") return { ...leg, beforeDayIndex: 0 };
    if (leg.kind === "back") return { ...leg, beforeDayIndex: dayStops.length };
    return { ...leg, beforeDayIndex: changes[between++] ?? dayStops.length };
  });
}

/** An airport from a flight result, or null when it has no usable position (some providers send 0, 0). */
export function airportPoint(airport?: AirportLocation | null): AirportPoint | null {
  if (!airport) return null;
  const { latitude: lat, longitude: lng } = airport;
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || (lat === 0 && lng === 0)) return null;
  return { iata: airport.iata, name: airport.name, lat, lng };
}

const sameCity = (a?: string | null, b?: string | null): boolean =>
  Boolean(a && b) && city(a!).toLowerCase() === city(b!).toLowerCase();

/**
 * Gives each flight the airports it really uses, from the trip's chosen flights:
 * - out: the home flight's departure and arrival airports; back: the same two, the other way (the fare is a round trip);
 * - between destinations: the side-trip flight between those two cities (a round trip's way back reverses it).
 * A leg with no flight for it keeps no airports, and the map falls back to the airport nearest its city.
 */
export function attachAirports(
  legs: FlightLegView[],
  opts: { homeFlight?: FlightRouteResult | null; sideTrips?: SideTripLeg[] | null },
): FlightLegView[] {
  const home = opts.homeFlight;
  const homeFrom = airportPoint(home?.originAirport);
  const homeTo = airportPoint(home?.destinationAirport);
  return legs.map((leg) => {
    if (leg.kind === "out") return { ...leg, fromAirport: homeFrom, toAirport: homeTo };
    if (leg.kind === "back") return { ...leg, fromAirport: homeTo, toAirport: homeFrom };
    for (const side of opts.sideTrips ?? []) {
      const flight = side.flight;
      if (!flight) continue;
      if (sameCity(side.origin, leg.from) && sameCity(side.destination, leg.to)) {
        return { ...leg, fromAirport: airportPoint(flight.originAirport), toAirport: airportPoint(flight.destinationAirport) };
      }
      if (sameCity(side.origin, leg.to) && sameCity(side.destination, leg.from)) {
        return { ...leg, fromAirport: airportPoint(flight.destinationAirport), toAirport: airportPoint(flight.originAirport) };
      }
    }
    return leg;
  });
}

/** The additional-destination flight that flies a leg: straight (`reversed` false) or as a round trip's way back. */
export interface SideLegMatch {
  leg: SideTripLeg;
  reversed: boolean;
}

/**
 * Which of the additional destinations' flights flies this leg between destinations, by its two cities (as
 * attachAirports matches them): one from `from` to `to`, else a round trip from `to` to `from` coming back.
 */
export function matchSideLeg(leg: FlightLegView, sideLegs?: readonly SideTripLeg[] | null): SideLegMatch | null {
  if (leg.kind !== "between") return null;
  const legs = sideLegs ?? [];
  const straight = legs.find((s) => sameCity(s.origin, leg.from) && sameCity(s.destination, leg.to));
  if (straight) return { leg: straight, reversed: false };
  const back = legs.find(
    (s) => s.kind === "round_trip" && sameCity(s.origin, leg.to) && sameCity(s.destination, leg.from),
  );
  return back ? { leg: back, reversed: true } : null;
}
