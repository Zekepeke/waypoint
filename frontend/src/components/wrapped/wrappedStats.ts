/**
 * The numbers Trip Wrapped's slides are made of, worked out only from what the trip actually recorded: its flight,
 * check-offs, reviews, photos and journal. Each returns null (or nothing) when there isn't enough to say something
 * true, so a slide built on it is left out rather than filled in.
 */
import type { AlbumPhoto, FlightRouteResponse, JournalEntry } from "@/lib/api";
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
}

export interface FlownDistance {
  /** One way, over every leg (connections included), km. */
  km: number;
  legs: FlightLeg[];
  airline: string | null;
}

/** How far the trip's chosen flight flies one way, from its airports' coordinates; null with no flight. */
export function flownDistance(route?: FlightRouteResponse | null): FlownDistance | null {
  const flight = route?.hasFlight ? route.flight : null;
  if (!flight) return null;
  const pairs = flight.segments?.length
    ? flight.segments.map((s) => [s.origin, s.destination] as const)
    : [[flight.originAirport, flight.destinationAirport] as const];
  const legs: FlightLeg[] = [];
  for (const [from, to] of pairs) {
    if (![from?.latitude, from?.longitude, to?.latitude, to?.longitude].every((n) => typeof n === "number")) {
      return null; // an airport without coordinates: no distance rather than a guess
    }
    legs.push({
      from: from.iata,
      to: to.iata,
      km: Math.round(haversineKm({ lat: from.latitude, lng: from.longitude }, { lat: to.latitude, lng: to.longitude })),
    });
  }
  const km = legs.reduce((sum, l) => sum + l.km, 0);
  return km > 0 ? { km, legs, airline: flight.airline || null } : null;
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
