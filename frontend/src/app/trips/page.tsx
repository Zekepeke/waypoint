"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { ApiError, currentTripVersion, deleteTrip, updateTripName, type TripResponse } from "@/lib/api";
import EditableTripTitle from "@/components/EditableTripTitle";
import InviteInbox from "@/components/InviteInbox";
import PhotoCredit from "@/components/PhotoCredit";
import TripPhotoDialog from "@/components/TripPhotoDialog";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { lookupKnownAirportOrCityCoords } from "@/lib/cityCoords";
import { getNormalizedCoords } from "@/lib/mapCache";
import { loadTripList, readCachedTripList, writeCachedTripList } from "@/lib/myTripsCache";
import { prefetchTripAlbum } from "@/lib/tripAlbumPrefetch";
import {
  forgetSharedTripWorkspace,
  prefetchTripWorkspace,
  readSharedTripWorkspace,
  renameSharedTripWorkspace,
} from "@/lib/tripPlanCache";
import { useAuth } from "@/context/AuthContext";
import Dropdown from "@/components/Dropdown";
import LengthFilter from "@/components/browse/LengthFilter";
import { Button, Card, Input, Modal, Toast } from "@/components/ui";
import { takeFlashMessage } from "@/lib/flashMessage";
import { routes } from "@/lib/routes";
import { useSelectedTabInView } from "@/lib/useSelectedTabInView";
import { BROWSE_REGIONS, MAX_TRIP_DAYS, styleLabel, tripRegions } from "@/lib/browseFilters";

type SubFilter = "all" | "planned" | "finished" | "created" | "shared";

export type TripSort =
  | "departure_asc"
  | "departure_desc"
  | "length_asc"
  | "length_desc"
  | "name_asc"
  | "newest";

export const TRIP_SORTS: { value: TripSort; label: string }[] = [
  { value: "departure_asc", label: "Departure: soonest" },
  { value: "departure_desc", label: "Departure: latest" },
  { value: "length_asc", label: "Length: short to long" },
  { value: "length_desc", label: "Length: long to short" },
  { value: "name_asc", label: "Name: A to Z" },
  { value: "newest", label: "Recently created" },
];

/** The page's heading, for the tab being viewed: what the trips under it are. */
const HEADINGS: Record<SubFilter, { eyebrow: string; title: ReactNode }> = {
  all: {
    eyebrow: "Manage and revisit your custom itineraries",
    title: (
      <>
        Your <span className="wp-emphasis">Journeys</span>
      </>
    ),
  },
  created: {
    eyebrow: "Trips currently being planned",
    title: (
      <>
        In <span className="wp-emphasis">Planning</span>
      </>
    ),
  },
  planned: {
    eyebrow: "Active and upcoming itineraries ready for travel",
    title: (
      <>
        <span className="wp-emphasis">Planned</span> Trips
      </>
    ),
  },
  finished: {
    eyebrow: "Revisit your completed journeys and Trip Wrapped recaps",
    title: (
      <>
        <span className="wp-emphasis">Finished</span> Trips
      </>
    ),
  },
  shared: {
    eyebrow: "Trips where you have been invited to collaborate",
    title: (
      <>
        Invited <span className="wp-emphasis">to</span>
      </>
    ),
  },
};

interface SavedTrip {
  id: string;
  userId?: string;
  name: string;
  type: "destination" | "road_trip";
  destination: string;
  departureDate: string;
  returnDate: string;
  budget?: number | string;
  style?: string;
  pacing?: string;
  isRoundTrip?: boolean;
  createdAt?: string;
  /** The traveler owns or edits the saved trip, so can rename it (local-only drafts can't be). */
  canEdit?: boolean;
  isOwner?: boolean;
  role?: string;
  ownerName?: string;
  lat?: number | null;
  lng?: number | null;
  imageUrl?: string | null;
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  /** Its planning is finished: it opens as the trip itself, with its photo album (/trip-album), not the planner. */
  finished?: boolean;
  /** The trip has ended: post planning and post trip completion, Waypoint Wrapped available, locked from edits. */
  ended?: boolean;
  status?: string;
}

/**
 * A trip is finished ONLY when it is post-planning AND post-trip-completion (endedAt is set, or status is 'completed').
 * In this phase, Waypoint Wrapped is available, and the trip is sealed: it cannot be edited for new pictures,
 * itinerary changes, or rename.
 */
export function isFinishedTrip(trip: { ended?: boolean; endedAt?: string | null; status?: string }): boolean {
  return Boolean(trip.ended || trip.endedAt || trip.status === "completed");
}

export function isPlannedTrip(trip: { ended?: boolean; endedAt?: string | null; status?: string }): boolean {
  return !isFinishedTrip(trip);
}

/** Where a trip opens: the end-of-trip review once ended, photo album once finished, or planner while planned. */
function tripHref(trip: { id: string; finished?: boolean; ended?: boolean; endedAt?: string | null; status?: string }): string {
  // An ended trip's review lives on the album page (/trip-review only redirects there), so it links there directly.
  return `${trip.finished || isFinishedTrip(trip) ? "/trip-album" : "/trip-planning"}?id=${encodeURIComponent(trip.id)}`;
}

/** Load what a trip's page needs before it's opened: the album's data for a planned or ended trip, else the planner's. */
function prefetchTrip(trip: { id: string; finished?: boolean; ended?: boolean; endedAt?: string | null; status?: string }): void {
  if (trip.finished || isFinishedTrip(trip)) prefetchTripAlbum(trip.id);
  else void prefetchTripWorkspace(trip.id);
}

