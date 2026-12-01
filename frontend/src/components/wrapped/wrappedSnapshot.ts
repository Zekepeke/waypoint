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
import type { PlaceReviews, TravelState } from "@/lib/travel";

export const WRAPPED_SNAPSHOT_VERSION = 1;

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
}

export interface WrappedSources {
  workspace: TripWorkspace;
  benchmark: TripWrappedBenchmark;
  photos: AlbumPhoto[];
  travel: TravelState | null;
  reviews: PlaceReviews | null;
  journal: JournalEntry[];
  userTrips: TripResponse[];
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
