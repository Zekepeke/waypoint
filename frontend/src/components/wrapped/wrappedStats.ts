/**
 * The numbers Trip Wrapped's slides are made of, worked out only from what the trip actually recorded: its flight,
 * check-offs, reviews, photos and journal. Each returns null (or nothing) when there isn't enough to say something
 * true, so a slide built on it is left out rather than filled in.
 */
import type {
  AlbumPhoto,
  FlightRouteResult,
  JournalEntry,
  TripPlanResponse,
  TripResponse,
  TripRouteResult,
} from "@/lib/api";
import type { Checkoff, PlaceReview } from "@/lib/travel";

const EARTH_RADIUS_KM = 6371;

/** Great-circle distance between two points, km. */
export function haversineKm(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(h));
}

export interface FlightLeg {
  from: string;
  to: string;
  km: number;
  /** Which flight it's part of: the way out, the way home, or a flight between the trip's destinations. */
  part: "out" | "home" | "between";
}

export interface FlownDistance {
  /** Every flight of the trip, connections included (and the way home, when the trip flies back), km. */
  km: number;
  legs: FlightLeg[];
  airline: string | null;
  /** Whether it counts the flight home. */
  roundTrip: boolean;
}

type Airport = { iata: string; latitude: number; longitude: number };
type FlightLike = Pick<FlightRouteResult, "originAirport" | "destinationAirport" | "segments" | "airline">;

/** A flight's hops (each connection), airport to airport; null if an airport has no coordinates. */
function hops(flight: FlightLike): [Airport, Airport][] | null {
  const pairs: [Airport, Airport][] = flight.segments?.length
    ? flight.segments.map((s) => [s.origin, s.destination])
    : [[flight.originAirport, flight.destinationAirport]];
  const known = (a?: Airport) => typeof a?.latitude === "number" && typeof a?.longitude === "number";
  return pairs.every(([a, b]) => known(a) && known(b)) ? pairs : null;
}

function legsOf(pairs: [Airport, Airport][], part: FlightLeg["part"], back: boolean): FlightLeg[] {
  // The way back flies the same airports in reverse (the flight is booked as a round-trip fare; only its outbound
  // hops are recorded).
  const ordered = back ? [...pairs].reverse().map(([a, b]) => [b, a] as [Airport, Airport]) : pairs;
  return ordered.map(([a, b]) => ({
    from: a.iata,
    to: b.iata,
    km: Math.round(haversineKm({ lat: a.latitude, lng: a.longitude }, { lat: b.latitude, lng: b.longitude })),
    part,
  }));
}

/**
 * How far the trip flies, from its airports' coordinates: the flight out and, as it's booked as a round trip (a
 * destination trip, or a trip set as a round trip), the flight home; plus the flights between its destinations (a
 * single side trip flies there and back). Null with no flight, or when an airport has no coordinates (no guess).
 */
export function flownDistance(
  trip?: Pick<TripResponse, "tripType" | "isRoundTrip" | "roundTrip" | "flightRoute" | "sideTripFlights"> | null,
): FlownDistance | null {
  const main = trip?.flightRoute?.hasFlight ? trip.flightRoute.flight : null;
  if (!trip || !main) return null;
  const mainHops = hops(main);
  if (!mainHops) return null;
  const roundTrip = trip.tripType === "destination" || trip.isRoundTrip === true || trip.roundTrip === true;

  const between: FlightLeg[] = [];
  const side = trip.sideTripFlights;
  if (side?.mode === "flight") {
    for (const leg of side.legs ?? []) {
      if (!leg.hasFlight || !leg.flight) continue;
      const legHops = hops(leg.flight);
      if (!legHops) return null;
      between.push(...legsOf(legHops, "between", false));
      if (leg.kind === "round_trip") between.push(...legsOf(legHops, "between", true));
    }
  }

  const legs = [
    ...legsOf(mainHops, "out", false),
    ...between,
    ...(roundTrip ? legsOf(mainHops, "home", true) : []),
  ];
  const km = legs.reduce((sum, l) => sum + l.km, 0);
  return km > 0 ? { km, legs, airline: main.airline || null, roundTrip } : null;
}

export interface DrivingDay {
  /** The trip day, from 1. */
  day: number;
  label: string;
  km: number;
}

export interface DrivenDistance {
  /** The whole drive (a round trip's way home included), km. */
  km: number;
  /** What each driving day covered, in trip order. */
  days: DrivingDay[];
  roundTrip: boolean;
}

