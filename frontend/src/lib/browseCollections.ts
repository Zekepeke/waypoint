/**
 * Browse Trips' Collections tab: listed trips grouped by theme ("Weekend getaways", "Road trips", "For food lovers"),
 * each a set of the page's own filters (so the server picks its trips, a page at a time). Also what the page keeps
 * in its URL (the tab, search, filters and collection), and the trip form's link for planning a trip like the ones
 * looked for when none match.
 */
import type { BudgetBand, TripType } from "@/lib/api";
import {
  BROWSE_REGIONS,
  DEFAULT_SORT,
  MAX_TRIP_DAYS,
  NO_FILTERS,
  SORTS,
  type BrowseFilters,
  type BrowseSort,
} from "@/lib/browseFilters";

export interface TripCollection {
  id: string;
  title: string;
  /** One line on what's in it. */
  blurb: string;
  filters: Partial<BrowseFilters>;
  tripType?: TripType;
}

/**
 * Every collection, in the order the tab shows them (the same ids and filters as COLLECTIONS in
 * backend/app/services/browse.py). Each holds Waypoint's curated trips and travelers' trips rated 4.6 or higher; one
 * no trip fits yet isn't shown until one does, so new ones can be added ahead of the trips for them.
 */
export const COLLECTIONS: TripCollection[] = [
  { id: "weekend", title: "Weekend getaways", blurb: "Three days or less, for a long weekend.", filters: { maxDays: 3 } },
  { id: "week", title: "A week away", blurb: "Five to nine days: time to settle in.", filters: { minDays: 5, maxDays: 9 } },
  { id: "long", title: "The long way", blurb: "Ten days or more, for the trip of the year.", filters: { minDays: 10 } },
  { id: "road", title: "Road trips", blurb: "Stop by stop, with the drive part of the trip.", filters: {}, tripType: "road_trip" },
  { id: "scenic", title: "Scenic drives", blurb: "Road trips for the views and the stops along the way.", filters: { styles: ["roadside", "nature"] }, tripType: "road_trip" },
  { id: "city", title: "City breaks", blurb: "One city, its neighborhoods and its sights.", filters: { styles: ["cities"] }, tripType: "destination" },
  { id: "food", title: "For food lovers", blurb: "Markets, local dishes and places worth the wait.", filters: { styles: ["food"] } },
  { id: "outdoors", title: "Into the outdoors", blurb: "National parks, gardens and trails.", filters: { styles: ["nature", "parks"] } },
  { id: "beaches", title: "Beach escapes", blurb: "Sand, coastlines and time by the water.", filters: { styles: ["beaches"] } },
  { id: "adventure", title: "For the adventurous", blurb: "Hikes, slopes and something to get the heart going.", filters: { styles: ["adventure"] } },
  { id: "culture", title: "Museums & culture", blurb: "Galleries, landmarks and history.", filters: { styles: ["museums", "sightseeing"] } },
  { id: "history", title: "History buffs", blurb: "Old towns, monuments and the stories behind them.", filters: { styles: ["history", "landmarks"] } },
  { id: "art", title: "Art & performance", blurb: "Galleries, theaters and concert halls.", filters: { styles: ["art"] } },
  { id: "nightlife", title: "After dark", blurb: "Bars, shows and nights out.", filters: { styles: ["nightlife", "entertainment"] } },
  { id: "family", title: "Family friendly", blurb: "Zoos, aquariums and days the kids will remember.", filters: { styles: ["family"] } },
  { id: "relax", title: "Slow & relaxing", blurb: "Spas, parks and an easy pace.", filters: { styles: ["relaxation"] } },
  { id: "shopping", title: "Shop till you drop", blurb: "Markets, boutiques and the big streets for it.", filters: { styles: ["shopping"] } },
  { id: "budget", title: "Under $1,000", blurb: "Whole trips for less than $1,000 a traveler.", filters: { budget: "budget" } },
  { id: "premium", title: "Treat yourself", blurb: "$3,000 and up, for when it's worth it.", filters: { budget: "premium" } },
  { id: "north-america", title: "Across North America", blurb: "From big cities to national parks.", filters: { region: "north-america" } },
  { id: "europe", title: "Around Europe", blurb: "Cities and countryside across Europe.", filters: { region: "europe" } },
  { id: "asia", title: "Through Asia", blurb: "Temples, street food and skylines.", filters: { region: "asia" } },
  { id: "latin-america", title: "Central & South America", blurb: "Ruins, rainforests and colorful cities.", filters: { region: "latin-america" } },
  { id: "africa-middle-east", title: "Africa & the Middle East", blurb: "Souks, safaris and ancient wonders.", filters: { region: "africa-middle-east" } },
  { id: "oceania", title: "Down under & the Pacific", blurb: "Australia, New Zealand and the islands.", filters: { region: "oceania" } },
];

