import type { DropdownOption } from "@/components/Dropdown";
import { durationBucket, type ShelfTrip, type TripStyle } from "@/lib/premadeTrips";

export type StyleFilter = TripStyle | "all";

export interface TripFilters {
  region: string;
  style: StyleFilter;
  duration: string;
}

export const REGIONS: DropdownOption[] = [
  { value: "all", label: "Everywhere" },
  { value: "europe", label: "Europe" },
  { value: "asia", label: "Asia" },
  { value: "north-america", label: "North America" },
];

export const STYLES: { value: StyleFilter; label: string; chip: string }[] = [
  { value: "all", label: "All styles", chip: "All trips" },
  { value: "city", label: "City breaks", chip: "City breaks" },
  { value: "road", label: "Road trips", chip: "Road trips" },
  { value: "outdoors", label: "Outdoors", chip: "Outdoors" },
  { value: "food", label: "Food", chip: "Food" },
];

export const DURATIONS: DropdownOption[] = [
  { value: "all", label: "Any length" },
  { value: "weekend", label: "Weekend", meta: "2-3 days" },
  { value: "short", label: "Short trip", meta: "4-5 days" },
  { value: "week", label: "One week", meta: "6-8 days" },
  { value: "extended", label: "Extended", meta: "9+ days" },
];

const REGION_NAMES: Record<string, string> = {
  europe: "Europe",
  asia: "Asia",
  "north-america": "North America",
};

/** The trip creation URL, prefilled from the hero search. */
export function createTripUrl({ region, style, duration }: TripFilters): string {
  const params = new URLSearchParams();
  if (region !== "all") {
    params.set("region", region);
    params.set("destination", REGION_NAMES[region] ?? region);
  }
  if (style !== "all") {
    params.set("style", style);
    if (style === "road") params.set("tripType", "road_trip");
  }
  if (duration !== "all") params.set("duration", duration);
  const qs = params.toString();
  return qs ? `/trips/create?${qs}` : "/trips/create";
}

/** Whether a premade trip passes the hero search and the style chips. Its length is the real trip's. */
export function matchesFilters({ trip, content }: ShelfTrip, { region, style, duration }: TripFilters): boolean {
  return (
    (region === "all" || content.region === region) &&
    (style === "all" || content.style === style) &&
    (duration === "all" || durationBucket(trip.days) === duration)
  );
}
