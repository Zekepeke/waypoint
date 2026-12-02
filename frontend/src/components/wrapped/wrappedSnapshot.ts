/**
 * What a traveler's Trip Wrapped is made from, kept the first time it's made (GET/PUT /trips/{id}/wrapped), so every
 * later open shows the same Wrapped instead of making it again from whatever the trip holds by then. Trimmed to what
 * the story reads: the plan's suggested places, hotel and flight search results and the route's line are left out.
 */
import type {
  AlbumPhoto,
  JournalEntry,
  TripResponse,
  TripWorkspace,
  TripWrappedBenchmark,
} from "@/lib/api";
import type { GroupBudget } from "@/lib/budget";
import type { PlaceReviews, TravelState, TripReviews } from "@/lib/travel";

export const WRAPPED_SNAPSHOT_VERSION = 1;

/** What the group logged spending on the trip (its Budget page's expenses), beside the plan's estimate. */
export interface WrappedSpending {
  /** Every expense logged, everyone's together. */
  groupCents: number;
  /** The traveler's own part of them. */
  myShareCents: number;
  /** How many expenses were logged. */
  expenses: number;
  /** How many people the trip's costs were split between. */
  travelers: number;
}

/** The trip's logged spending, or null when nothing was logged (so Wrapped shows only the estimate). */
export function wrappedSpending(budget: GroupBudget | null | undefined): WrappedSpending | null {
  if (!budget || budget.expenses.length === 0 || budget.spentCents <= 0) return null;
  return {
    groupCents: budget.spentCents,
    myShareCents: budget.myShareCents,
    expenses: budget.expenses.length,
    travelers: Math.max(1, budget.members.length),
  };
}

export interface WrappedSnapshot {
  version: number;
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos: AlbumPhoto[];
  travel: TravelState | null;
  reviews: PlaceReviews | null;
  journal: JournalEntry[];
  /** The traveler's trips, for their own averages: only their dates are kept. */
  userTrips: Pick<TripResponse, "id" | "startDate" | "endDate">[];
  /** What was actually spent, from the logged expenses (absent from Wrappeds kept before it was added). */
  spending?: WrappedSpending | null;
  /** The members' ratings of the trip and their favorite activities (absent from Wrappeds kept before). */
  tripReviews?: TripReviews | null;
}

export interface WrappedSources {
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos: AlbumPhoto[];
  travel: TravelState | null;
  reviews: PlaceReviews | null;
  journal: JournalEntry[];
  userTrips: TripResponse[];
  budget?: GroupBudget | null;
  tripReviews?: TripReviews | null;
}

export function buildWrappedSnapshot(src: WrappedSources): WrappedSnapshot {
  const { trip, plan, route } = src.workspace;
  const flight = trip.flightRoute
    ? { ...trip.flightRoute, options: [], additionalSuggestions: [] }
    : trip.flightRoute;
  const side = trip.sideTripFlights
    ? { ...trip.sideTripFlights, legs: trip.sideTripFlights.legs.map((l) => ({ ...l, options: [] })) }
    : trip.sideTripFlights;
  return {
    version: WRAPPED_SNAPSHOT_VERSION,
    workspace: {
      trip: { ...trip, flightRoute: flight, sideTripFlights: side, hotelOptions: null, stayHotels: [], packingList: [] },
      plan: { ...plan, suggestions: [] },
      route: route ? { ...route, points: [], overviewPolyline: null } : route,
    },
    benchmark: src.benchmark,
    photos: src.photos,
    travel: src.travel,
    reviews: src.reviews,
    journal: src.journal,
    userTrips: src.userTrips.map((t) => ({ id: t.id, startDate: t.startDate, endDate: t.endDate })),
    spending: wrappedSpending(src.budget),
    tripReviews: src.tripReviews ?? null,
  };
}

/** A kept snapshot this version of the page can show; anything else is made again. */
export function usableSnapshot(value: unknown): WrappedSnapshot | null {
  if (!value || typeof value !== "object") return null;
  const s = value as Partial<WrappedSnapshot>;
  return s.version === WRAPPED_SNAPSHOT_VERSION && s.workspace?.trip && s.workspace.plan && s.benchmark
    ? (s as WrappedSnapshot)
    : null;
}
