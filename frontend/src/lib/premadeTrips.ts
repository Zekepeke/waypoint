import type { FeaturedTrip } from "@/lib/api";

export type TripStyle = "city" | "road" | "outdoors" | "food";
export type Region = "europe" | "asia" | "north-america";
export type DurationBucket = "weekend" | "short" | "week" | "extended";

/**
 * What the landing page says about a premade trip that its trip data doesn't: the blurb, the badge, the region and
 * style the filters use. The trip itself (its days, its stops and its path) is a real public trip in Firestore, seeded
 * by `scripts/seed_premade_trips.py`; the shelf reads those numbers from `GET /trips/featured`, not from here.
 * The slug is the trip's id without its "premade-" prefix, and keys the photo in `tripPhotos.ts`.
 */
export interface PremadeContent {
  slug: string;
  title: string;
  blurb: string;
  place: string;
  region: Region;
  style: TripStyle;
}

export const STYLE_LABELS: Record<TripStyle, string> = {
  city: "City break",
  road: "Road trip",
  outdoors: "Outdoors",
  food: "Food",
};

export function durationBucket(days: number): DurationBucket {
  if (days <= 3) return "weekend";
  if (days <= 5) return "short";
  if (days <= 8) return "week";
  return "extended";
}

export const premadeContent: PremadeContent[] = [
  { slug: "lisbon", title: "Five days in Lisbon", blurb: "Tiled lanes, Belém's monuments, and a day in Sintra.", place: "Portugal", region: "europe", style: "city" },
  { slug: "pch", title: "Pacific Coast Highway", blurb: "San Francisco to San Diego with cliffside stops.", place: "California", region: "north-america", style: "road" },
  { slug: "smokies", title: "Smoky Mountains weekend", blurb: "High overlooks, waterfalls, and a slow loop through Cades Cove.", place: "Tennessee", region: "north-america", style: "outdoors" },
  { slug: "tokyo", title: "Tokyo on a noodle budget", blurb: "Markets, ramen counters, and department store food halls.", place: "Japan", region: "asia", style: "food" },
  { slug: "route66", title: "Route 66, the short version", blurb: "Chicago to Santa Monica in ten days, roadside icons only.", place: "United States", region: "north-america", style: "road" },
  { slug: "chicago", title: "Long weekend in Chicago", blurb: "Cloud Gate, the Art Institute, and the skyline from Willis Tower.", place: "Illinois", region: "north-america", style: "city" },
  { slug: "yosemite", title: "Four days in Yosemite", blurb: "Granite walls, waterfalls, and the high country.", place: "California", region: "north-america", style: "outdoors" },
  { slug: "mexico-city", title: "Mexico City, five days of eating", blurb: "Markets and neighborhoods, from the Zócalo to Xochimilco.", place: "Mexico", region: "north-america", style: "food" },
  { slug: "italy", title: "Tuscany to the Amalfi Coast", blurb: "Florence, Siena, Rome, and the coast road, by car.", place: "Italy", region: "europe", style: "road" },
  { slug: "kyoto", title: "Kyoto in four days", blurb: "Temples, a bamboo grove, and the gates of Fushimi Inari.", place: "Japan", region: "asia", style: "city" },
];

const PREFIX = "premade-";

/** The curated content of a premade trip, by its trip id; undefined for a trip the shelf has no content for. */
export function contentFor(tripId: string): PremadeContent | undefined {
  if (!tripId.startsWith(PREFIX)) return undefined;
  const slug = tripId.slice(PREFIX.length);
  return premadeContent.find((c) => c.slug === slug);
}

/** A premade trip as the shelf shows it: the real trip's numbers and the curated words around them. */
export interface ShelfTrip {
  trip: FeaturedTrip;
  content: PremadeContent;
}

/** The featured trips that have curated content, in the curated order. Anything else the API returns is ignored. */
export function shelfTrips(featured: FeaturedTrip[]): ShelfTrip[] {
  const byId = new Map(featured.map((t) => [t.id, t]));
  return premadeContent.flatMap((content) => {
    const trip = byId.get(`${PREFIX}${content.slug}`);
    return trip ? [{ trip, content }] : [];
  });
}

export interface RouteMotif {
  /** SVG path in a 300 x 200 box. */
  d: string;
  start: [number, number];
  end: [number, number];
}

const BOX = { w: 300, h: 200, pad: 18 };

/**
 * A trip's real path as the card's route motif: its points projected flat (longitude shrunk by latitude), fitted into
 * the 300 x 200 box with their shape kept, and joined by a smooth curve. A trip with one point, or all points in one
 * spot, gets a short straight line.
 */
export function routeMotif(points: { lat: number; lng: number }[]): RouteMotif {
  const fallback: RouteMotif = { d: "M80 100 L220 100", start: [80, 100], end: [220, 100] };
  if (points.length < 2) return fallback;
  const meanLat = points.reduce((s, p) => s + p.lat, 0) / points.length;
  const flat = points.map((p) => ({ x: p.lng * Math.cos((meanLat * Math.PI) / 180), y: -p.lat }));
  const xs = flat.map((p) => p.x);
  const ys = flat.map((p) => p.y);
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const spanX = maxX - minX;
  const spanY = maxY - minY;
  if (spanX === 0 && spanY === 0) return fallback;
  const scale = Math.min((BOX.w - 2 * BOX.pad) / (spanX || 1e-9), (BOX.h - 2 * BOX.pad) / (spanY || 1e-9));
  const offX = (BOX.w - spanX * scale) / 2;
  const offY = (BOX.h - spanY * scale) / 2;
  const pts = flat.map((p) => [offX + (p.x - minX) * scale, offY + (p.y - minY) * scale] as [number, number]);
  const r = (n: number) => Math.round(n * 10) / 10;
  // Catmull-Rom through the points, as cubic segments.
  let d = `M${r(pts[0][0])} ${r(pts[0][1])}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    const c1: [number, number] = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2: [number, number] = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C ${r(c1[0])} ${r(c1[1])}, ${r(c2[0])} ${r(c2[1])}, ${r(p2[0])} ${r(p2[1])}`;
  }
  return { d, start: pts[0], end: pts[pts.length - 1] };
}
