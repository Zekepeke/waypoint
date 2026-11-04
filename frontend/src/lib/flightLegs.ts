/** One flight of a destination trip, from city to city (the legs in the day bar and on the map). */
export type FlightPoint = { lat: number; lng: number };

export interface FlightLegView {
  id: string;
  from: string;
  to: string;
  /** "Flight Chicago → Barcelona" */
  label: string;
  /** Where the two cities are, when the trip's own plan says (the map looks them up by name otherwise). */
  fromCoords?: FlightPoint | null;
  toCoords?: FlightPoint | null;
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
