"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ApiError, deleteTrip, listTrips, updateTripName, type TripResponse } from "@/lib/api";
import EditableTripTitle from "@/components/EditableTripTitle";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { lookupKnownAirportOrCityCoords } from "@/lib/cityCoords";
import { getNormalizedCoords } from "@/lib/mapCache";
import {
  forgetSharedTripWorkspace,
  prefetchTripWorkspace,
  readSharedTripWorkspace,
  renameSharedTripWorkspace,
} from "@/lib/tripPlanCache";
import { useAuth } from "@/context/AuthContext";
import UserMenu from "@/components/auth/UserMenu";
import { routes } from "@/lib/routes";

interface FeaturedTrip {
  id: string;
  name: string;
  tag: string;
  price: string;
  destination: string;
  duration: string;
  description: string;
  imageUrl: string;
}

const FEATURED_TRIPS: FeaturedTrip[] = [
  {
    id: "featured-amalfi",
    name: "Amalfi Coast Escape",
    tag: "COASTAL",
    price: "$3,840",
    destination: "Positano, Italy",
    duration: "9 days",
    description:
      "Cliffside villages, cerulean caves, and the scent of lemon groves — the definitive Mediterranean slow trip.",
    imageUrl:
      "https://images.unsplash.com/photo-1533105079780-92b9be482077?auto=format&fit=crop&w=800&q=80",
  },
  {
    id: "featured-kyoto",
    name: "Kyoto in Autumn",
    tag: "CULTURAL",
    price: "$4,200",
    destination: "Kyoto, Japan",
    duration: "12 days",
    description:
      "Temple gardens ablaze with maple red, silent ryokan mornings, and tea ceremony afternoons.",
    imageUrl:
      "https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?auto=format&fit=crop&w=800&q=80",
  },
  {
    id: "featured-patagonia",
    name: "Patagonia Trek",
    tag: "ADVENTURE",
    price: "$5,100",
    destination: "Torres del Paine, Chile",
    duration: "14 days",
    description:
      "Raw granite towers, turquoise lakes, and glaciers under the southern lights.",
    imageUrl:
      "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?auto=format&fit=crop&w=800&q=80",
  },
  {
    id: "featured-marrakech",
    name: "Marrakech & the Desert",
    tag: "DESERT",
    price: "$2,950",
    destination: "Morocco",
    duration: "10 days",
    description:
      "Medina souks, riad courtyards, and a night under the Sahara stars in a canvas camp.",
    imageUrl:
      "https://images.unsplash.com/photo-1539020140153-e479b8c22e70?auto=format&fit=crop&w=800&q=80",
  },
  {
    id: "featured-greek",
    name: "Greek Island Hop",
    tag: "ISLANDS",
    price: "$3,600",
    destination: "Santorini · Milos · Naxos",
    duration: "11 days",
    description:
      "Three islands, one ferry pass, and the kind of sunsets people frame on their walls.",
    imageUrl:
      "https://images.unsplash.com/photo-1570077188670-e3a8d69ac5ff?auto=format&fit=crop&w=800&q=80",
  },
  {
    id: "featured-norway",
    name: "Norwegian Fjords",
    tag: "SCENIC",
    price: "$4,750",
    destination: "Bergen, Norway",
    duration: "8 days",
    description:
      "Dramatic waterways carved by ice, midnight sun hikes, and cozy fishing village overnights.",
    imageUrl:
      "https://images.unsplash.com/photo-1531366936337-7c912a4589a7?auto=format&fit=crop&w=800&q=80",
  },
];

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
  const [trips, setTrips] = useState<SavedTrip[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [activeTab, setActiveTab] = useState<"featured" | "my_trips">("my_trips");
  const [subFilter, setSubFilter] = useState<"all" | "created" | "shared">("all");
  const [tripToDelete, setTripToDelete] = useState<{ id: string; name: string } | null>(null);
  const [isDeleting, setIsDeleting] = useState<boolean>(false);
  const [deleteNotification, setDeleteNotification] = useState<string | null>(null);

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

  function openTrip(tripId: string) {
    router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
  }

  /** Rename a trip from its card: shown at once, saved to the trip, put back (with the reason) if that fails. */
  async function handleRenameTrip(tripId: string, name: string) {
    const previous = trips.find((t) => t.id === tripId)?.name;
    const setName = (value: string) =>
      setTrips((current) => current.map((t) => (t.id === tripId ? { ...t, name: value } : t)));
    setName(name);
    try {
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

  const userId = firebaseUser?.uid;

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
        const remoteTrips = await listTrips();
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
          const firstLocWithImage = ws?.locations.find((l) => l.imageUrl);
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
        if (combined.length > 0) {
          setActiveTab("my_trips");
        }
      } catch (err) {
        console.warn("Could not fetch trips from Firestore, showing local drafts:", err);
        if (!cancelled && userLocalDrafts.length > 0) {
          setTrips(userLocalDrafts);
          setActiveTab("my_trips");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void fetchTrips();
    return () => {
      cancelled = true;
    };
  }, [authLoading, userId]);

  if (authLoading) {
    return (
      <div className="min-h-screen bg-[#FAF8F5] flex items-center justify-center p-6 select-none">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 rounded-full border-2 border-[#C6923B] border-t-transparent animate-spin" />
          <p className="text-sm font-medium text-stone-600">Verifying account access...</p>
        </div>
      </div>
    );
  }

  if (!firebaseUser) {
    return (
      <div className="min-h-screen bg-[#FAF8F5] flex items-center justify-center p-6 text-center select-none">
        <div className="max-w-md w-full rounded-2xl border border-stone-200 bg-white p-8 shadow-sm">
          <h2 className="font-serif text-2xl font-normal text-stone-900">Sign in to view your trips</h2>
          <p className="text-xs sm:text-sm text-stone-500 mt-2">
            You must be signed in to access and manage your itineraries.
          </p>
          <div className="mt-6 flex justify-center">
            <Link
              href="/login"
              className="px-5 py-2.5 rounded-xl bg-[#C6923B] hover:bg-[#B3802F] text-white text-sm font-medium transition-colors shadow-xs"
            >
              Sign In
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#FAF8F5] text-stone-900 antialiased font-sans selection:bg-[#C6923B]/20 selection:text-[#885d1e]">
      {/* Top Header */}
      <header className="border-b border-stone-200/60 bg-[#FAF8F5]/90 backdrop-blur-xs sticky top-0 z-30">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link
              href={routes.landing}
              className="font-serif text-2xl tracking-tight text-stone-900 font-normal hover:text-[#C6923B] transition-colors"
              title="Return to landing page"
            >
              Waypoint
            </Link>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/trips/create"
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#C6923B] hover:bg-[#B3802F] text-white font-medium text-xs sm:text-sm transition-all shadow-xs"
            >
              <span>+</span>
              <span>Plan a Trip</span>
            </Link>
            <UserMenu usernameClassName="text-xs sm:text-sm text-stone-600" buttonClassName="px-3 py-2 rounded-xl border border-stone-200 text-stone-700 hover:bg-stone-100 font-medium text-xs sm:text-sm transition-all" />
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
        {/* Navigation Tabs */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-8">
          <div>
            <h1 className="text-2xl sm:text-3xl font-serif font-normal text-stone-900 tracking-tight">
              {activeTab === "featured" ? "Curated Itineraries" : "Your Journeys"}
            </h1>
            <p className="mt-1 text-xs sm:text-sm text-stone-500">
              {activeTab === "featured"
                ? "Handcrafted itineraries designed for authentic travel pacing and discovery."
                : "Manage and revisit your custom itineraries."}
            </p>
          </div>

          <div className="inline-flex rounded-xl bg-stone-200/60 p-1 self-start sm:self-auto border border-stone-200">
            <button
              type="button"
              onClick={() => setActiveTab("featured")}
              className={`px-4 py-1.5 rounded-lg text-xs sm:text-sm font-medium transition-all ${
                activeTab === "featured"
                  ? "bg-white text-stone-900 shadow-2xs"
                  : "text-stone-500 hover:text-stone-900"
              }`}
            >
              Curated (6)
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("my_trips")}
              className={`px-4 py-1.5 rounded-lg text-xs sm:text-sm font-medium transition-all ${
                activeTab === "my_trips"
                  ? "bg-white text-stone-900 shadow-2xs"
                  : "text-stone-500 hover:text-stone-900"
              }`}
            >
              My Trips {trips.length > 0 && `(${trips.length})`}
            </button>
          </div>
        </div>

        {/* FEATURED ITINERARIES GRID */}
        {activeTab === "featured" && (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 sm:gap-7 animate-in fade-in duration-300">
            {FEATURED_TRIPS.map((trip) => (
              <div
                key={trip.id}
                className="bg-white rounded-2xl border border-[#EAE6DF] shadow-xs overflow-hidden flex flex-col hover:border-[#C6923B]/40 hover:shadow-md transition-all group"
              >
                {/* Image Banner */}
                <div className="relative h-52 sm:h-56 w-full overflow-hidden bg-stone-100">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={trip.imageUrl}
                    alt={trip.name}
                    loading="lazy"
                    className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500 ease-out"
                  />
                  <div className="absolute top-3.5 left-3.5">
                    <span className="px-2.5 py-1 rounded bg-[#FAF8F5]/90 backdrop-blur-xs border border-[#E8E2D2] text-[10px] font-bold tracking-widest uppercase text-[#A27228] shadow-2xs">
                      {trip.tag}
                    </span>
                  </div>
                </div>

                {/* Card Body */}
                <div className="p-5 sm:p-6 flex flex-col flex-1">
                  {/* Title & Price */}
                  <div className="flex items-baseline justify-between gap-3">
                    <h3 className="font-serif text-lg sm:text-xl font-normal text-stone-900 tracking-tight leading-snug">
                      {trip.name}
                    </h3>
                    <span className="font-serif text-base sm:text-lg font-medium text-[#C6923B] shrink-0">
                      {trip.price}
                    </span>
                  </div>

                  {/* Destination & Duration */}
                  <div className="flex items-center gap-1.5 text-xs text-stone-500 mt-2">
                    <span className="text-[11px]">📍</span>
                    <span className="truncate">{trip.destination}</span>
                    <span className="text-stone-300">·</span>
                    <span className="shrink-0">{trip.duration}</span>
                  </div>

                  {/* Description */}
                  <p className="text-xs sm:text-[13px] text-stone-500 mt-3.5 leading-relaxed line-clamp-2">
                    {trip.description}
                  </p>

                  {/* Action Button */}
                  <div className="mt-auto pt-6">
                    <Link
                      href={`/trips/create?template=${encodeURIComponent(trip.name)}`}
                      className="block w-full py-2.5 px-4 rounded-xl border border-stone-200 bg-white hover:bg-stone-50 text-xs sm:text-sm font-medium text-stone-700 transition-colors shadow-2xs text-center"
                    >
                      View itinerary
                    </Link>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* MY SAVED TRIPS TAB */}
        {activeTab === "my_trips" && (
          <div>
            {loading && trips.length === 0 ? (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 sm:gap-7">
                {[1, 2, 3].map((n) => (
                  <div
                    key={n}
                    className="bg-white rounded-2xl border border-stone-200 overflow-hidden shadow-xs animate-pulse flex flex-col"
                  >
                    <div className="h-52 bg-stone-200" />
                    <div className="p-6 space-y-3 flex-1">
                      <div className="h-5 bg-stone-200 rounded w-2/3" />
                      <div className="h-4 bg-stone-200 rounded w-1/2" />
                      <div className="h-3 bg-stone-200 rounded w-full pt-4" />
                      <div className="h-9 bg-stone-200 rounded mt-6" />
                    </div>
                  </div>
                ))}
              </div>
            ) : trips.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-stone-300 p-12 text-center bg-white/70">
                <p className="text-stone-700 font-medium text-base">No saved trips yet</p>
                <p className="text-xs sm:text-sm text-stone-400 mt-1 max-w-sm mx-auto">
                  Create your own custom route or customize one of our curated itineraries.
                </p>
                <div className="mt-6 flex items-center justify-center gap-3">
                  <Link
                    href="/trips/create"
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#C6923B] hover:bg-[#B3802F] text-white text-xs sm:text-sm font-medium transition-colors shadow-xs"
                  >
                    Plan your first trip →
                  </Link>
                  <button
                    type="button"
                    onClick={() => setActiveTab("featured")}
                    className="px-5 py-2.5 rounded-xl border border-stone-200 bg-white hover:bg-stone-50 text-xs sm:text-sm font-medium text-stone-700 transition-colors"
                  >
                    Browse curated
                  </button>
                </div>
              </div>
            ) : (() => {
              const createdTrips = trips.filter((t) => t.isOwner !== false);
              const sharedTrips = trips.filter((t) => t.isOwner === false);

              const renderTripCard = (trip: SavedTrip) => {
                const days = calculateDays(trip.departureDate, trip.returnDate);
                const isOwner = trip.isOwner !== false;
                const tag = isOwner
                  ? trip.style
                    ? trip.style.toUpperCase()
                    : trip.type === "road_trip"
                      ? "ROAD TRIP"
                      : "DESTINATION"
                  : "SHARED TRIP";
                const price = trip.budget
                  ? `$${Number(trip.budget).toLocaleString()}`
                  : "$—";

                return (
                  <div
                    key={trip.id}
                    role="link"
                    tabIndex={0}
                    aria-label={`Open ${trip.name}`}
                    onClick={() => openTrip(trip.id)}
                    onKeyDown={(e) => {
                      if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                        e.preventDefault();
                        openTrip(trip.id);
                      }
                    }}
                    onMouseEnter={() => void prefetchTripWorkspace(trip.id)}
                    onTouchStart={() => void prefetchTripWorkspace(trip.id)}
                    className="cursor-pointer bg-white rounded-2xl border border-[#EAE6DF] shadow-xs overflow-hidden flex flex-col hover:border-[#C6923B]/40 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#C6923B]/50 transition-all group"
                  >
                    {/* Image Banner */}
                    <div className="relative h-52 sm:h-56 w-full overflow-hidden bg-stone-100">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={trip.imageUrl || getDefaultTripPhoto(trip.destination, trip.style).url}
                        alt={trip.name}
                        loading="lazy"
                        className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500 ease-out"
                      />
                      {trip.imageCredit && (
                        <span className="absolute bottom-1.5 right-2 max-w-[80%] truncate bg-black/50 px-1.5 py-0.5 text-[9px] leading-tight text-white/95 rounded backdrop-blur-2xs z-10 pointer-events-auto shadow-2xs">
                          {trip.imageCreditUrl ? (
                            <a
                              href={trip.imageCreditUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:underline"
                            >
                              {trip.imageCredit}
                            </a>
                          ) : (
                            trip.imageCredit
                          )}
                        </span>
                      )}
                      <div className="absolute top-3.5 left-3.5 flex items-center gap-1.5 flex-wrap z-10 pointer-events-none">
                        <span
                          className={`px-2.5 py-1 rounded backdrop-blur-xs border text-[10px] font-bold tracking-widest uppercase shadow-2xs pointer-events-auto ${
                            isOwner
                              ? "bg-[#FAF8F5]/90 border-[#E8E2D2] text-[#A27228]"
                              : "bg-emerald-500/90 border-emerald-400 text-white"
                          }`}
                        >
                          {tag}
                        </span>
                        {!isOwner && (
                          <span className="px-2 py-0.5 rounded bg-white/90 text-emerald-800 border border-emerald-200 text-[9px] font-bold uppercase tracking-wider backdrop-blur-xs shadow-2xs pointer-events-auto">
                            Can Edit
                          </span>
                        )}
                      </div>

                      {/* Delete button: ONLY visible to the owner who created the trip */}
                      {isOwner && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            setTripToDelete({ id: trip.id, name: trip.name });
                          }}
                          aria-label={`Delete ${trip.name}`}
                          title="Delete trip"
                          className="absolute top-3.5 right-3.5 z-10 w-8 h-8 rounded-full bg-white/90 hover:bg-red-50 hover:text-red-600 text-stone-400 backdrop-blur-xs border border-stone-200/80 flex items-center justify-center transition-all shadow-2xs opacity-80 group-hover:opacity-100 pointer-events-auto"
                        >
                          <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              strokeWidth={1.8}
                              d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                            />
                          </svg>
                        </button>
                      )}
                    </div>

                    {/* Card Body */}
                    <div className="p-5 sm:p-6 flex flex-col flex-1">
                      {/* Title & Price */}
                      <div className="flex items-baseline justify-between gap-3">
                        <h3 className="min-w-0">
                          <EditableTripTitle
                            title={trip.name}
                            canEdit={Boolean(trip.canEdit)}
                            onRename={(name) => handleRenameTrip(trip.id, name)}
                            editWith="pencil"
                            textClassName="font-serif text-lg sm:text-xl font-normal text-stone-900 tracking-tight leading-snug"
                            inputClassName="w-full max-w-[16rem] font-serif text-lg sm:text-xl font-normal text-stone-900 leading-snug"
                          />
                        </h3>
                        <span className="font-serif text-base sm:text-lg font-medium text-[#C6923B] shrink-0">
                          {price}
                        </span>
                      </div>

                      {/* Destination & Duration */}
                      <div className="flex items-center gap-1.5 text-xs text-stone-500 mt-2">
                        <span className="text-[11px]">📍</span>
                        <span className="truncate">{trip.destination || "Flexible Route"}</span>
                        <span className="text-stone-300">·</span>
                        <span className="shrink-0">{days} days</span>
                      </div>

                      {/* Owner attribution for shared trips */}
                      {!isOwner && trip.ownerName && (
                        <p className="text-[11px] text-[#A27228] font-medium mt-2 flex items-center gap-1">
                          <span>👤</span>
                          <span>Created by @{trip.ownerName}</span>
                        </p>
                      )}

                      {/* Description */}
                      <p className="text-xs sm:text-[13px] text-stone-500 mt-3 leading-relaxed line-clamp-2">
                        {trip.type === "road_trip"
                          ? "Scenic road trip route with curated waypoints, detours, and driving pacing."
                          : "Personalized itinerary with curated daily activities, pacing, and accommodations."}
                      </p>

                      {/* Action Buttons */}
                      <div className="mt-auto pt-6 flex items-center gap-2">
                        <Link
                          href={`/trip-planning?id=${encodeURIComponent(trip.id)}`}
                          onMouseEnter={() => void prefetchTripWorkspace(trip.id)}
                          onFocus={() => void prefetchTripWorkspace(trip.id)}
                          onTouchStart={() => void prefetchTripWorkspace(trip.id)}
                          onClick={(e) => e.stopPropagation()}
                          className="flex-1 py-2.5 px-4 rounded-xl border border-stone-200 bg-white hover:bg-stone-50 text-xs sm:text-sm font-medium text-stone-700 transition-colors shadow-2xs text-center"
                        >
                          View itinerary
                        </Link>
                        {/* Only owners get the delete button */}
                        {isOwner && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setTripToDelete({ id: trip.id, name: trip.name });
                            }}
                            title="Delete trip"
                            aria-label={`Delete ${trip.name}`}
                            className="py-2.5 px-3 rounded-xl border border-stone-200 bg-white hover:bg-red-50 hover:border-red-200 hover:text-red-600 text-stone-400 transition-colors shadow-2xs shrink-0 flex items-center justify-center"
                          >
                            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                              <path
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                strokeWidth={1.8}
                                d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                              />
                            </svg>
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              };

              return (
                <div className="space-y-8 animate-in fade-in duration-300">
                  {/* Sub-navigation Filters */}
                  <div className="flex items-center gap-2 border-b border-stone-200 pb-4 overflow-x-auto">
                    <button
                      type="button"
                      onClick={() => setSubFilter("all")}
                      className={`px-3.5 py-1.5 rounded-xl text-xs sm:text-sm font-medium transition-all cursor-pointer whitespace-nowrap ${
                        subFilter === "all"
                          ? "bg-[#C6923B] text-white shadow-2xs"
                          : "bg-stone-100 text-stone-600 hover:bg-stone-200/70"
                      }`}
                    >
                      All Journeys ({trips.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setSubFilter("created")}
                      className={`px-3.5 py-1.5 rounded-xl text-xs sm:text-sm font-medium transition-all cursor-pointer whitespace-nowrap ${
                        subFilter === "created"
                          ? "bg-[#C6923B] text-white shadow-2xs"
                          : "bg-stone-100 text-stone-600 hover:bg-stone-200/70"
                      }`}
                    >
                      Created by You ({createdTrips.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setSubFilter("shared")}
                      className={`px-3.5 py-1.5 rounded-xl text-xs sm:text-sm font-medium transition-all cursor-pointer whitespace-nowrap flex items-center gap-1.5 ${
                        subFilter === "shared"
                          ? "bg-[#C6923B] text-white shadow-2xs"
                          : "bg-stone-100 text-stone-600 hover:bg-stone-200/70"
                      }`}
                    >
                      <span>Trips You&apos;re Added To</span>
                      <span
                        className={`px-1.5 py-0.5 rounded-md text-[10px] font-bold ${
                          subFilter === "shared"
                            ? "bg-white/20 text-white"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {sharedTrips.length}
                      </span>
                    </button>
                  </div>

                  {/* Panel Section: Created by You */}
                  {(subFilter === "all" || subFilter === "created") && (
                    <div className="space-y-4">
                      {subFilter === "all" && (
                        <div className="flex items-baseline justify-between border-b border-stone-200/60 pb-2">
                          <div>
                            <h2 className="text-lg sm:text-xl font-serif text-stone-900 font-normal">
                              Trips Created by You ({createdTrips.length})
                            </h2>
                            <p className="text-xs text-stone-500 mt-0.5">
                              Itineraries you own and manage. You can edit, share, or delete these trips.
                            </p>
                          </div>
                        </div>
                      )}

                      {createdTrips.length === 0 ? (
                        <div className="rounded-2xl border border-dashed border-stone-200 p-8 text-center bg-white/60">
                          <p className="text-stone-700 font-medium text-sm">No trips created by you yet</p>
                          <Link
                            href="/trips/create"
                            className="inline-block mt-3 px-4 py-2 rounded-xl bg-[#C6923B] text-white text-xs font-medium hover:bg-[#B3802F] transition-colors"
                          >
                            Plan a Trip →
                          </Link>
                        </div>
                      ) : (
                        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 sm:gap-7">
                          {createdTrips.map(renderTripCard)}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Panel Section: Trips You're Added To (Shared With You) */}
                  {(subFilter === "all" || subFilter === "shared") && (
                    <div className={`space-y-4 ${subFilter === "all" && createdTrips.length > 0 ? "pt-6 border-t border-stone-200" : ""}`}>
                      <div className="flex items-baseline justify-between border-b border-stone-200/60 pb-2">
                        <div>
                          <div className="flex items-center gap-2">
                            <h2 className="text-lg sm:text-xl font-serif text-stone-900 font-normal">
                              Trips You&apos;re Added To ({sharedTrips.length})
                            </h2>
                            <span className="px-2 py-0.5 rounded-md text-[10px] font-bold uppercase tracking-wider bg-emerald-500/10 text-emerald-800 border border-emerald-500/20">
                              Collaborator
                            </span>
                          </div>
                          <p className="text-xs text-stone-500 mt-0.5">
                            Trips created by other travelers where you have been invited to collaborate and edit.
                          </p>
                        </div>
                      </div>

                      {sharedTrips.length === 0 ? (
                        <div className="rounded-2xl border border-dashed border-stone-200 p-8 text-center bg-white/60">
                          <div className="w-10 h-10 rounded-full bg-emerald-50 text-emerald-700 flex items-center justify-center text-lg mx-auto mb-2">
                            👥
                          </div>
                          <p className="text-stone-700 font-medium text-sm">No shared trips yet</p>
                          <p className="text-xs text-stone-400 mt-1 max-w-sm mx-auto">
                            When someone adds your username or email to their trip, it will appear in this panel.
                          </p>
                        </div>
                      ) : (
                        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 sm:gap-7">
                          {sharedTrips.map(renderTripCard)}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}
          </div>
        )}
      </main>

      {/* Toast Notification */}
      {deleteNotification && (
        <div className="fixed bottom-6 right-6 z-50 bg-stone-900 text-white text-xs sm:text-sm px-4 py-3 rounded-xl shadow-lg border border-stone-800 flex items-center gap-2.5 animate-in fade-in slide-in-from-bottom-2">
          <span>🗑️</span>
          <span>{deleteNotification}</span>
        </div>
      )}

      {/* Confirmation Modal */}
      {tripToDelete && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in">
          <div className="bg-white rounded-2xl border border-stone-200 p-6 sm:p-7 max-w-md w-full shadow-xl animate-in zoom-in-95">
            <div className="w-10 h-10 rounded-full bg-red-50 text-red-600 flex items-center justify-center mb-4">
              <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                />
              </svg>
            </div>
            <h3 className="font-serif text-xl font-normal text-stone-900 tracking-tight">
              Delete trip?
            </h3>
            <p className="text-xs sm:text-sm text-stone-500 mt-2 leading-relaxed">
              Are you sure you want to delete <span className="font-medium text-stone-800">“{tripToDelete.name}”</span>? This action will remove the itinerary from your saved trips.
            </p>

            <div className="mt-6 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setTripToDelete(null)}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl border border-stone-200 bg-white hover:bg-stone-50 text-xs sm:text-sm font-medium text-stone-700 transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDelete}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs sm:text-sm font-medium transition-colors shadow-xs flex items-center gap-1.5"
              >
                {isDeleting ? "Deleting..." : "Delete Trip"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
