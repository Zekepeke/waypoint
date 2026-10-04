export type TripStyle = "city" | "road" | "outdoors" | "food";
export type Region = "europe" | "asia" | "north-america";
export type DurationBucket = "weekend" | "short" | "week" | "extended";
export type Tone = "accent" | "info" | "success" | "warning" | "error";

export interface PremadeTrip {
  id: string;
  title: string;
  blurb: string;
  place: string;
  region: Region;
  style: TripStyle;
  days: number;
  stops: number;
  price: 1 | 2 | 3;
  rating: number;
  reviews: number;
  tone: Tone;
  /** SVG path for the route motif drawn over the placeholder image. */
  route: string;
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

export const premadeTrips: PremadeTrip[] = [
  { id: "lisbon", title: "Five days in Lisbon", blurb: "Tiled lanes, late dinners, and a day trip to Sintra.", place: "Portugal", region: "europe", style: "city", days: 5, stops: 12, price: 2, rating: 4.95, reviews: 48, tone: "accent", route: "M20 160 C 80 90, 140 150, 200 90 S 270 60, 290 40" },
  { id: "pch", title: "Pacific Coast Highway", blurb: "San Francisco to San Diego with cliffside stops.", place: "California", region: "north-america", style: "road", days: 7, stops: 9, price: 3, rating: 4.98, reviews: 64, tone: "info", route: "M10 120 C 70 60, 110 170, 170 110 S 250 140, 295 70" },
  { id: "smokies", title: "Smoky Mountains weekend", blurb: "Two trailheads, one cabin, zero cell service.", place: "Tennessee", region: "north-america", style: "outdoors", days: 3, stops: 6, price: 1, rating: 4.92, reviews: 39, tone: "success", route: "M20 60 C 90 150, 150 40, 210 120 S 270 150, 290 110" },
  { id: "tokyo", title: "Tokyo on a noodle budget", blurb: "Ramen counters, depachika, and a rail pass plan.", place: "Japan", region: "asia", style: "food", days: 6, stops: 14, price: 2, rating: 4.97, reviews: 71, tone: "warning", route: "M15 150 C 80 120, 120 60, 190 100 S 260 70, 292 120" },
  { id: "route66", title: "Route 66, the short version", blurb: "Chicago to Santa Monica, diners and neon only.", place: "United States", region: "north-america", style: "road", days: 8, stops: 16, price: 2, rating: 4.9, reviews: 55, tone: "error", route: "M10 90 C 70 150, 130 50, 190 130 S 260 60, 296 100" },
  { id: "chicago", title: "Long weekend in Chicago", blurb: "Architecture river tour, deep dish, and jazz.", place: "Illinois", region: "north-america", style: "city", days: 3, stops: 8, price: 2, rating: 4.93, reviews: 42, tone: "accent", route: "M20 110 C 80 40, 140 170, 200 100 S 270 90, 288 150" },
];
