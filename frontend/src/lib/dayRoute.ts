/**
 * The line drawn for one day of a trip when that day is picked on the map.
 *
 * A driving day covers a known stretch of the trip's route (km from its start, out of the drive's whole length), so the
 * day begins where the road was left the night before and ends where it ends tonight: the route itself says where, with
 * or without a hotel. Hotels refine the ends (the line starts at last night's hotel and finishes at tonight's) but only
 * when they are really there: a hotel far from the stretch's end is a lookup gone wrong and is ignored.
 * Days with no stretch (exploring a city) go from last night's hotel through the day's stops to tonight's.
 */

export type LatLng = { lat: number; lng: number };

/** How close a drawn line's ends must be to where the day starts and ends to count as that day's line. */
export const HOTEL_NEAR_ROUTE_KM = 40;
/** A hotel further than this from where the route says a driving day starts or ends is not where it starts or ends
 * (a lookup gone wrong). As far as the hotel search reaches from that point: a night's hotel in the town off the road
 * is still the end of the day, and its line goes there. */
export const HOTEL_AREA_KM = 60;
/** A routing request takes a limited number of points. */
export const MAX_ROUTE_POINTS = 20;

export function haversineKm(a: LatLng, b: LatLng): number {
  const R = 6371;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLng = ((b.lng - a.lng) * Math.PI) / 180;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((a.lat * Math.PI) / 180) * Math.cos((b.lat * Math.PI) / 180) * Math.sin(dLng / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

function cumulative(points: LatLng[]): number[] {
  const cum = [0];
  for (let i = 1; i < points.length; i++) cum.push(cum[i - 1] + haversineKm(points[i - 1], points[i]));
  return cum;
}

/** The point `km` along a route whose length by the road is `totalKm` (the polyline, a little shorter, is scaled to
 * it). Null without a route to measure. */
export function pointAtKm(points: LatLng[], km: number, totalKm: number): LatLng | null {
  if (points.length < 2 || totalKm <= 0) return null;
  const cum = cumulative(points);
  const line = cum[cum.length - 1];
  if (line <= 0) return null;
  const target = Math.min(Math.max(km / totalKm, 0), 1) * line;
  if (target <= 0) return points[0];
  if (target >= line) return points[points.length - 1];
  let hi = cum.findIndex((c) => c >= target);
  if (hi <= 0) hi = 1;
  const span = cum[hi] - cum[hi - 1];
  const f = span > 0 ? (target - cum[hi - 1]) / span : 0;
  return {
    lat: points[hi - 1].lat + (points[hi].lat - points[hi - 1].lat) * f,
    lng: points[hi - 1].lng + (points[hi].lng - points[hi - 1].lng) * f,
  };
}

/** The part of the route between two distances along it (see pointAtKm). A stretch starting at 0 always begins at the
 * route's first point, so the start of the trip is never cut off. */
export function sliceRouteByKm(points: LatLng[], fromKm: number, toKm: number, totalKm: number): LatLng[] {
  if (points.length < 2 || totalKm <= 0 || toKm <= fromKm) return [];
  const cum = cumulative(points);
  const line = cum[cum.length - 1];
  if (line <= 0) return [];
  const scale = line / totalKm;
  const from = Math.max(0, fromKm) * scale;
  const to = Math.min(totalKm, toKm) * scale;
  const start = pointAtKm(points, fromKm, totalKm);
  const end = pointAtKm(points, toKm, totalKm);
  if (!start || !end) return [];
  return [start, ...points.filter((_, i) => cum[i] > from && cum[i] < to), end];
}

export interface DayRouteInput {
  /** The day's stops with a place on the map, in the order of the day. */
  pins: LatLng[];
  /** Where last night was slept, if known. */
  hotelBefore?: LatLng | null;
  /** Where tonight is slept, if known. */
  hotelAfter?: LatLng | null;
  /** A driving day's stretch of the route, and the route it is a stretch of. */
  span?: { fromKm: number; toKm: number; totalKm: number } | null;
  route?: LatLng[] | null;
  /** The trip's starting place, for a first day with no stretch. */
  origin?: LatLng | null;
  isFirstDay: boolean;
  /** A destination trip has no stretch of road: its days start and end at the hotel. */
  destinationTrip: boolean;
}

/**
 * Whether a driving day is drawn as the route actually taken that day (its own stretch of the trip's route, as is)
 * rather than routed afresh through hotels and stops: it is when neither end of the day has a hotel to go by. A hotel
 * that isn't where the stretch begins or ends doesn't count (see HOTEL_NEAR_ROUTE_KM).
 */
export function usesRouteAsDriven(
  input: Pick<DayRouteInput, "hotelBefore" | "hotelAfter" | "span" | "route" | "destinationTrip">
): boolean {
  const { hotelBefore, hotelAfter, span, route, destinationTrip } = input;
  if (destinationTrip || !span || !route || route.length < 2) return false;
  const routeStart = pointAtKm(route, span.fromKm, span.totalKm);
  const routeEnd = pointAtKm(route, span.toKm, span.totalKm);
  if (!routeStart || !routeEnd) return false;
  const before = hotelBefore ? haversineKm(hotelBefore, routeStart) <= HOTEL_AREA_KM : false;
  const after = hotelAfter ? haversineKm(hotelAfter, routeEnd) <= HOTEL_AREA_KM : false;
  return !before && !after;
}

/**
 * A driving day's line joined to its hotels: from last night's hotel to where the road was left, and from where the
 * road ends tonight to tonight's hotel, when each is in the area (HOTEL_AREA_KM). For the line drawn at once (the
 * day's stretch of the route) and for one routed without the hotels, so the day still reaches the hotel area.
 */
export function withHotelEnds(line: LatLng[], hotelBefore?: LatLng | null, hotelAfter?: LatLng | null): LatLng[] {
  if (line.length < 2) return line;
  const near = (h: LatLng | null | undefined, end: LatLng) =>
    h && haversineKm(h, end) <= HOTEL_AREA_KM && haversineKm(h, end) > 0.01 ? h : null;
  const start = near(hotelBefore, line[0]);
  const finish = near(hotelAfter, line[line.length - 1]);
  return [...(start ? [start] : []), ...line, ...(finish ? [finish] : [])];
}

/**
 * Whether a drawn line really covers a day: it starts near the day's first waypoint and ends near its last. A routing
 * answer that doesn't (it was asked for something else, or snapped far from a point) is not that day's line: drawing
 * it would leave this day ending, or the next starting, far from where the road was left.
 */
export function coversEnds(line: LatLng[], waypoints: LatLng[], toleranceKm = HOTEL_NEAR_ROUTE_KM): boolean {
  if (line.length < 2 || waypoints.length < 2) return false;
  return (
    haversineKm(line[0], waypoints[0]) <= toleranceKm &&
    haversineKm(line[line.length - 1], waypoints[waypoints.length - 1]) <= toleranceKm
  );
}

const SAME_PLACE_DEG = 0.00009; // ~10 m

/** The day's waypoints, in order, for the routing request. */
export function buildDaySequence(input: DayRouteInput): LatLng[] {
  const { pins, hotelBefore, hotelAfter, span, route, origin, isFirstDay, destinationTrip } = input;
  let start: LatLng | null = hotelBefore ?? null;
  let end: LatLng | null = hotelAfter ?? null;

  const routeStart = span && route ? pointAtKm(route, span.fromKm, span.totalKm) : null;
  const routeEnd = span && route ? pointAtKm(route, span.toKm, span.totalKm) : null;
  if (routeStart && routeEnd) {
    // The route says where this day starts and ends. A hotel is used when it's in that area (the town off the road).
    if (!start || haversineKm(start, routeStart) > HOTEL_AREA_KM) start = routeStart;
    if (!end || haversineKm(end, routeEnd) > HOTEL_AREA_KM) end = routeEnd;
  } else {
    if (!start && destinationTrip) start = end;
    if (!start && !destinationTrip && isFirstDay) start = origin ?? null;
  }

  const seq: LatLng[] = [];
  for (const p of [start, ...pins, end]) {
    const last = seq[seq.length - 1];
    if (p && (!last || Math.abs(p.lat - last.lat) > SAME_PLACE_DEG || Math.abs(p.lng - last.lng) > SAME_PLACE_DEG)) {
      seq.push(p);
    }
  }
  if (seq.length <= MAX_ROUTE_POINTS) return seq;
  // Keep the ends and thin the middle evenly.
  const step = (seq.length - 1) / (MAX_ROUTE_POINTS - 1);
  return Array.from({ length: MAX_ROUTE_POINTS }, (_, i) => seq[Math.round(i * step)]);
}