/**
 * How far the trip drives, from its route and plan: the routed drive (for a round trip, through the stops and back
 * to the start), else the plan's driven legs; and each driving day's share, from the stretch of route the day covers,
 * or (a day between two places) its leg split over the days it takes. Null when the trip doesn't drive.
 */
export function drivenDistance(
  trip: Pick<TripResponse, "tripType" | "isRoundTrip" | "roundTrip" | "sideTripFlights">,
  plan?: Pick<TripPlanResponse, "days" | "legs"> | null,
  route?: Pick<TripRouteResult, "distanceMeters"> | null,
): DrivenDistance | null {
  // A destination trip drives only when its destinations are reached by road; flown ones aren't driving.
  const drives = trip.tripType === "road_trip" || trip.sideTripFlights?.mode === "road";
  if (!drives) return null;
  const days = plan?.days ?? [];
  const legs = plan?.legs ?? [];

  const legDays = new Map<number, number>(); // stop reached -> driving days without a stretch of route
  for (const d of days) {
    if (d.routeFromKm == null && (d.driveMinutes ?? 0) > 0 && d.stopIndex != null) {
      legDays.set(d.stopIndex, (legDays.get(d.stopIndex) ?? 0) + 1);
    }
  }
  const driving: DrivingDay[] = [];
  for (const d of days) {
    let km: number | null = null;
    if (typeof d.routeFromKm === "number" && typeof d.routeToKm === "number") {
      km = d.routeToKm - d.routeFromKm;
    } else if ((d.driveMinutes ?? 0) > 0 && d.stopIndex != null) {
      const leg = legs.find((l) => l.destinationIndex === d.stopIndex);
      if (leg) km = leg.distanceKm / (legDays.get(d.stopIndex) ?? 1);
    }
    if (km != null && km >= 1) driving.push({ day: d.dayIndex + 1, label: d.stopName, km: Math.round(km) });
  }

  const routed = route?.distanceMeters && route.distanceMeters > 0 ? Math.round(route.distanceMeters / 1000) : null;
  const legTotal = Math.round(legs.reduce((sum, l) => sum + (l.distanceKm > 0 ? l.distanceKm : 0), 0));
  const dayTotal = driving.reduce((sum, d) => sum + d.km, 0);
  const km = routed ?? (legTotal > 0 ? legTotal : dayTotal);
  if (!km) return null;
  return {
    km,
    days: driving,
    roundTrip: trip.tripType === "road_trip" ? trip.isRoundTrip === true || trip.roundTrip === true : true,
  };
}

/** A place as the trip's members reviewed it. */
export interface ReviewedPlace {
  key: string;
  name: string;
  average: number;
  /** Reviews of it, and how many different members wrote them. */
  count: number;
  reviewers: number;
  reviews: PlaceReview[];
}

export function reviewedPlaces(reviews: PlaceReview[]): ReviewedPlace[] {
  const byKey = new Map<string, PlaceReview[]>();
  for (const r of reviews) {
    const key = r.activityKey || r.placeName.trim().toLowerCase();
    byKey.set(key, [...(byKey.get(key) ?? []), r]);
  }
  return [...byKey.entries()].map(([key, list]) => ({
    key,
    name: list[0].placeName,
    average: Math.round((list.reduce((s, r) => s + r.stars, 0) / list.length) * 10) / 10,
    count: list.length,
    reviewers: new Set(list.map((r) => r.uid)).size,
    reviews: list,
  }));
}

/**
 * The traveler's own best (4+ stars) and worst (3 or fewer) reviewed places: on a group trip only their reviews, on a
 * solo trip every review. Never the same place twice; either is absent when no review qualifies.
 */
export function personalReviewExtremes(
  reviews: PlaceReview[],
  myUid: string | undefined,
  groupTrip: boolean,
): { best: PlaceReview | null; worst: PlaceReview | null } {
  const mine = groupTrip ? (myUid ? reviews.filter((r) => r.uid === myUid) : []) : reviews;
  // Ties go to the review with more to say.
  const byText = (a: PlaceReview, b: PlaceReview) => b.text.length - a.text.length;
  const best = [...mine].sort((a, b) => b.stars - a.stars || byText(a, b))[0];
  const worst = [...mine].sort((a, b) => a.stars - b.stars || byText(a, b))[0];
  const bestOk = best && best.stars >= 4 ? best : null;
  const worstOk = worst && worst.stars <= 3 && worst.activityKey !== bestOk?.activityKey ? worst : null;
  return { best: bestOk, worst: worstOk };
}