function calculateDays(startDate?: string, endDate?: string): number {
  if (!startDate || !endDate) return 7;
  const start = new Date(startDate);
  const end = new Date(endDate);
  const diffTime = end.getTime() - start.getTime();
  const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
  return diffDays > 0 ? diffDays : 1;
}

export default function TripsPage() {
  const { firebaseUser, loading: authLoading } = useAuth();
  const initialLocal = useRef<SavedTrip[]>([]);
  // The list as this user last saw it, drawn at once and refreshed below (the page only mounts in the browser, once
  // RequireAuth has a signed-in user, so localStorage is there).
  const [trips, setTrips] = useState<SavedTrip[]>(() => readCachedTripList<SavedTrip>(firebaseUser?.uid) ?? []);
  const [loading, setLoading] = useState<boolean>(true);
  const [subFilter, setSubFilter] = useState<SubFilter>("all");
  const tabStripRef = useSelectedTabInView<HTMLDivElement>(subFilter);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [region, setRegion] = useState<string>("all");
  const [minDays, setMinDays] = useState<number>(1);
  const [maxDays, setMaxDays] = useState<number>(MAX_TRIP_DAYS);
  const [sort, setSort] = useState<TripSort>("departure_asc");
  const [selectedStyles, setSelectedStyles] = useState<string[]>([]);
  const [renamingTripId, setRenamingTripId] = useState<string | null>(null);
  const [tripToDelete, setTripToDelete] = useState<{ id: string; name: string } | null>(null);
  const [isDeleting, setIsDeleting] = useState<boolean>(false);
  const [deleteNotification, setDeleteNotification] = useState<string | null>(null);
  // A message left by the page we came from, e.g. being removed from a trip.
  const [flashMessage, setFlashMessage] = useState<string | null>(null);
  useEffect(() => {
    // sessionStorage only exists in the browser, so this can't be the initial state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setFlashMessage(takeFlashMessage());
  }, []);

  async function handleConfirmDelete() {
    if (!tripToDelete) return;
    setIsDeleting(true);
    const targetId = tripToDelete.id;
    const targetName = tripToDelete.name;

    try {
      await deleteTrip(targetId);
      forgetSharedTripWorkspace(targetId);
    } catch (err) {
      console.warn("Backend delete encountered an issue, proceeding with local removal:", err);
    } finally {
      setTrips((prev) => prev.filter((t) => t.id !== targetId));

      if (typeof window !== "undefined") {
        try {
          const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
          const filtered = stored.filter((t: SavedTrip) => t.id !== targetId);
          localStorage.setItem("waypoint_trips", JSON.stringify(filtered));
        } catch {
          // ignore parsing error
        }
      }

      setIsDeleting(false);
      setTripToDelete(null);
      setDeleteNotification(`"${targetName}" was removed.`);
      setTimeout(() => {
        setDeleteNotification(null);
      }, 3500);
    }
  }

  const router = useRouter();
  // Hover timers by trip: a Map kept for the page's life (not render state, and not a ref, which the handlers below
  // couldn't be passed to from render).
  const [prefetchTimers] = useState(() => new Map<string, ReturnType<typeof setTimeout>>());

  function handleMouseEnterTrip(trip: SavedTrip) {
    const tripId = trip.id;
    if (prefetchTimers.has(tripId)) return;
    const timer = setTimeout(() => {
      prefetchTimers.delete(tripId);
      prefetchTrip(trip);
    }, 600);
    prefetchTimers.set(tripId, timer);
  }

  function handleMouseLeaveTrip(tripId: string) {
    const timer = prefetchTimers.get(tripId);
    if (timer) {
      clearTimeout(timer);
      prefetchTimers.delete(tripId);
    }
  }

  function openTrip(trip: { id: string; finished?: boolean; ended?: boolean; endedAt?: string | null; status?: string }) {
    router.push(tripHref(trip));
  }

  /** Rename a trip from its card: shown at once, saved to the trip, put back (with the reason) if that fails. */
  async function handleRenameTrip(tripId: string, name: string) {
    const previous = trips.find((t) => t.id === tripId)?.name;
    const setName = (value: string) =>
      setTrips((current) => current.map((t) => (t.id === tripId ? { ...t, name: value } : t)));
    setName(name);
    try {
      // A card drawn from the saved list can be renamed before the fresh list (which carries each trip's version,
      // sent with the edit) is in: wait for it.
      if (currentTripVersion(tripId) === undefined) await inFlight.get("list");
      const updated = await updateTripName(tripId, name);
      setName(updated.name || name);
      renameSharedTripWorkspace(tripId, updated.name || name);
      try {
        const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
        if (Array.isArray(stored)) {
          localStorage.setItem(
            "waypoint_trips",
            JSON.stringify(stored.map((t: { id?: string }) => (t && t.id === tripId ? { ...t, name: updated.name || name } : t)))
          );
        }
      } catch {
        // The draft copy only fills in placeholders; the saved trip has the new name
      }
    } catch (err) {
      if (previous !== undefined) setName(previous);
      throw err instanceof ApiError ? new Error(err.message) : err;
    }
  }

  // The trip whose photo is being changed (TripPhotoDialog).
  const [photoTripId, setPhotoTripId] = useState<string | null>(null);
  const photoTrip = trips.find((t) => t.id === photoTripId) ?? null;

  function handlePhotoSaved(updated: TripResponse) {
    const photo = { imageUrl: updated.imageUrl ?? null, imageCredit: null, imageCreditUrl: null };
    setTrips((current) => current.map((t) => (t.id === updated.id ? { ...t, ...photo } : t)));
    try {
      const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
      if (Array.isArray(stored)) {
        localStorage.setItem(
          "waypoint_trips",
          JSON.stringify(stored.map((t: { id?: string }) => (t && t.id === updated.id ? { ...t, ...photo } : t)))
        );
      }
    } catch {
      // The draft copy only fills in placeholders; the saved trip has the new photo
    }
  }

  const userId = firebaseUser?.uid;
  // Bumped when an invite is accepted, so the trip it opens up is fetched right away.
  const [reloadKey, setReloadKey] = useState(0);
  // The list fetch in flight (it never rejects), for an edit that needs what it brings back. Held in a Map kept for
  // the page's life, as prefetchTimers is: a ref couldn't be read by the rename handler passed from render.
  const [inFlight] = useState(() => new Map<"list", Promise<void>>());

  // Fetch from Firestore via backend API once auth has settled, and again when the user changes
  useEffect(() => {
    if (authLoading || !userId) return;
    let cancelled = false;
    const currentUid = userId;

    async function fetchTrips() {
      setLoading(true);

      // Read local drafts strictly scoped to this authenticated user
      let userLocalDrafts: SavedTrip[] = [];
      try {
        const stored = localStorage.getItem("waypoint_trips");
        if (stored) {
          const parsed = JSON.parse(stored);
          if (Array.isArray(parsed)) {
            userLocalDrafts = parsed.filter(
              (t: SavedTrip) => t.userId && t.userId === currentUid
            );
            initialLocal.current = userLocalDrafts;
          }
        }
      } catch {
        // ignore parsing errors
      }

      try {
        const remoteTrips = await loadTripList();
        if (cancelled) return;

        // Authorization check: ensure caller is owner, member, or shared user
        const accessibleTrips = remoteTrips.filter((rt: TripResponse) => {
          if (rt.tripMembers && currentUid in rt.tripMembers) return true;
          if (rt.sharedUserIds && rt.sharedUserIds.includes(currentUid)) return true;
          if (rt.isPublic || rt.visibility === "public") return true;
          return false;
        });

        const mappedRemote: SavedTrip[] = accessibleTrips.map((rt: TripResponse) => {
          const member = rt.tripMembers?.[currentUid];
          const hasMembers = rt.tripMembers && Object.keys(rt.tripMembers).length > 0;
          const isOwner = member ? member.role === "owner" : !hasMembers;
          const role = member?.role || (isOwner ? "owner" : "editor");
          const ownerEntry = Object.values(rt.tripMembers || {}).find((m) => m.role === "owner");
          const ownerName = ownerEntry?.username || (isOwner ? "You" : undefined);

          const ws = readSharedTripWorkspace(rt.id);
          const firstLocWithCoords = ws?.locations.find((l) => getNormalizedCoords(l) != null);
          const cachedCoords = firstLocWithCoords ? getNormalizedCoords(firstLocWithCoords) : null;
          const destName = rt.destinationSummary || rt.primaryDestination || rt.name;
          const knownCoords = lookupKnownAirportOrCityCoords(destName);

          const defaultPhoto = getDefaultTripPhoto(destName, rt.preferences?.tripStyles?.[0]);
          const finalImageUrl = rt.imageUrl || ws?.trip?.imageUrl || defaultPhoto.url;
          const finalImageCredit = rt.imageUrl
            ? (rt.imageCredit ?? ws?.trip?.imageCredit ?? null)
            : defaultPhoto.credit;
          const finalImageCreditUrl = rt.imageUrl
            ? (rt.imageCreditUrl ?? ws?.trip?.imageCreditUrl ?? null)
            : defaultPhoto.creditUrl;

          return {
            id: rt.id,
            userId: currentUid,
            name: rt.name,
            type: rt.tripType,
            destination: destName,
            departureDate: rt.startDate,
            returnDate: rt.endDate,
            budget: rt.preferences?.budget,
            style: rt.preferences?.tripStyles?.[0],
            pacing: rt.preferences?.pace,
            isRoundTrip: rt.isRoundTrip,
            createdAt: rt.createdAt,
            canEdit: ["owner", "editor"].includes(role),
            isOwner,
            role,
            ownerName,
            lat: cachedCoords?.lat ?? knownCoords?.lat ?? null,
            lng: cachedCoords?.lng ?? knownCoords?.lng ?? null,
            imageUrl: finalImageUrl,
            imageCredit: finalImageCredit,
            imageCreditUrl: finalImageCreditUrl,
            finished: Boolean(rt.finishedAt),
            ended: Boolean(rt.endedAt || rt.status === "completed"),
            status: rt.status,
          };
        });

        // Merge: prioritize Firestore documents, preserving local-only drafts ONLY for this user
        const remoteIds = new Set(mappedRemote.map((t) => t.id));
        const unsyncedDrafts = userLocalDrafts
          .filter((lt) => !remoteIds.has(lt.id))
          .map((lt) => {
            const ws = readSharedTripWorkspace(lt.id);
            const firstLocWithCoords = ws?.locations.find((l) => getNormalizedCoords(l) != null);
            const cachedCoords = firstLocWithCoords ? getNormalizedCoords(firstLocWithCoords) : null;
            const destName = lt.destination || lt.name;
            const knownCoords = lookupKnownAirportOrCityCoords(destName);
            const defaultPhoto = getDefaultTripPhoto(destName, lt.style);
            const finalImageUrl = lt.imageUrl || ws?.trip?.imageUrl || defaultPhoto.url;
            const finalImageCredit = lt.imageUrl
              ? (lt.imageCredit ?? ws?.trip?.imageCredit ?? null)
              : defaultPhoto.credit;
            const finalImageCreditUrl = lt.imageUrl
              ? (lt.imageCreditUrl ?? ws?.trip?.imageCreditUrl ?? null)
              : defaultPhoto.creditUrl;

            return {
              ...lt,
              isOwner: true,
              role: "owner",
              canEdit: true,
              destination: destName,
              lat: lt.lat ?? cachedCoords?.lat ?? knownCoords?.lat ?? null,
              lng: lt.lng ?? cachedCoords?.lng ?? knownCoords?.lng ?? null,
              imageUrl: finalImageUrl,
              imageCredit: finalImageCredit,
              imageCreditUrl: finalImageCreditUrl,
            };
          });
        const combined = [...mappedRemote, ...unsyncedDrafts];

        setTrips(combined);
      } catch (err) {
        console.warn("Could not fetch trips from Firestore, showing local drafts:", err);
        if (!cancelled && userLocalDrafts.length > 0) {
          setTrips(userLocalDrafts);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    inFlight.set("list", fetchTrips());
    return () => {
      cancelled = true;
    };
  }, [authLoading, userId, reloadKey]);

  // Keep the saved copy in step with what's shown (after the backend answered, and after a rename, photo or delete).
  useEffect(() => {
    if (!loading && userId) writeCachedTripList(userId, trips);
  }, [loading, userId, trips]);

  if (authLoading) {
    return (
      <main className="wp-container wp-section flex justify-center select-none">
        <div role="status" className="flex flex-col items-center gap-3" style={{ color: "var(--color-accent)" }}>
          <span className="wp-spinner" style={{ width: "2rem", height: "2rem" }} aria-hidden="true" />
          <p className="wp-body-sm font-medium" style={{ color: "var(--color-text-secondary)" }}>Verifying account access...</p>
        </div>
      </main>
    );
  }

  if (!firebaseUser) {
    return (
      <main className="wp-container wp-section flex justify-center text-center select-none">
        <div className="wp-state w-full max-w-md">
          <h2 className="wp-h3">Sign in to view your trips</h2>
          <p className="wp-body-sm mt-2" style={{ color: "var(--color-text-secondary)" }}>
            You must be signed in to access and manage your itineraries.
          </p>
          <div className="mt-6 flex justify-center">
            <Button href={routes.login}>Sign In</Button>
          </div>
        </div>
      </main>
    );
  }

  const trashIcon = (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
            </svg>
  );
  const pinIcon = (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
                <path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" />
                <circle cx="12" cy="9.5" r="2.5" />
              </svg>
  );

  const availableStyles = Array.from(
    new Set(trips.map((t) => t.style).filter((s): s is string => Boolean(s)))
  );

  const hasActiveFilters =
    region !== "all" ||
    minDays > 1 ||
    maxDays < MAX_TRIP_DAYS ||
    selectedStyles.length > 0;

  const clearFilters = () => {
    setRegion("all");
    setMinDays(1);
    setMaxDays(MAX_TRIP_DAYS);
    setSelectedStyles([]);
  };

  const query = searchQuery.trim().toLowerCase();
  const matchesQuery = (t: SavedTrip) => {
    if (!query) return true;
    return (
      t.name.toLowerCase().includes(query) ||
      t.destination.toLowerCase().includes(query) ||
      Boolean(t.style && t.style.toLowerCase().includes(query)) ||
      Boolean(t.ownerName && t.ownerName.toLowerCase().includes(query))
    );
  };

  const matchesRegion = (t: SavedTrip) => {
    if (region === "all") return true;
    const dest = t.destination || t.name;
    const regions = tripRegions({ destinationSummary: dest });
    return regions.has(region);
  };

  const matchesLength = (t: SavedTrip) => {
    const days = calculateDays(t.departureDate, t.returnDate);
    return days >= minDays && days <= maxDays;
  };

  const matchesStyle = (t: SavedTrip) => {
    if (selectedStyles.length === 0) return true;
    return Boolean(t.style && selectedStyles.includes(t.style));
  };

  const displayedTrips = trips.filter(
    (t) => matchesQuery(t) && matchesRegion(t) && matchesLength(t) && matchesStyle(t)
  );

  displayedTrips.sort((a, b) => {
    switch (sort) {
      case "departure_asc": {
        const da = a.departureDate ? new Date(a.departureDate).getTime() : Infinity;
        const db = b.departureDate ? new Date(b.departureDate).getTime() : Infinity;
        return da - db;
      }
      case "departure_desc": {
        const da = a.departureDate ? new Date(a.departureDate).getTime() : -Infinity;
        const db = b.departureDate ? new Date(b.departureDate).getTime() : -Infinity;
        return db - da;
      }
      case "length_asc": {
        return calculateDays(a.departureDate, a.returnDate) - calculateDays(b.departureDate, b.returnDate);
      }
      case "length_desc": {
        return calculateDays(b.departureDate, b.returnDate) - calculateDays(a.departureDate, a.returnDate);
      }
      case "name_asc": {
        return a.name.localeCompare(b.name);
      }
      case "newest": {
        const ca = a.createdAt ? new Date(a.createdAt).getTime() : 0;
        const cb = b.createdAt ? new Date(b.createdAt).getTime() : 0;
        return cb - ca;
      }
      default:
        return 0;
    }
  });

  const inPlanningTrips = displayedTrips.filter((t) => t.isOwner !== false && !t.finished && !isFinishedTrip(t));
  const plannedGroupTrips = displayedTrips.filter((t) => t.isOwner !== false && Boolean(t.finished) && !isFinishedTrip(t));
  const finishedGroupTrips = displayedTrips.filter((t) => t.isOwner !== false && isFinishedTrip(t));
  const invitedTrips = displayedTrips.filter((t) => t.isOwner === false);

  const plannedTrips = displayedTrips.filter(isPlannedTrip);
  const finishedTrips = displayedTrips.filter(isFinishedTrip);

  const createdTrips = displayedTrips.filter((t) => t.isOwner !== false);
  const sharedTrips = displayedTrips.filter((t) => t.isOwner === false);

  const createdPlannedTrips = createdTrips.filter(isPlannedTrip);
  const createdFinishedTrips = createdTrips.filter(isFinishedTrip);

  const sharedPlannedTrips = sharedTrips.filter(isPlannedTrip);
  const sharedFinishedTrips = sharedTrips.filter(isFinishedTrip);

  const totalCount = trips.length;
  const inPlanningCount = trips.filter((t) => t.isOwner !== false && !t.finished && !isFinishedTrip(t)).length;
  const plannedGroupCount = trips.filter((t) => t.isOwner !== false && Boolean(t.finished) && !isFinishedTrip(t)).length;
  const finishedGroupCount = trips.filter(isFinishedTrip).length;
  const invitedCount = trips.filter((t) => t.isOwner === false).length;

  const TABS: { id: SubFilter; label: string }[] = [
    { id: "all", label: `All Journeys (${totalCount})` },
    { id: "created", label: `In Planning (${inPlanningCount})` },
    { id: "planned", label: `Planned (${plannedGroupCount})` },
    { id: "finished", label: `Finished (${finishedGroupCount})` },
    { id: "shared", label: `Invited to (${invitedCount})` },
  ];

  return (
    <main className="wp-container wp-section">
      <InviteInbox onAccepted={() => setReloadKey((key) => key + 1)} />

      {/* The top of the page on a panel of its own: heading, search, new trip button, and tabs. */}
      <div className="wp-browse-top mb-8">
        <div className="mb-6 flex flex-col gap-4 md:flex-row md:items-end md:justify-between md:gap-8">
          <div className="min-w-0 grid gap-2">
            <span className="wp-eyebrow">{HEADINGS[subFilter].eyebrow}</span>
            <h1 className="wp-h2" aria-live="polite">{HEADINGS[subFilter].title}</h1>
          </div>
          <div className="w-full md:max-w-md md:shrink-0 flex items-center gap-3">
            <div className="flex-1">
              <Input
                type="search"
                aria-label="Search trips"
                placeholder="Search by trip name, destination, or style"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                adornment={
                  <svg className="wp-input-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                    strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="11" cy="11" r="7" />
                    <path d="m20 20-3.5-3.5" />
                  </svg>
                }
              />
            </div>
            <Button href={routes.createTrip} className="shrink-0">
              Plan a trip
            </Button>
          </div>
        </div>

        <div ref={tabStripRef} className="wp-segmented wp-segmented--scroll" role="tablist" aria-label="Which trips to show">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`trips-tab-${t.id}`}
              aria-selected={subFilter === t.id}
              aria-controls={`trips-panel-${t.id}`}
              className="wp-segment whitespace-nowrap"
              onClick={() => setSubFilter(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* Basic filtering by location, trip length, sort, and styles from Browse */}
        <div className="mt-6 border-t border-(--color-border-subtle) pt-6 space-y-3" role="group" aria-label="Filter your trips">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-56">
              <Dropdown
                label="Location"
                options={BROWSE_REGIONS}
                value={region}
                onChange={setRegion}
              />
            </div>
            <LengthFilter
              min={minDays}
              max={maxDays}
              onChange={(lo, hi) => {
                setMinDays(lo);
                setMaxDays(hi);
              }}
              className="min-w-[17rem] flex-1"
            />
            <div className="ml-auto flex items-end gap-3">
              <div className="w-56">
                <Dropdown
                  label="Sort by"
                  options={TRIP_SORTS}
                  value={sort}
                  onChange={(s) => setSort(s as TripSort)}
                />
              </div>
              <Button
                variant="secondary"
                size="sm"
                className={hasActiveFilters ? "" : "invisible"}
                aria-hidden={!hasActiveFilters}
                tabIndex={hasActiveFilters ? undefined : -1}
                disabled={!hasActiveFilters}
                onClick={clearFilters}
              >
                Clear filters
              </Button>
            </div>
          </div>
          {availableStyles.length > 0 && (
            <div className="wp-chip-scroller">
              <div className="flex flex-nowrap gap-2" role="group" aria-label="Trip styles">
                {availableStyles.map((style) => (
                  <button
                    key={style}
                    type="button"
                    className="wp-chip shrink-0 whitespace-nowrap"
                    aria-pressed={selectedStyles.includes(style)}
                    onClick={() =>
                      setSelectedStyles((prev) =>
                        prev.includes(style) ? prev.filter((s) => s !== style) : [...prev, style]
                      )
                    }
                  >
                    {styleLabel(style)}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* MY SAVED TRIPS */}
      <div>
        {loading && trips.length === 0 ? (
          <div className="wp-card-grid" aria-busy="true">
            {[1, 2, 3].map((n) => (
              <Card key={n}>
                <div className="wp-skeleton" style={{ height: "12.5rem", borderRadius: 0 }} />
                <Card.Body className="space-y-3">
                  <div className="wp-skeleton" style={{ height: "1.25rem", width: "66%" }} />
                  <div className="wp-skeleton" style={{ height: "1rem", width: "50%" }} />
                  <div className="wp-skeleton" style={{ height: "2.25rem", marginTop: "1.5rem" }} />
                </Card.Body>
              </Card>
            ))}
          </div>
        ) : trips.length === 0 ? (
          <div className="wp-state">
            <p className="wp-h4">No saved trips yet</p>
            <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
              Create your own custom route, or copy one of the curated or community trips on Browse Trips.
            </p>
            <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
              <Button href={routes.createTrip}>Plan your first trip →</Button>
              <Button variant="secondary" href={routes.browseTrips}>
                Browse trips
              </Button>
            </div>
          </div>
        ) : displayedTrips.length === 0 ? (
          <div className="wp-state">
            <p className="wp-h4">
              {searchQuery ? `No trips match "${searchQuery}"` : "No trips match the selected filters"}
            </p>
            <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
              Try adjusting your location, trip length, or search keywords.
            </p>
            <div className="mt-4 flex justify-center">
              <Button variant="secondary" size="sm" onClick={() => { setSearchQuery(""); clearFilters(); }}>
                Reset all filters
              </Button>
            </div>
          </div>
        ) : (() => {

          const renderTripCard = (trip: SavedTrip) => {
            const days = calculateDays(trip.departureDate, trip.returnDate);
            const isOwner = trip.isOwner !== false;
            const isFinished = isFinishedTrip(trip);
            const canEditTrip = Boolean(trip.canEdit && !isFinished);
            const tag = isOwner
              ? trip.style
                ? trip.style.toUpperCase()
                : trip.type === "road_trip"
                  ? "ROAD TRIP"
                  : "DESTINATION"
              : "SHARED TRIP";
            const price = trip.budget
              ? `$${Number(trip.budget).toLocaleString()}`
              : "$-";

            return (
              <Card
                key={trip.id}
                interactive
                role="link"
                tabIndex={0}
                aria-label={`Open ${trip.name}`}
                onClick={() => openTrip(trip)}
                onKeyDown={(e) => {
                  if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                    e.preventDefault();
                    openTrip(trip);
                  }
                }}
                onMouseEnter={() => handleMouseEnterTrip(trip)}
                onMouseLeave={() => handleMouseLeaveTrip(trip.id)}
                onTouchStart={() => prefetchTrip(trip)}
                className="flex flex-col cursor-pointer"
              >
                <Card.Image>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={trip.imageUrl || getDefaultTripPhoto(trip.destination, trip.style).url}
                    alt={trip.name}
                    loading="lazy"
                  />
                  {trip.imageCredit && <PhotoCredit credit={trip.imageCredit} url={trip.imageCreditUrl} />}
                  <div className="wp-card-badges">
                    <span className="wp-badge">{tag}</span>
                    {isFinished ? (
                      <span className="wp-badge">Ended</span>
                    ) : trip.finished ? (
                      <span className="wp-badge">Traveling</span>
                    ) : null}
                    {!isOwner && canEditTrip && <span className="wp-badge">Can Edit</span>}
                  </div>
                </Card.Image>

                <Card.Body className="flex flex-col flex-1">
                  <h3 className="min-w-0">
                    <EditableTripTitle
                      title={trip.name}
                      canEdit={canEditTrip}
                      onRename={(name) => handleRenameTrip(trip.id, name)}
                      editWith="external"
                      editing={canEditTrip && renamingTripId === trip.id}
                      onEditingChange={(on) => setRenamingTripId(on ? trip.id : null)}
                      textClassName="wp-h4"
                      inputClassName="wp-h4 w-full max-w-[16rem]"
                    />
                  </h3>
                  <div className="mt-1 flex items-center justify-between gap-3">
                    <span className="wp-h4">{price}</span>
                    <span className="flex shrink-0 items-center gap-1.5">
                      <span className="wp-meta">{days} days</span>
                      {canEditTrip && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            setPhotoTripId(trip.id);
                          }}
                          onKeyDown={(e) => e.stopPropagation()}
                          title="Change trip photo"
                          aria-label={`Change photo: ${trip.name}`}
                          className="wp-icon-button shrink-0"
                        >
                          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
                            <circle cx="12" cy="13" r="3.5" />
                          </svg>
                        </button>
                      )}
                      {canEditTrip && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            setRenamingTripId(trip.id);
                          }}
                          onKeyDown={(e) => e.stopPropagation()}
                          title="Rename trip"
                          aria-label={`Rename trip: ${trip.name}`}
                          className="wp-icon-button shrink-0"
                        >
                          <svg width="13" height="13" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                            <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                          </svg>
                        </button>
                      )}
                    </span>
                  </div>

                  {/* Owner attribution for shared trips: its line's room is kept even without a name, so View
                      itinerary sits in the same place on every shared trip's card. */}
                  {!isOwner && (
                    <p className="wp-caption mt-2 font-medium min-h-[1lh] truncate" style={{ color: "var(--color-accent)" }}>
                      {trip.ownerName ? `Created by @${trip.ownerName}` : ""}
                    </p>
                  )}

                  <div className="wp-meta mt-auto pt-6 flex items-center justify-start gap-1.5 min-w-0">
                    {pinIcon}
                    <span className="truncate">{trip.destination || "Flexible Route"}</span>
                  </div>

                  <div className="pt-3 flex items-center gap-2">
                    <Button
                      href={tripHref(trip)}
                      variant="secondary"
                      size="sm"
                      className="flex-1"
                      onMouseEnter={() => handleMouseEnterTrip(trip)}
                      onMouseLeave={() => handleMouseLeaveTrip(trip.id)}
                      onFocus={() => prefetchTrip(trip)}
                      onTouchStart={() => prefetchTrip(trip)}
                      onClick={(e: React.MouseEvent) => e.stopPropagation()}
                    >
                      {isFinished ? "View review & recap" : trip.finished ? "Open trip" : "View itinerary"}
                    </Button>
                    {/* Only owners get the delete button */}
                    {isOwner && (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          setTripToDelete({ id: trip.id, name: trip.name });
                        }}
                        title="Delete trip"
                        aria-label={`Delete ${trip.name}`}
                      >
                        {trashIcon}
                      </Button>
                    )}
                  </div>
                </Card.Body>
              </Card>
            );
          };

          return (
            <div className="space-y-8" id={`trips-panel-${subFilter}`}>
              {/* All Journeys View: Groupings ordered as in planning, planned, finished, invited to */}
              {subFilter === "all" && (
                <>
                  {/* Group 1: In Planning */}
                  <section className="space-y-4">
                    <div className="pb-2" style={{ borderBottom: "var(--border-hairline) solid var(--color-border)" }}>
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="wp-h3">In Planning ({inPlanningTrips.length})</h2>
                        <span className="wp-tag">Drafting</span>
                      </div>
                      <p className="wp-body-sm mt-1" style={{ color: "var(--color-text-secondary)" }}>
                        Trips currently being planned. Add destinations, customize activities, and build your route.
                      </p>
                    </div>

                    {inPlanningTrips.length === 0 ? (
                      <div className="wp-state">
                        <p className="wp-h4">{query ? `No trips in planning match "${searchQuery}"` : "No trips in planning right now"}</p>
                        <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                          {query ? "Try adjusting your search query or clearing your filters." : "Start planning a new journey or customize a route."}
                        </p>
                        {query ? (
                          <div className="mt-4 flex justify-center">
                            <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                          </div>
                        ) : (
                          <div className="mt-4 flex justify-center">
                            <Button href={routes.createTrip} size="sm">Plan a Trip →</Button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="wp-card-grid">{inPlanningTrips.map(renderTripCard)}</div>
                    )}
                  </section>

                  {/* Group 2: Planned */}
                  <section
                    className="space-y-4"
                    style={{ paddingTop: "var(--space-6)", borderTop: "var(--border-hairline) solid var(--color-border)" }}
                  >
                    <div className="pb-2" style={{ borderBottom: "var(--border-hairline) solid var(--color-border)" }}>
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="wp-h3">Planned ({plannedGroupTrips.length})</h2>
                        <span className="wp-tag">Ready &amp; Traveling</span>
                      </div>
                      <p className="wp-body-sm mt-1" style={{ color: "var(--color-text-secondary)" }}>
                        Completed itineraries ready for travel or currently underway with photo albums.
                      </p>
                    </div>

                    {plannedGroupTrips.length === 0 ? (
                      <div className="wp-state">
                        <p className="wp-h4">{query ? `No planned trips match "${searchQuery}"` : "No planned trips ready yet"}</p>
                        <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                          {query ? "Try adjusting your search query or clearing your filters." : "When you finish planning a trip, it will appear here ready for your adventure."}
                        </p>
                        {query && (
                          <div className="mt-4 flex justify-center">
                            <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="wp-card-grid">{plannedGroupTrips.map(renderTripCard)}</div>
                    )}
                  </section>

                  {/* Group 3: Finished */}
                  <section
                    className="space-y-4"
                    style={{ paddingTop: "var(--space-6)", borderTop: "var(--border-hairline) solid var(--color-border)" }}
                  >
                    <div className="pb-2" style={{ borderBottom: "var(--border-hairline) solid var(--color-border)" }}>
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="wp-h3">Finished ({finishedGroupTrips.length})</h2>
                        <span className="wp-tag">Wrapped Available</span>
                      </div>
                      <p className="wp-body-sm mt-1" style={{ color: "var(--color-text-secondary)" }}>
                        Completed journeys locked from edits. Revisit your travel story and view your Waypoint Wrapped recaps.
                      </p>
                    </div>

                    {finishedGroupTrips.length === 0 ? (
                      <div className="wp-state">
                        <p className="wp-h4">{query ? `No finished trips match "${searchQuery}"` : "No finished trips yet"}</p>
                        <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                          {query
                            ? "Try a different search term or clear the filter."
                            : "When a journey concludes, it will appear here sealed from edits with its memories and Waypoint Wrapped recap."}
                        </p>
                        {query && (
                          <div className="mt-4 flex justify-center">
                            <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="wp-card-grid">{finishedGroupTrips.map(renderTripCard)}</div>
                    )}
                  </section>

                  {/* Group 4: Invited to */}
                  <section
                    className="space-y-4"
                    style={{ paddingTop: "var(--space-6)", borderTop: "var(--border-hairline) solid var(--color-border)" }}
                  >
                    <div className="pb-2" style={{ borderBottom: "var(--border-hairline) solid var(--color-border)" }}>
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="wp-h3">Invited to ({invitedTrips.length})</h2>
                        <span className="wp-tag">Collaborator</span>
                      </div>
                      <p className="wp-body-sm mt-1" style={{ color: "var(--color-text-secondary)" }}>
                        Trips created by other travelers where you have been invited to collaborate and edit.
                      </p>
                    </div>

                    {invitedTrips.length === 0 ? (
                      <div className="wp-state">
                        <p className="wp-h4">{query ? `No invited trips match "${searchQuery}"` : "No shared trips yet"}</p>
                        <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                          {query
                            ? "Try a different search term or clear the filter."
                            : "When someone adds your username or email to their trip, it will appear in this panel."}
                        </p>
                        {query && (
                          <div className="mt-4 flex justify-center">
                            <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="wp-card-grid">{invitedTrips.map(renderTripCard)}</div>
                    )}
                  </section>
                </>
              )}

              {/* Panel Section: In Planning */}
              {subFilter === "created" && (
                <section className="space-y-4">
                  {inPlanningTrips.length === 0 ? (
                    <div className="wp-state">
                      <p className="wp-h4">{query ? `No trips in planning match "${searchQuery}"` : "No trips in planning right now"}</p>
                      <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                        {query ? "Try adjusting your search query or clearing your filters." : "Start planning a new journey or customize a route."}
                      </p>
                      {query ? (
                        <div className="mt-4 flex justify-center">
                          <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                        </div>
                      ) : (
                        <div className="mt-4 flex justify-center">
                          <Button href={routes.createTrip} size="sm">Plan a Trip →</Button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="wp-card-grid">{inPlanningTrips.map(renderTripCard)}</div>
                  )}
                </section>
              )}

              {/* Panel Section: Planned */}
              {subFilter === "planned" && (
                <section className="space-y-4">
                  {plannedGroupTrips.length === 0 ? (
                    <div className="wp-state">
                      <p className="wp-h4">{query ? `No planned trips match "${searchQuery}"` : "No planned trips ready yet"}</p>
                      <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                        {query ? "Try adjusting your search query or clearing your filters." : "When you finish planning a trip, it will appear here ready for your adventure."}
                      </p>
                      {query && (
                        <div className="mt-4 flex justify-center">
                          <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="wp-card-grid">{plannedGroupTrips.map(renderTripCard)}</div>
                  )}
                </section>
              )}

              {/* Panel Section: Finished */}
              {subFilter === "finished" && (
                <section className="space-y-4">
                  {finishedTrips.length === 0 ? (
                    <div className="wp-state">
                      <p className="wp-h4">{query ? `No finished trips match "${searchQuery}"` : "No finished trips yet"}</p>
                      <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                        {query
                          ? "Try a different search term or clear the filter."
                          : "When you finish planning or conclude a trip, it will appear here with its photo album and Trip Wrapped recap."}
                      </p>
                      {query && (
                        <div className="mt-4 flex justify-center">
                          <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="wp-card-grid">{finishedTrips.map(renderTripCard)}</div>
                  )}
                </section>
              )}

              {/* Panel Section: Invited to */}
              {subFilter === "shared" && (
                <section className="space-y-4">
                  {invitedTrips.length === 0 ? (
                    <div className="wp-state">
                      <p className="wp-h4">{query ? `No invited trips match "${searchQuery}"` : "No shared trips yet"}</p>
                      <p className="wp-body-sm mx-auto mt-1 max-w-sm" style={{ color: "var(--color-text-secondary)" }}>
                        {query
                          ? "Try a different search term or clear the filter."
                          : "When someone adds your username or email to their trip, it will appear in this panel."}
                      </p>
                      {query && (
                        <div className="mt-4 flex justify-center">
                          <Button variant="secondary" size="sm" onClick={() => setSearchQuery("")}>Clear search</Button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="wp-card-grid">{invitedTrips.map(renderTripCard)}</div>
                  )}
                </section>
              )}
            </div>
          );
        })()}
      </div>

      <Toast message={flashMessage} onClose={() => setFlashMessage(null)} />

      {/* Toast Notification */}
      {deleteNotification && (
        <div role="status" className="wp-toast fixed bottom-4 left-4 right-4 sm:left-auto sm:right-6 sm:bottom-6 z-50 wp-body-sm">
          {deleteNotification}
        </div>
      )}

      {/* Confirmation Modal */}
      {photoTrip && (
        <TripPhotoDialog
          open
          tripId={photoTrip.id}
          tripName={photoTrip.name}
          currentUrl={photoTrip.imageUrl || getDefaultTripPhoto(photoTrip.destination, photoTrip.style).url}
          onClose={() => setPhotoTripId(null)}
          onSaved={handlePhotoSaved}
        />
      )}
      <Modal
        open={tripToDelete !== null}
        onClose={() => setTripToDelete(null)}
        busy={isDeleting}
        closeOnBackdrop={false}
        title="Delete trip?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setTripToDelete(null)} disabled={isDeleting}>
              Cancel
            </Button>
            <Button variant="danger" onClick={handleConfirmDelete} loading={isDeleting}>
              Delete Trip
            </Button>
          </>
        }
      >
        <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)" }}>
          Are you sure you want to delete <strong style={{ color: "var(--color-text-primary)" }}>“{tripToDelete?.name}”</strong>? This action will remove the itinerary from your saved trips.
        </p>
      </Modal>
    </main>
  );
}
