import type { BrowseTrip, BudgetBand } from "@/lib/api";
import { getRegionBucket } from "@/lib/regionBucket";

/** The longest trip there can be (the trip form's limit): the length filter's top end. */
export const MAX_TRIP_DAYS = 30;

/** How Browse Trips' Curated and Community tabs order their trips (backend/app/services/browse.py sorted_page). */
export type BrowseSort =
  | "rating_desc" | "rating_asc" | "price_asc" | "price_desc" | "length_asc" | "length_desc" | "newest" | "oldest";

export const SORTS: { value: BrowseSort; label: string }[] = [
  { value: "rating_desc", label: "Rating: high to low" },
  { value: "rating_asc", label: "Rating: low to high" },
  { value: "price_asc", label: "Price: low to high" },
  { value: "price_desc", label: "Price: high to low" },
  { value: "length_asc", label: "Length: short to long" },
  { value: "length_desc", label: "Length: long to short" },
  { value: "newest", label: "Newest" },
  { value: "oldest", label: "Oldest" },
];

export const DEFAULT_SORT: BrowseSort = "rating_desc";

/** Filters on the Browse Trips page. "all" (or none chosen) lets every trip through. */
export interface BrowseFilters {
  region: string;
  styles: string[];
  budget: BudgetBand | "all";
  /** Trip length, days, both ends included: 1 to MAX_TRIP_DAYS is every trip. */
  minDays: number;
  maxDays: number;
  /** The order, not a filter: Clear filters leaves it. */
  sort: BrowseSort;
}

export const NO_FILTERS: BrowseFilters = {
  region: "all", styles: [], budget: "all", minDays: 1, maxDays: MAX_TRIP_DAYS, sort: DEFAULT_SORT,
};

/** The account the Waypoint team lists its own trips under. */
export const CURATED_USERNAME = "Waypoint_Originals";

/** Whether a trip is one of the team's own: a curated trip (Browse Trips' "Curated by the Waypoint Team", the
 * homepage's "Curated trip"), not a community one. */
export function isCurated(trip: Pick<BrowseTrip, "ownerUsername">): boolean {
  return trip.ownerUsername?.toLowerCase() === CURATED_USERNAME.toLowerCase();
}

export const BROWSE_REGIONS: { value: string; label: string }[] = [
  { value: "all", label: "Everywhere" },
  { value: "north-america", label: "North America" },
  { value: "latin-america", label: "Central & South America" },
  { value: "europe", label: "Europe" },
  { value: "asia", label: "Asia" },
  { value: "africa-middle-east", label: "Africa & Middle East" },
  { value: "oceania", label: "Oceania" },
];

/** The trip's whole budget per traveler, however long (BUDGET_BANDS_USD in backend/app/services/trips.py). */
export const BUDGET_BANDS: { value: BudgetBand | "all"; label: string; meta?: string }[] = [
  { value: "all", label: "Any budget" },
  { value: "budget", label: "Budget", meta: "Under $1,000" },
  { value: "moderate", label: "Mid-range", meta: "$1,000–3,000" },
  { value: "premium", label: "Premium", meta: "$3,000+" },
];

const COUNTRIES: Record<string, string> = {
  "united states": "north-america", "united states of america": "north-america", usa: "north-america",
  canada: "north-america", mexico: "north-america",
  guatemala: "latin-america", belize: "latin-america", "costa rica": "latin-america", panama: "latin-america",
  "el salvador": "latin-america", honduras: "latin-america", nicaragua: "latin-america", cuba: "latin-america",
  "dominican republic": "latin-america", jamaica: "latin-america", "puerto rico": "latin-america",
  bahamas: "latin-america", brazil: "latin-america", argentina: "latin-america", chile: "latin-america",
  peru: "latin-america", colombia: "latin-america", ecuador: "latin-america", bolivia: "latin-america",
  uruguay: "latin-america", paraguay: "latin-america", venezuela: "latin-america",
  "united kingdom": "europe", uk: "europe", england: "europe", scotland: "europe", wales: "europe",
  ireland: "europe", france: "europe", germany: "europe", italy: "europe", spain: "europe", portugal: "europe",
  netherlands: "europe", belgium: "europe", luxembourg: "europe", switzerland: "europe", austria: "europe",
  greece: "europe", croatia: "europe", slovenia: "europe", hungary: "europe", poland: "europe",
  czechia: "europe", "czech republic": "europe", slovakia: "europe", denmark: "europe", norway: "europe",
  sweden: "europe", finland: "europe", iceland: "europe", estonia: "europe", latvia: "europe",
  lithuania: "europe", romania: "europe", bulgaria: "europe", serbia: "europe", montenegro: "europe",
  albania: "europe", malta: "europe", cyprus: "europe", monaco: "europe", andorra: "europe",
  japan: "asia", china: "asia", "south korea": "asia", korea: "asia", taiwan: "asia", "hong kong": "asia",
  thailand: "asia", vietnam: "asia", "viet nam": "asia", cambodia: "asia", laos: "asia", malaysia: "asia",
  singapore: "asia", indonesia: "asia", philippines: "asia", india: "asia", nepal: "asia", "sri lanka": "asia",
  maldives: "asia", mongolia: "asia",
  turkey: "africa-middle-east", türkiye: "africa-middle-east", "united arab emirates": "africa-middle-east",
  israel: "africa-middle-east", jordan: "africa-middle-east", qatar: "africa-middle-east",
  "saudi arabia": "africa-middle-east", oman: "africa-middle-east", egypt: "africa-middle-east",
  morocco: "africa-middle-east", tunisia: "africa-middle-east", "south africa": "africa-middle-east",
  kenya: "africa-middle-east", tanzania: "africa-middle-east", namibia: "africa-middle-east",
  botswana: "africa-middle-east", ghana: "africa-middle-east", nigeria: "africa-middle-east",
  australia: "oceania", "new zealand": "oceania", fiji: "oceania",
};