export function collectionById(id: string | null | undefined): TripCollection | null {
  return COLLECTIONS.find((c) => c.id === id) ?? null;
}

export function collectionFilters(collection: TripCollection): BrowseFilters {
  return { ...NO_FILTERS, ...collection.filters };
}

// --- The page's URL: ?tab=curated&q=lisbon&region=europe&budget=budget&styles=food,museums&min=3&max=7&sort=newest ---

const REGIONS = new Set(BROWSE_REGIONS.map((r) => r.value));
const BANDS = new Set<string>(["budget", "moderate", "premium"]);
const SORT_VALUES = new Set<string>(SORTS.map((s) => s.value));

function days(value: string | null, fallback: number): number {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= MAX_TRIP_DAYS ? n : fallback;
}

/** The filters a link carries; anything it doesn't (or gets wrong) is left at none. */
export function filtersFromParams(params: URLSearchParams): BrowseFilters {
  const region = params.get("region") ?? "all";
  const budget = params.get("budget") ?? "all";
  const sort = params.get("sort") ?? DEFAULT_SORT;
  let minDays = days(params.get("min"), 1);
  let maxDays = days(params.get("max"), MAX_TRIP_DAYS);
  if (minDays > maxDays) [minDays, maxDays] = [maxDays, minDays];
  return {
    region: REGIONS.has(region) ? region : "all",
    budget: BANDS.has(budget) ? (budget as BudgetBand) : "all",
    styles: (params.get("styles") ?? "").split(",").map((s) => s.trim()).filter(Boolean),
    minDays,
    maxDays,
    sort: SORT_VALUES.has(sort) ? (sort as BrowseSort) : DEFAULT_SORT,
  };
}

/** The filters as a link carries them: only what differs from none. */
export function filtersToParams(filters: BrowseFilters, params = new URLSearchParams()): URLSearchParams {
  if (filters.region !== "all") params.set("region", filters.region);
  if (filters.budget !== "all") params.set("budget", filters.budget);
  if (filters.styles.length > 0) params.set("styles", filters.styles.join(","));
  if (filters.minDays > 1) params.set("min", String(filters.minDays));
  if (filters.maxDays < MAX_TRIP_DAYS) params.set("max", String(filters.maxDays));
  if (filters.sort !== DEFAULT_SORT) params.set("sort", filters.sort);
  return params;
}

// --- Planning one yourself: the trip form, filled in from what was looked for ---

/** A budget in each band, for the trip form's budget box. */
const BAND_BUDGET: Record<BudgetBand, number> = { budget: 900, moderate: 2000, premium: 4000 };

/** The trip form (/trips/create) filled in from the filters and search: the place, styles, length, budget and kind. */
export function planTripUrl(filters: BrowseFilters, query = "", tripType?: TripType | null): string {
  const params = new URLSearchParams();
  const place = query.trim();
  if (place) {
    params.set("destination", place);
  } else if (filters.region !== "all") {
    params.set("region", filters.region);
    params.set("destination", BROWSE_REGIONS.find((r) => r.value === filters.region)?.label ?? filters.region);
  }
  if (filters.styles.length > 0) params.set("style", filters.styles.join(","));
  // As long as the shortest asked for (else the longest): the form counts days after the first.
  const length = filters.minDays > 1 ? filters.minDays : filters.maxDays < MAX_TRIP_DAYS ? filters.maxDays : null;
  if (length) params.set("duration", String(length - 1));
  if (filters.budget !== "all") params.set("budget", String(BAND_BUDGET[filters.budget]));
  if (tripType) params.set("tripType", tripType);
  const qs = params.toString();
  return qs ? `/trips/create?${qs}` : "/trips/create";
}
