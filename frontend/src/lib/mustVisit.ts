import { useSyncExternalStore } from "react";

import {
  mustVisitResultsFor,
  subscribeMustVisitResults,
  type MustVisitPlace,
  type MustVisitResult,
} from "@/lib/api";

/** What the trip's last generation did with each must-visit place; updates whenever this tab reads or makes a plan. */
export function useMustVisitResults(tripId: string | null | undefined): MustVisitResult[] {
  return useSyncExternalStore(
    subscribeMustVisitResults,
    () => mustVisitResultsFor(tripId),
    () => mustVisitResultsFor(null),
  );
}

/** The results to list as "Couldn't fit": unscheduled, and only for a place still on the must-visit list. */
export function couldntFit(results: MustVisitResult[], list: MustVisitPlace[]): MustVisitResult[] {
  const onList = new Set(list.map((place) => place.placeId));
  return results.filter((result) => result.status === "unscheduled" && onList.has(result.placeId));
}

/** The entry's adder as the page shows it. */
export interface MustVisitAdder {
  /** The signed-in user added it. */
  mine: boolean;
  /** The adder's current username, when it isn't the signed-in user. */
  username: string;
  /** The group voted it on (Story 41): only the trip's owner can remove it. */
  byVote?: boolean;
}

/**
 * Whose must-visit entry an itinerary stop is, or null when no entry on the current list matches it. A stop is tied
 * to its entry by the id the last generation planned it under (which can differ from the id the entry was picked by),
 * then by the entry's own id, then by name. Removing an entry doesn't plan the trip again, so a stop can still say
 * it is a must-visit after its entry is gone (or in a plan from before results were kept, with ids that no longer
 * line up): with no entry there is no one to ask and nothing to remove, so null means the stop is not guarded.
 */
export function mustVisitAdder(
  stop: { name: string; placeId?: string | null },
  list: MustVisitPlace[],
  results: MustVisitResult[],
  currentUserId: string | null | undefined,
  /** The trip's owner may remove anyone's must-visit, so for them every entry counts as their own. */
  isOwner = false,
): MustVisitAdder | null {
  const planned = stop.placeId ? results.find((r) => r.plannedPlaceId === stop.placeId) : undefined;
  const wantedId = planned?.placeId ?? stop.placeId;
  const name = stop.name.trim().toLowerCase();
  const entry =
    (wantedId ? list.find((place) => place.placeId === wantedId) : undefined) ??
    list.find((place) => place.name.trim().toLowerCase() === name);
  if (!entry) return null;
  if (isOwner) return { mine: true, username: "" };
  if (entry.addedByVote) return { mine: false, username: "", byVote: true };
  if (!entry.addedBy || entry.addedBy === currentUserId) return { mine: true, username: "" };
  return { mine: false, username: entry.addedByUsername || "the person who added it" };
}

/**
 * The message for an action the planner refuses on a must-visit stop. On the user's own entry it is `own` (the
 * existing wording); on another member's it says to ask them, by their current username.
 */
export function mustVisitBlockMessage(adder: MustVisitAdder, stop: { name: string }, own: string): string {
  if (adder.mine) return own;
  if (adder.byVote) return `${stop.name} is a must-visit the group voted for. Only the trip's owner can remove it.`;
  return `${stop.name} is a must-visit place. Ask ${adder.username} to remove it.`;
}

/**
 * Why the planner won't let a stop be removed, swapped or excluded because it is a must-visit, or null if it will.
 * A stop is guarded only while a must-visit entry on the current list matches it: `own` is the message for the
 * user's own entry (for the trip's owner, every entry), and another member's says to ask them. A stop flagged must-visit by an older plan whose entry
 * has since been removed is not guarded.
 */
export function mustVisitStopGuard(
  stop: { name: string; placeId?: string | null; mustVisit?: boolean },
  list: MustVisitPlace[],
  results: MustVisitResult[],
  currentUserId: string | null | undefined,
  own: string,
  isOwner = false,
): string | null {
  const adder = stop.mustVisit ? mustVisitAdder(stop, list, results, currentUserId, isOwner) : null;
  return adder ? mustVisitBlockMessage(adder, stop, own) : null;
}