/** Two-letter codes the place search ends some names with ("Cancún, ROO, Mexico" names Mexico; "Austin, TX" not). */
const US_AND_CANADA_CODES = new Set([
  "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "id", "il", "in", "ia", "ks", "ky", "la", "me",
  "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or",
  "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
  "on", "qc", "bc", "ab", "mb", "sk", "ns", "nb", "nl", "pe",
]);

const FROM_LAND_MASS: Record<string, string> = {
  north_america: "north-america",
  hawaii: "north-america",
  puerto_rico: "latin-america",
  japan: "asia",
  oceania: "oceania",
  iceland: "europe",
};

/** The regions one place name is in, read from its last parts: "Lisbon, Portugal", "Austin, TX", "Chicago, Illinois". */
function placeRegion(place: string): string | null {
  const parts = place.toLowerCase().split(",").map((part) => part.trim()).filter(Boolean);
  for (const part of [...parts].reverse()) {
    if (COUNTRIES[part]) return COUNTRIES[part];
  }
  if (parts.slice(1).some((part) => US_AND_CANADA_CODES.has(part))) return "north-america";
  // The rest (a US state's name, a well-known city on its own): what the road-trip check knows.
  const bucket = getRegionBucket(place);
  return bucket ? FROM_LAND_MASS[bucket] ?? null : null;
}

/** Every region a trip goes through: a road trip's summary names each end ("Paris, France → Berlin, Germany"). */
export function tripRegions(trip: { destinationSummary: string }): Set<string> {
  const regions = new Set<string>();
  for (const place of trip.destinationSummary.split(/→|->/)) {
    const region = placeRegion(place);
    if (region) regions.add(region);
  }
  return regions;
}

/** The styles listed trips use, most common first: the style filter offers these. */
export function stylesInUse(trips: BrowseTrip[]): string[] {
  const counts = new Map<string, number>();
  for (const trip of trips) for (const style of trip.styles) counts.set(style, (counts.get(style) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([style]) => style);
}

/** A style key as a filter chip shows it ("museums" -> "Museums", "roadside" -> "Roadside"). */
export function styleLabel(style: string): string {
  const words = style.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Whether the length filter narrows anything (1 to MAX_TRIP_DAYS lets every trip through). */
export function narrowsLength(filters: BrowseFilters): boolean {
  return filters.minDays > 1 || filters.maxDays < MAX_TRIP_DAYS;
}

export function hasFilters(filters: BrowseFilters): boolean {
  return filters.region !== "all" || filters.styles.length > 0 || filters.budget !== "all" || narrowsLength(filters);
}

/** Whether a trip passes the filters: in the region, using any one of the chosen styles, in the budget band. A trip
 * with no budget only shows under "Any budget", and one whose region can't be told only under "Everywhere". */
export function matchesBrowseFilters(trip: BrowseTrip, filters: BrowseFilters): boolean {
  if (filters.region !== "all" && !tripRegions(trip).has(filters.region)) return false;
  if (filters.styles.length > 0 && !trip.styles.some((style) => filters.styles.includes(style))) return false;
  if (filters.budget !== "all" && trip.budgetBand !== filters.budget) return false;
  const days = Math.round((Date.parse(trip.endDate) - Date.parse(trip.startDate)) / 86_400_000) + 1;
  if (days < filters.minDays || days > filters.maxDays) return false;
  return true;
}