/**
 * The group's best (4+ average) and worst (3 or lower) places, among those at least two members reviewed: what the
 * group agreed on, not one person's take. Never the same place twice.
 */
export function groupReviewExtremes(reviews: PlaceReview[]): { best: ReviewedPlace | null; worst: ReviewedPlace | null } {
  const shared = reviewedPlaces(reviews).filter((p) => p.reviewers >= 2);
  const best = [...shared].sort((a, b) => b.average - a.average || b.count - a.count)[0];
  const worst = [...shared].sort((a, b) => a.average - b.average || b.count - a.count)[0];
  const bestOk = best && best.average >= 4 ? best : null;
  const worstOk = worst && worst.average <= 3 && worst.key !== bestOk?.key ? worst : null;
  return { best: bestOk, worst: worstOk };
}

/** The day with the most journal entries (2 or more; the earlier day on a tie), with its entries. */
export function mostJournaledDay(entries: JournalEntry[]): { day: number; entries: JournalEntry[] } | null {
  const byDay = new Map<number, JournalEntry[]>();
  for (const e of entries) {
    if (e.day == null || !e.text.trim()) continue;
    byDay.set(e.day, [...(byDay.get(e.day) ?? []), e]);
  }
  const [top] = [...byDay.entries()].sort((a, b) => b[1].length - a[1].length || a[0] - b[0]);
  return top && top[1].length >= 2 ? { day: top[0], entries: top[1] } : null;
}

export function wordCount(text: string): number {
  return text.trim() ? text.trim().split(/\s+/).length : 0;
}

/** The journal in numbers: entries with words in them, their words, and the days they cover. */
export function journalTotals(entries: JournalEntry[]): { entries: number; words: number; days: number } {
  const written = entries.filter((e) => e.text.trim());
  return {
    entries: written.length,
    words: written.reduce((sum, e) => sum + wordCount(e.text), 0),
    days: new Set(written.map((e) => e.day).filter((d): d is number => d != null)).size,
  };
}

/** Every named place photos were taken at, most photographed first, with one of its photos. */
export function photographedPlaces(photos: AlbumPhoto[]): { name: string; count: number; sample: AlbumPhoto }[] {
  const byName = new Map<string, { name: string; count: number; sample: AlbumPhoto }>();
  for (const p of photos) {
    const name = p.location?.name?.trim();
    if (!name) continue;
    const key = name.toLowerCase();
    const seen = byName.get(key);
    if (seen) seen.count += 1;
    else byName.set(key, { name, count: 1, sample: p });
  }
  return [...byName.values()].sort((a, b) => b.count - a.count);
}

/** The day the most stops were checked off (3 or more; the earlier day on a tie), and which. */
export function busiestCheckoffDay(checkoffs: Checkoff[]): { day: number; names: string[] } | null {
  const byDay = new Map<number, string[]>();
  for (const c of checkoffs) byDay.set(c.day, [...(byDay.get(c.day) ?? []), c.name]);
  const [top] = [...byDay.entries()].sort((a, b) => b[1].length - a[1].length || a[0] - b[0]);
  return top && top[1].length >= 3 ? { day: top[0], names: top[1] } : null;
}

/** One member's part in one thing (photos, check-offs, reviews). */
export interface BoardEntry {
  uid: string;
  name: string;
  count: number;
  isMe: boolean;
  /** Reviews only: their stars, summed. */
  starsSum?: number;
}

/**
 * Who did how much of something, from who actually did it: only members with at least one, most first. Named by
 * their username, or the trip's record of them; never an invented member.
 */
export function board(
  items: { uid: string | null | undefined; username?: string | null; stars?: number }[],
  members: Record<string, { userId?: string; username?: string | null }>,
  myUid: string | undefined,
): BoardEntry[] {
  const tally = new Map<string, BoardEntry>();
  for (const item of items) {
    const uid = item.uid;
    if (!uid) continue;
    const isMe = uid === myUid;
    const known = members[uid]?.username ?? item.username;
    const entry = tally.get(uid) ?? {
      uid,
      name: isMe ? "You" : known ? `@${known}` : "A trip member",
      count: 0,
      isMe,
      starsSum: 0,
    };
    entry.count += 1;
    entry.starsSum = (entry.starsSum ?? 0) + (item.stars ?? 0);
    tally.set(uid, entry);
  }
  return [...tally.values()].sort((a, b) => b.count - a.count || Number(b.isMe) - Number(a.isMe));
}
