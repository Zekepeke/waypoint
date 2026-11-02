/** One flight of a destination trip, from city to city (the legs in the day bar and on the map). */
export interface FlightLegView {
  id: string;
  from: string;
  to: string;
  /** "Flight Chicago → Barcelona" */
  label: string;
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
}): FlightLegView[] {
  const { origin, hub, extras = [], homeFlightExists = true, extrasFlown = true } = opts;
  if (!hub) return [];
  const pairs: [string, string][] = [];
  if (origin && homeFlightExists) pairs.push([origin, hub]);
  if (extrasFlown) {
    const stops = (extras ?? []).filter((e) => e && city(e).toLowerCase() !== city(hub).toLowerCase());
    if (stops.length > 0) {
      const chain = [hub, ...stops, hub];
      for (let i = 0; i < chain.length - 1; i++) pairs.push([chain[i], chain[i + 1]]);
    }
  }
  if (origin && homeFlightExists) pairs.push([hub, origin]);
  return pairs.map(([from, to], i) => ({ id: `${i}:${city(from)}>${city(to)}`, from, to, label: `Flight ${city(from)} → ${city(to)}` }));
}
