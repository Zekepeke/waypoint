/** Events near a trip day and pinning one to the plan (Story 10): the small rules the dialog and page share. */

import type { EventKind, PinnedItemAdded, TripEvent } from "@/lib/api";
import { toClock, toMinutes } from "@/lib/itineraryEdits";

/** How long an event lasts unless the traveler says otherwise. */
export const DEFAULT_EVENT_MIN = 150;
const LAST_MINUTE = 23 * 60 + 59;

/** The default end for an event starting at `start` ("HH:MM"): 2.5 hours later, never past 23:59. */
export function defaultEnd(start: string): string {
  const begin = toMinutes(start);
  return begin == null ? "" : toClock(Math.min(LAST_MINUTE, begin + DEFAULT_EVENT_MIN));
}

const KIND_LABEL: Record<EventKind, string> = {
  music: "Music",
  sports: "Sports",
  arts: "Arts & theater",
  film: "Film",
  family: "Family",
  other: "Event",
};

export function kindLabel(kind: EventKind): string {
  return KIND_LABEL[kind] ?? "Event";
}

function money(amount: number, currency?: string | null): string {
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: currency || "USD",
      maximumFractionDigits: amount % 1 === 0 ? 0 : 2,
    }).format(amount);
  } catch {
    return `${amount} ${currency ?? ""}`.trim();
  }
}

/** "$35–$120", "$15", or null when Ticketmaster gave no prices. */
export function priceLabel(event: TripEvent): string | null {
  const range = event.priceRange;
  if (!range || (range.min == null && range.max == null)) return null;
  const low = range.min ?? range.max!;
  const high = range.max ?? range.min!;
  return low === high ? money(low, range.currency) : `${money(low, range.currency)}–${money(high, range.currency)}`;
}

/** What adding a pinned item changed, one line each: stops sent to suggestions, meals moved or dropped, warnings. */
export function summarizeAdded(added: PinnedItemAdded): string[] {
  const lines = added.displaced.map((stop) => {
    if (stop.reason === "meal_moved" && stop.newStartTime) return `Moved ${stop.name} to ${stop.newStartTime}.`;
    if (stop.reason === "meal_dropped") return `Dropped ${stop.name}.`;
    return `Moved ${stop.name} to suggestions.`;
  });
  return [...lines, ...added.warnings];
}
