import type { TripLocation } from "@/components/planning/types";
import type { AssistantDayDiff, AssistantVisit, AssistantVisitChange } from "@/lib/assistant";

/** The itinerary as an assistant change would leave it (Story 9's "Preview on trip"): the trip page shows these in
 * place of its own stops, each changed one marked, without changing anything. Days the change doesn't touch are
 * the trip's own; a changed day is rebuilt from the change's "after" list, keeping each stop's own card data when
 * it's already on the trip, plus its removed stops as faded ghosts. */
export type ChangePreview = {
  locations: TripLocation[];
  /** How each shown stop differs from the plan, by location id. */
  diffs: Record<string, AssistantVisitChange>;
};

function keyOf(placeId: string | null | undefined, name: string): string {
  return placeId || `name:${name.toLowerCase()}`;
}

function fromVisit(visit: AssistantVisit): TripLocation {
  const at = visit.location ?? null;
  return {
    id: `preview-${keyOf(visit.placeId, visit.name)}`,
    placeId: visit.placeId ?? null,
    place_id: visit.placeId ?? null,
    name: visit.name,
    category: visit.category,
    isMeal: visit.isMeal,
    mustVisit: visit.mustVisit,
    imageUrl: visit.imageUrl ?? null,
    latitude: at?.lat ?? null,
    longitude: at?.lng ?? null,
    geometry: at ? { location: { lat: at.lat, lng: at.lng } } : null,
  };
}

function minutes(hhmm: string | null | undefined): number {
  if (!hhmm) return 0;
  const [h, m] = hhmm.split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

/** Anything with a day-by-day before/after: an assistant change, or an earlier version of the trip. */
export type PreviewSource = { preview: { days: AssistantDayDiff[] } };

export function previewLocations(locations: TripLocation[], change: PreviewSource): ChangePreview {
  const changedDays = new Set(change.preview.days.map((day) => day.dayNumber));
  const known = new Map(locations.map((loc) => [keyOf(loc.placeId, loc.name), loc]));
  const shown: TripLocation[] = locations.filter((loc) => !changedDays.has(loc.dayNumber ?? 1));
  const diffs: Record<string, AssistantVisitChange> = {};

  for (const day of change.preview.days) {
    const sameDay = locations.find((loc) => (loc.dayNumber ?? 1) === day.dayNumber);
    const dayInfo: Partial<TripLocation> = {
      dayNumber: day.dayNumber,
      dayTitle: sameDay?.dayTitle,
      dayDate: sameDay?.dayDate,
      dayWeather: sameDay?.dayWeather,
      planDate: day.date,
    };
    const place = (visit: AssistantVisit, change: AssistantVisitChange | null): TripLocation => {
      const base = known.get(keyOf(visit.placeId, visit.name)) ?? fromVisit(visit);
      const unchanged = change === null || change === "removed";
      return {
        ...base,
        ...dayInfo,
        startTime: visit.start,
        endTime: visit.end,
        timeWindow: unchanged ? base.timeWindow : null,
        // An hourly forecast is for the stop's old time.
        weather: unchanged ? base.weather : null,
      };
    };
    for (const visit of day.after) {
      const loc = place(visit, visit.change ?? null);
      if (visit.change) diffs[loc.id] = visit.change;
      shown.push(loc);
    }
    for (const visit of day.before) {
      if (visit.change !== "removed") continue; // a stop moved off this day shows on the day it moved to
      const loc = place(visit, "removed");
      diffs[loc.id] = "removed";
      shown.push(loc);
    }
  }
  shown.sort((a, b) => (a.dayNumber ?? 1) - (b.dayNumber ?? 1) || minutes(a.startTime) - minutes(b.startTime));
  return { locations: shown, diffs };
}
