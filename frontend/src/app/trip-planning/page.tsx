"use client";

import React, { useState, useEffect, useRef, Suspense, type DragEvent, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  TRIP_CONFLICT_MESSAGE,
  isTripConflict,
  onTripConflict,
  generateAndGetPlan,
  getTripRoute,
  getTripWorkspace,
  cancelPlacePhotoLookups,
  prefetchPlacePhotos,
  setPhotoTrip,
  savePlanDays,
  shareTripLocation,
  stopSharingTripLocation,
  toStoredMustVisit,
  updateTripBudget,
  updateTripDates,
  updateTripName,
  updateTripMustVisit,
  updateTripExcludedLocations,
  type MustVisitPlace,
  type MustVisitTripContext,
  type BudgetSummary,
  type PlanDay,
  type PlanDayEdit,
  type TripPlanResponse,
  type TripRouteResult,
  type TripResponse,
  type TripType,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import { Button, Modal, Toast } from "@/components/ui";
import TripMembersPanel from "@/components/planning/TripMembersPanel";
import {
  forgetSharedTripWorkspace,
  readSharedTripWorkspace,
  readSharedTripWorkspaceAsync,
  saveSharedTripWorkspace,
  workspaceFromPlan,
  type SharedTripWorkspaceData,
} from "@/lib/tripPlanCache";
import {
  adaptPlanToTripLocations,
  buildRecommenderStops,
  convertDetourToKm,
  rankSwapSuggestions,
  type PlanDaySummary,
} from "@/lib/tripAdapter";
import {
  formatIsoDateDisplay,
  insertVisit,
  isPlanned,
  milesLabel,
  nearestDay,
  nearestVisits,
  planDays,
  removeVisit,
  replaceVisit,
  resolveIsoDateForDay,
  retimeVisit,
  suggestionFromVisit,
  suggestionsForSlot,
  toMinutes,
  toPlanEdit,
  validateActivityDateInTrip,
  validateModifiedLocations,
  visitFromSuggestion,
  visitsOn,
} from "@/lib/itineraryEdits";
import InsertStopPicker from "@/components/itinerary/InsertStopPicker";
import TimeRangeEditor from "@/components/itinerary/TimeRangeEditor";
import { MustVisitPicker } from "@/components/MustVisitPicker";
import { LocationMultiPicker, type VerifiedPlace } from "@/components/LocationPicker";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";
import { DayWeatherTile, ActivityWeatherTile } from "@/components/WeatherTile";
import PlaceImage from "@/components/PlaceImage";
import PlaceFacts from "@/components/PlaceFacts";
import BudgetTracker, { CostBadge } from "@/components/itinerary/BudgetTracker";
import { getNormalizedCoords } from "@/lib/mapCache";
import { exportDataFromTrip, exportTrip } from "@/lib/tripExport";
import { useLocationSharing } from "@/lib/useLocationSharing";
import { useTripLocations } from "@/lib/useTripLocations";
import {
  formatTimeWindow,
  formatShortAddress,
  groupLocationsByDayAndTime,
  PlanningHeader,
  ShareTripModal,
  DayNavigationRow,
  PlanningMapArea,
  getTodayDateString,
  getTripDayCount,
  validateTripDateRange,
  persistTripDatesToStorage,
  readPersistedTripDates,
  type PlaceGeometry,
  type GooglePlacesGeometry,
  type PlaceInfo,
  type SwapSuggestion,
  type TripLocation,
  type DayGroupedLocations,
  type DayNavItem,
  type TripMapRenderProps,
  type TripPlanningPageProps,
} from "@/components/planning";
import { AssistantPanel, AssistantPlaceCard } from "@/components/assistant";
import { prefetchConversations } from "@/lib/assistantCache";
import { setFlashMessage } from "@/lib/flashMessage";
import { useLiveTrip } from "@/lib/useLiveTrip";
import { usePresence } from "@/lib/usePresence";

export type {
  PlaceGeometry,
  GooglePlacesGeometry,
  PlaceInfo,
  SwapSuggestion,
  TripLocation,
  DayGroupedLocations,
  TripMapRenderProps,
  TripPlanningPageProps,
};

/** Fades the route strip's ends out where more stops are scrolled out of sight that way. */
function crumbMask(edges: { left: boolean; right: boolean }): React.CSSProperties {
  if (!edges.left && !edges.right) return {};
  const mask = `linear-gradient(to right, ${edges.left ? "transparent, black 2.5rem" : "black"}, ${
    edges.right ? "black calc(100% - 2.5rem), transparent" : "black"
  })`;
  return { maskImage: mask, WebkitMaskImage: mask };
}

/** Suggestions whose photos load with the plan; the rest load as their cards are scrolled to. */
const PREFETCHED_SUGGESTIONS = 24;

function addDaysIso(baseIso: string, offsetDays: number): string {
  const d = new Date(`${baseIso.slice(0, 10)}T12:00:00Z`);
  if (isNaN(d.getTime())) return baseIso;
  d.setUTCDate(d.getUTCDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

function formatDayDateLabel(isoDate: string): string {
  const d = new Date(`${isoDate.slice(0, 10)}T12:00:00`);
  if (isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

function adjustLocalPlanForDates(
  startDate: string,
  endDate: string,
  prevDays: PlanDaySummary[],
  prevLocations: TripLocation[]
): { days: PlanDaySummary[]; locations: TripLocation[] } {
  const dayCount = getTripDayCount(startDate, endDate) ?? Math.max(1, prevDays.length);
  const existingDays = planDays(prevDays, prevLocations);

  const nextDays: PlanDaySummary[] = Array.from({ length: dayCount }, (_, idx) => {
    const dayNumber = idx + 1;
    const isoDate = addDaysIso(startDate, idx);
    const formattedDate = formatDayDateLabel(isoDate);
    const existing = existingDays.find((d) => d.dayNumber === dayNumber);
    const fallbackWeather =
      existing?.dayWeather ?? existingDays[existingDays.length - 1]?.dayWeather ?? null;
    return {
      dayNumber,
      planDate: isoDate,
      dayTitle: existing?.dayTitle || `Day ${dayNumber}`,
      dayDate: formattedDate,
      dayWeather: fallbackWeather,
    };
  });

  const dayMap = new Map(nextDays.map((d) => [d.dayNumber, d]));
  const nextLocations = prevLocations.map((loc) => {
    const clampedDayNum = Math.max(1, Math.min(dayCount, loc.dayNumber ?? 1));
    const targetDay = dayMap.get(clampedDayNum);
    return {
      ...loc,
      dayNumber: clampedDayNum,
      planDate: targetDay?.planDate ?? loc.planDate,
      dayDate: targetDay?.dayDate ?? loc.dayDate,
      dayTitle: targetDay?.dayTitle ?? loc.dayTitle,
    };
  });

  return { days: nextDays, locations: nextLocations };
}

/** The trip is gone, or the signed-in user isn't on it (and it isn't public): show "no access", not the raw error. */
function isAccessDenied(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  if (err.status === 404) return err.code === "TRIP_NOT_FOUND";
  return err.status === 403 && (err.code === "not_a_member" || err.code === "TRIP_ACCESS_DENIED");
}

function TripPlanningContent({
  locations: incomingLocations,
  isLoading = false,
  error = null,
  tripTitle = "Trip Itinerary",
  saveStatus = "Saved to cloud",
  tempUnit: incomingTempUnit,
  onTempUnitChange: incomingOnTempUnitChange,
  onBack,
  onRetryLocations,
  onEditLocation,
  onShare,
  onViewCalendar,
  onLocationsChange,
  loadSuggestions,
  onSwapLocation,
  additionalSuggestions: incomingAdditionalSuggestions,
  onAddSuggestedStop,
  renderMap,
  tripType: incomingTripType = "road_trip",
}: TripPlanningPageProps = {}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser, profile } = useAuth();

  // Temperature unit preference (Fahrenheit / Celsius)
  const [internalTempUnit, setInternalTempUnit] = useState<"F" | "C">(() => {
    if (incomingTempUnit) return incomingTempUnit;
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("waypoint_temp_unit");
      if (saved === "C" || saved === "F") return saved;
    }
    return profile?.preferences?.temperatureUnit ?? "F";
  });
  const activeTempUnit = incomingTempUnit ?? internalTempUnit;

  useEffect(() => {
    if (!incomingTempUnit && profile?.preferences?.temperatureUnit) {
      setInternalTempUnit(profile.preferences.temperatureUnit);
    }
  }, [incomingTempUnit, profile?.preferences?.temperatureUnit]);

  const handleTempUnitChange = (unit: "F" | "C") => {
    setInternalTempUnit(unit);
    if (typeof window !== "undefined") {
      localStorage.setItem("waypoint_temp_unit", unit);
    }
    incomingOnTempUnitChange?.(unit);
  };

  const initialCachedWorkspace = React.useMemo(
    () => readSharedTripWorkspace(tripId),
    [tripId]
  );

  // Real itinerary locations and suggested stops; hydrated from shared workspace cache when available
  const [locations, setLocations] = useState<TripLocation[]>(
    () => incomingLocations ?? initialCachedWorkspace?.locations ?? []
  );
  const [additionalStops, setAdditionalStops] = useState<SwapSuggestion[]>(
    () => incomingAdditionalSuggestions ?? initialCachedWorkspace?.additionalStops ?? []
  );
  const [currentTripTitle, setCurrentTripTitle] = useState<string>(
    () =>
      tripTitle ??
      initialCachedWorkspace?.tripTitle ??
      initialCachedWorkspace?.trip?.name ??
      "Trip Itinerary"
  );
  const [tripType, setTripType] = useState<string>(
    () =>
      incomingTripType ??
      initialCachedWorkspace?.tripType ??
      initialCachedWorkspace?.trip?.tripType ??
      "road_trip"
  );
  const [currentSaveStatus, setCurrentSaveStatus] = useState<string>(
    saveStatus ?? "Saved to cloud"
  );
  // Skip loading state if the trip plan is already in the shared workspace cache
  const [pageLoading, setPageLoading] = useState<boolean>(() =>
    Boolean(
      tripId &&
        !(
          initialCachedWorkspace &&
          (initialCachedWorkspace.locations.length > 0 ||
            initialCachedWorkspace.days.length > 0)
        )
    )
  );
  const [pageError, setPageError] = useState<string | null>(null);

  const [isAddStopsOpen, setIsAddStopsOpen] = useState(false);
  const [selectedStyleFilter, setSelectedStyleFilter] = useState("all");
  const [selectedLocationFilter, setSelectedLocationFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetails, setShowDetails] = useState(false);
  const [suggestions, setSuggestions] = useState<SwapSuggestion[]>([]);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null);
  const [swappingId, setSwappingId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  // The plan's days, kept even when every visit is removed from one, so it can be filled again.
  const [planDaysState, setPlanDays] = useState<PlanDaySummary[]>(
    () => initialCachedWorkspace?.days ?? []
  );
  const [rawPlanDays, setRawPlanDays] = useState<PlanDay[]>(
    () => initialCachedWorkspace?.rawPlanDays ?? []
  );
  // Editing the itinerary: where a place is being added, whose times are being changed, and what's being dragged.
  const [insertAt, setInsertAt] = useState<{ dayNumber: number; index: number } | null>(null);
  const [editingTimeId, setEditingTimeId] = useState<string | null>(null);
  const [editingFocusField, setEditingFocusField] = useState<"date" | "time">("time");
  const [dragging, setDragging] = useState<{ kind: "visit" | "suggestion"; id: string } | null>(null);
  const [dropAt, setDropAt] = useState<{ dayNumber: number; index: number } | null>(null);
  // A suggested stop waiting for the traveler to pick where it goes (from the suggested stops panel).
  const [placing, setPlacing] = useState<SwapSuggestion | null>(null);
  // The suggested stops panel: what's typed in its search, and the stop open in it for a closer look.
  const [stopQuery, setStopQuery] = useState("");
  const [viewingStopId, setViewingStopId] = useState<string | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  // A place the assistant linked to, shown up close beside the chat.
  const [assistantPlaceId, setAssistantPlaceId] = useState<string | null>(null);
  const saveTimer = useRef<number | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const saveChain = useRef<Promise<void>>(Promise.resolve());
  const pendingSave = useRef<PlanDayEdit[] | null>(null);
  // The route strip over the map: which of its ends have more stops scrolled out of sight.
  const crumbRef = useRef<HTMLDivElement | null>(null);
  const [crumbEdges, setCrumbEdges] = useState({ left: false, right: false });
  const updateCrumbEdges = React.useCallback(() => {
    const strip = crumbRef.current;
    if (!strip) return;
    const left = strip.scrollLeft > 2;
    const right = strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 2;
    setCrumbEdges((prev) => (prev.left === left && prev.right === right ? prev : { left, right }));
  }, []);
  // Whether the traveler has rearranged the generated plan: re-planning would replace that.
  const [editedByHand, setEditedByHand] = useState(false);

  // Look up the photos of the plan's visits and the top suggestions as soon as they arrive, so those cards paint at
  // once; every other card looks its photo up when scrolled to. Leaving the page drops whatever is still queued.
  useEffect(() => {
    prefetchPlacePhotos(
      [...locations, ...suggestions, ...additionalStops.slice(0, PREFETCHED_SUGGESTIONS)].map((place) => {
        const coords = getNormalizedCoords(place);
        return {
          name: place.name,
          lat: coords?.lat,
          lng: coords?.lng,
          imageUrl: place.imageUrl,
          placeId: place.placeId,
          photoChecked: place.photoChecked,
        };
      })
    );
  }, [locations, additionalStops, suggestions]);
  useEffect(() => {
    setPhotoTrip(tripId);
    return () => {
      cancelPlacePhotoLookups();
      setPhotoTrip(null);
    };
  }, [tripId]);

  // While something is dragged, scroll the itinerary when the pointer nears (or passes) its top or bottom edge,
  // faster the closer it gets, so a stop can be carried to any day, not just the ones on screen.
  const isDragging = dragging != null;
  useEffect(() => {
    if (!isDragging) return;
    const EDGE_PX = 90;
    const MAX_SPEED_PX = 22; // per frame
    let speed = 0;
    let frame = 0;

    const onDragOver = (event: globalThis.DragEvent) => {
      const list = listRef.current;
      if (!list) return;
      const box = list.getBoundingClientRect();
      const y = event.clientY;
      const fromTop = y - box.top;
      const fromBottom = box.bottom - y;
      if (fromTop < EDGE_PX) speed = -MAX_SPEED_PX * Math.min(1, (EDGE_PX - fromTop) / EDGE_PX);
      else if (fromBottom < EDGE_PX) speed = MAX_SPEED_PX * Math.min(1, (EDGE_PX - fromBottom) / EDGE_PX);
      else speed = 0;
    };
    const step = () => {
      if (speed !== 0 && listRef.current) listRef.current.scrollTop += speed;
      frame = window.requestAnimationFrame(step);
    };
    const stop = () => {
      speed = 0;
    };

    window.addEventListener("dragover", onDragOver, true);
    window.addEventListener("drop", stop, true);
    window.addEventListener("dragend", stop, true);
    frame = window.requestAnimationFrame(step);
    return () => {
      window.removeEventListener("dragover", onDragOver, true);
      window.removeEventListener("drop", stop, true);
      window.removeEventListener("dragend", stop, true);
      window.cancelAnimationFrame(frame);
    };
  }, [isDragging]);

  const [routeData, setRouteData] = useState<TripRouteResult | null>(
    () => initialCachedWorkspace?.routeData ?? null
  );
  // What the generated plan costs against the trip's budget; the tracker adds up edits on top of it.
  const [planBudget, setPlanBudget] = useState<BudgetSummary | null>(
    () => initialCachedWorkspace?.planBudget ?? null
  );
  const [loadedTrip, setLoadedTrip] = useState<TripResponse | null>(() => {
    if (initialCachedWorkspace?.trip) return initialCachedWorkspace.trip;
    if (typeof window === "undefined" || !tripId) return null;
    try {
      const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
      if (Array.isArray(stored)) {
        interface StoredTripDraft {
          id?: string;
          name?: string;
          type?: string;
          departureDate?: string;
          returnDate?: string;
          isRoundTrip?: boolean;
          destination?: string;
          additionalStops?: string[];
          stopsAlongWay?: string[];
          startingCity?: string;
          primaryDestination?: string;
          preferredAirline?: string;
          dailyDrivingDistance?: string | number;
          excludedLocations?: VerifiedPlace[];
          excludedStyles?: string[];
          suggestHotels?: boolean;
          suggestTransport?: boolean;
          pacing?: string;
          styles?: string[];
          createdAt?: string;
        }
        const found = stored.find(
          (item: unknown): item is StoredTripDraft =>
            typeof item === "object" && item !== null && (item as StoredTripDraft).id === tripId
        );
        if (found) {
          return {
            id: found.id || "draft",
            name: found.name || "My Trip",
            tripType: (found.type === "destination" ? "destination" : "road_trip") as TripType,
            startDate: found.departureDate || "",
            endDate: found.returnDate || "",
            isRoundTrip: found.isRoundTrip || false,
            visibility: "private",
            destinationSummary: found.destination || "",
            additionalStops: found.additionalStops || [],
            stopsAlongWay: found.stopsAlongWay || [],
            startingCity: found.startingCity,
            primaryDestination: found.primaryDestination,
            preferences: {
              preferredAirline: found.preferredAirline ?? profile?.preferences?.preferredAirline,
              dailyDrivingDistance: found.dailyDrivingDistance != null ? Number(found.dailyDrivingDistance) : undefined,
              excludedLocations: found.excludedLocations ?? profile?.preferences?.excludedLocations,
              excludedStyles: found.excludedStyles ?? profile?.preferences?.excludedStyles,
              suggestHotels: found.suggestHotels ?? profile?.preferences?.suggestHotels,
              suggestTransport: found.suggestTransport ?? profile?.preferences?.suggestTransport,
              pacing: (found.pacing as any) ?? profile?.preferences?.pacing,
              styles: found.styles ?? profile?.preferences?.styles,
            },
            tripMembers: {},
            createdAt: found.createdAt || new Date().toISOString(),
            updatedAt: new Date().toISOString(),
            shareLink: null,
            packingList: [],
          };
        }
      }
    } catch {
      // ignore storage errors
    }
    return null;
  });

  const activeLoading = isLoading || pageLoading;
  const activeError = error || pageError;

  // Must-visit places (story 19): editable by the trip's owner and editors, replanned on every change.
  const [isShareModalOpen, setIsShareModalOpen] = useState(false);
  const [isMembersOpen, setIsMembersOpen] = useState(false);
  const [accessDenied, setAccessDenied] = useState(false);
  const [isMustVisitOpen, setIsMustVisitOpen] = useState(false);
  // A search handed over from the suggestions panel when it had no match (story 15).
  const [mustVisitQuery, setMustVisitQuery] = useState<string | null>(null);
  const [mustVisitSaving, setMustVisitSaving] = useState(false);
  const [mustVisitError, setMustVisitError] = useState<string | null>(null);

  // Excluded locations (places/cities to not suggest)
  const [isExcludedOpen, setIsExcludedOpen] = useState(false);
  const [excludedSaving, setExcludedSaving] = useState(false);
  const [excludedError, setExcludedError] = useState<string | null>(null);
  const [excludedLocations, setExcludedLocations] = useState<VerifiedPlace[]>(() => {
    const trip = initialCachedWorkspace?.trip;
    const tripExcluded = (trip?.preferences?.excludedLocations ?? trip?.excludedLocations ?? []) as VerifiedPlace[];
    if (tripExcluded.length > 0) return tripExcluded;
    return (profile?.preferences?.excludedLocations ?? []) as VerifiedPlace[];
  });

  useEffect(() => {
    if (loadedTrip?.preferences?.excludedLocations && loadedTrip.preferences.excludedLocations.length > 0) {
      setExcludedLocations(
        loadedTrip.preferences.excludedLocations as VerifiedPlace[]
      );
    } else if (loadedTrip?.excludedLocations && loadedTrip.excludedLocations.length > 0) {
      setExcludedLocations(
        loadedTrip.excludedLocations as VerifiedPlace[]
      );
    } else if (profile?.preferences?.excludedLocations && profile.preferences.excludedLocations.length > 0) {
      setExcludedLocations((prev) => (prev.length === 0 ? ((profile?.preferences?.excludedLocations ?? []) as VerifiedPlace[]) : prev));
    }
  }, [loadedTrip, profile]);


  const savedMustVisit = loadedTrip?.mustVisit ?? [];
  const myRole = firebaseUser ? loadedTrip?.tripMembers?.[firebaseUser.uid]?.role : undefined;

  // The trip assistant's past conversations, fetched alongside the trip (not after it) so the chat opens with them
  // listed. Non-members get a 403 here, which is ignored: they never see the assistant.
  const signedInUid = firebaseUser?.uid;
  useEffect(() => {
    if (tripId && signedInUid) prefetchConversations(tripId);
  }, [tripId, signedInUid]);
  const canEditMustVisit = Boolean(tripId && (myRole === "owner" || myRole === "editor"));
  /**
   * Viewers of a saved trip (and visitors to a public one) can't change it: the backend refuses, so an edit shown
   * here would only last until the page reloads. Every edit that updates the page before saving checks this first.
   */
  function refuseViewOnlyEdit(): boolean {
    if (!tripId || canEditMustVisit) return false;
    showEditError("You can view this trip, but only its owner and editors can change it.");
    return true;
  }
  // Live location sharing (story 38), for any member of a saved trip. Only turning the toggle off deletes the
  // stored position; otherwise members keep seeing the last one sent, with when it was sent.
  const locationSharing = useLocationSharing({
    minIntervalMs: 15_000,
    onPosition: (pos) => {
      if (!tripId) return;
      shareTripLocation(tripId, { latitude: pos.lat, longitude: pos.lng, accuracy: pos.accuracy }).catch((err) => {
        // No longer a member, or the trip is gone: stop. Anything else, the next fix tries again.
        if (err instanceof ApiError && (err.status === 403 || err.status === 404)) locationSharing.reset();
      });
    },
    onTurnOff: () => {
      if (tripId) stopSharingTripLocation(tripId).catch(() => {});
    },
  });
  // Everyone else sharing their location in this trip (story 39). Members only; your own position is the
  // "you are here" dot instead.
  const sharedLocations = useTripLocations(tripId, Boolean(tripId && myRole));
  const otherMemberLocations = React.useMemo(
    () => sharedLocations.filter((loc) => loc.userId !== firebaseUser?.uid),
    [sharedLocations, firebaseUser?.uid],
  );
  // Sharing left on last visit (the tab closed while sharing) picks up again, so the switch matches what
  // members see. Once per trip load: turning it off doesn't update loadedTrip, and mustn't restart it.
  const resumedSharingForTrip = useRef<string | null>(null);
  const sharingSaved = Boolean(firebaseUser && loadedTrip?.tripMembers?.[firebaseUser.uid]?.sharingLocation);
  const { turnOn: resumeSharing } = locationSharing;
  useEffect(() => {
    // Wait for the real trip: a cached placeholder has no members yet.
    if (!tripId || !myRole || resumedSharingForTrip.current === tripId) return;
    resumedSharingForTrip.current = tripId;
    if (sharingSaved) resumeSharing();
  }, [tripId, myRole, sharingSaved, resumeSharing]);
  const mustVisitContext = React.useMemo<MustVisitTripContext | null>(() => {
    if (!loadedTrip || !loadedTrip.tripMembers || Object.keys(loadedTrip.tripMembers).length === 0) return null;
    const roundTrip = loadedTrip.roundTrip ?? loadedTrip.isRoundTrip ?? false;
    return {
      tripType: loadedTrip.tripType,
      roundTrip: loadedTrip.tripType === "road_trip" ? roundTrip : false,
      detourKm: convertDetourToKm(loadedTrip.preferences?.detourKm, loadedTrip.preferences?.maxOffPathMiles, loadedTrip.tripType),
      stops: buildRecommenderStops({ ...loadedTrip, roundTrip }),
    };
  }, [loadedTrip]);

  async function handleMustVisitChange(next: MustVisitPlace[]) {
    if (!tripId || mustVisitSaving) return;
    setMustVisitSaving(true);
    setMustVisitError(null);
    setCurrentSaveStatus("Replanning…");
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripMustVisit(tripId, next.map(toStoredMustVisit), token);
      setLoadedTrip(updated);
      const { plan, generated } = await generateAndGetPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setRawPlanDays(plan.days ?? []);
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
      setPlanDays(adapted.days);
      followUpWhileEnriching(plan, { days: adapted.days, locations: adapted.locations });
      setEditedByHand(false);
      setSelectedId(null);
      setShowDetails(false);
      const unfit = (generated.warnings ?? []).filter((w) => w.toLowerCase().includes("must-visit") || w.startsWith("Couldn't fit"));
      setNotice(unfit.length > 0 ? unfit.join(" ") : "Itinerary updated around your must-visit places.");
      window.setTimeout(() => setNotice(""), 4500);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      if (!isTripConflict(err)) {
        setMustVisitError(err instanceof ApiError ? err.message : "Couldn't update your must-visit places. Please try again.");
      }
      setCurrentSaveStatus("Not saved");
    } finally {
      setMustVisitSaving(false);
    }
  }

  async function handleAddExcludedLocation(place: VerifiedPlace) {
    if (excludedLocations.some((p) => p.placeId === place.placeId)) return;
    const next = [...excludedLocations, place];
    await handleExcludedLocationsChange(next);
  }

  async function handleRemoveExcludedLocation(placeId: string) {
    const next = excludedLocations.filter((p) => p.placeId !== placeId);
    await handleExcludedLocationsChange(next);
  }

  async function handleExcludedLocationsChange(next: VerifiedPlace[]) {
    if (refuseViewOnlyEdit()) return;
    setExcludedLocations(next);
    const excludedIds = new Set(next.map((p) => p.placeId));
    const excludedNames = new Set(next.map((p) => p.name.trim().toLowerCase()));
    setAdditionalStops((prev) =>
      prev.filter(
        (s) =>
          !excludedIds.has(s.id) &&
          !excludedIds.has(s.placeId ?? "") &&
          !excludedNames.has(s.name.trim().toLowerCase())
      )
    );

    if (!tripId) return;
    setExcludedSaving(true);
    setExcludedError(null);
    setCurrentSaveStatus("Replanning…");
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripExcludedLocations(tripId, next, token);
      setLoadedTrip(updated);
      const { plan } = await generateAndGetPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setRawPlanDays(plan.days ?? []);
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
      setPlanDays(adapted.days);
      followUpWhileEnriching(plan, { days: adapted.days, locations: adapted.locations });
      setEditedByHand(false);
      setSelectedId(null);
      setShowDetails(false);
      flash("Itinerary and suggestions updated to exclude those locations.", 4000);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      if (!isTripConflict(err)) {
        setExcludedError(
          err instanceof ApiError ? err.message : "Couldn't update excluded locations. Please try again."
        );
      }
      setCurrentSaveStatus("Not saved");
    } finally {
      setExcludedSaving(false);
    }
  }

  async function excludeFromTrip(target: TripLocation | SwapSuggestion) {
    if (refuseViewOnlyEdit()) return;
    if (isPlanned(locations, target)) {
      const loc = target as TripLocation;
      if (loc.mustVisit) {
        showEditError(`${loc.name} is a must-visit place. Remove it from your must-visit places to take it out.`);
        return;
      }
      removeFromPlan(loc);
    }
    const targetId = target.placeId || target.id;
    const place: VerifiedPlace = {
      placeId: targetId,
      name: target.name,
      description: target.formattedAddress || target.address || target.name,
    };
    await handleAddExcludedLocation(place);
  }

  const [isUpdatingDates, setIsUpdatingDates] = useState(false);
  const [customTripDates, setCustomTripDates] = useState<{ startDate: string; endDate: string } | null>(() =>
    readPersistedTripDates(tripId)
  );

  /** Rename the trip: shown at once, saved to the trip (put back if saving fails, with the reason). */
  async function handleRenameTrip(name: string) {
    if (refuseViewOnlyEdit()) return;
    const previous = currentTripTitle;
    setCurrentTripTitle(name);
    if (!tripId) return; // a preview with no saved trip: the name is just shown
    setCurrentSaveStatus("Saving…");
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripName(tripId, name, token);
      setLoadedTrip(updated);
      setCurrentTripTitle(updated.name || name);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      setCurrentTripTitle(previous);
      setCurrentSaveStatus("Not saved");
      if (isTripConflict(err)) return; // the trip-conflict effect shows the toast and the latest trip
      throw err instanceof ApiError ? new Error(err.message) : err;
    }
  }

  /** Story 14: change the budget and re-plan to fit it. Only re-plans (the search is reused), so it's quick. */
  async function handleBudgetChange(budgetUsd: number) {
    if (!tripId) return;
    await flushPlanSave();
    setCurrentSaveStatus("Replanning…");
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripBudget(tripId, budgetUsd, token);
      setLoadedTrip(updated);
      const { plan } = await generateAndGetPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setRawPlanDays(plan.days ?? []);
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
      setPlanDays(adapted.days);
      followUpWhileEnriching(plan, { days: adapted.days, locations: adapted.locations });
      setEditedByHand(false);
      setCurrentSaveStatus("Saved to cloud");
      flash(plan.budget?.message ?? "Itinerary replanned for your new budget.", 4500);
    } catch (err) {
      setCurrentSaveStatus("Not saved");
      if (isTripConflict(err)) return; // the trip-conflict effect shows the toast and the latest trip
      throw err instanceof ApiError ? new Error(err.message) : err;
    }
  }

  /** Update the trip's start and end dates, persist to storage/backend, and adjust the trip plan dates. */
  async function handleDatesChange(nextStartDate: string, nextEndDate: string) {
    if (refuseViewOnlyEdit()) return;
    const check = validateTripDateRange(nextStartDate, nextEndDate);
    if (!check.valid) {
      showEditError(check.error || "Please select a valid date range.");
      return;
    }

    setIsUpdatingDates(true);
    setEditError(null);
    setCurrentSaveStatus("Replanning…");

    // Persist immediately to localStorage so Trip Creation, Trip Planning, and Calendar reflect the new range
    persistTripDatesToStorage(tripId, nextStartDate, nextEndDate);
    setCustomTripDates({ startDate: nextStartDate, endDate: nextEndDate });
    setLoadedTrip((prev) =>
      prev ? { ...prev, startDate: nextStartDate, endDate: nextEndDate } : prev
    );

    // Adjust local days and locations immediately for instant UI responsiveness
    const adjustedLocal = adjustLocalPlanForDates(
      nextStartDate,
      nextEndDate,
      planDaysState,
      locations
    );
    setPlanDays(adjustedLocal.days);
    setLocations(adjustedLocal.locations);
    onLocationsChange?.(adjustedLocal.locations);

    if (!tripId) {
      setIsUpdatingDates(false);
      setCurrentSaveStatus("Saved to cloud");
      flash("Updated trip dates and adjusted your itinerary.", 4000);
      return;
    }

    try {
      await flushPlanSave();
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripDates(tripId, nextStartDate, nextEndDate, token);
      setLoadedTrip(updated);
      const { plan } = await generateAndGetPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setRawPlanDays(plan.days ?? []);
      if (adapted.locations.length > 0) {
        setLocations(adapted.locations);
        onLocationsChange?.(adapted.locations);
      }
      if (adapted.additionalStops.length > 0) {
        setAdditionalStops(adapted.additionalStops);
      }
      if (adapted.days.length > 0) {
        setPlanDays(adapted.days);
      }
      followUpWhileEnriching(
        plan,
        adapted.days.length > 0 && adapted.locations.length > 0
          ? { days: adapted.days, locations: adapted.locations }
          : undefined
      );
      setEditedByHand(false);
      setCurrentSaveStatus("Saved to cloud");
      flash("Updated trip dates and replanned your itinerary.", 4000);
    } catch (err) {
      setCurrentSaveStatus("Saved locally");
      if (isTripConflict(err)) {
        // the trip-conflict effect shows the toast and the latest trip, with its own dates
      } else if (err instanceof ApiError && err.status === 422) {
        showEditError(err.message);
      } else {
        flash("Updated trip dates and adjusted your itinerary.", 4000);
      }
    } finally {
      setIsUpdatingDates(false);
    }
  }

  // What the page last showed from the cache or the backend; while the plan state is still exactly that, the
  // traveler hasn't changed anything and a fresher copy from the backend can replace it.
  const shownPlanRef = useRef<{ days: PlanDaySummary[]; locations: TripLocation[] } | null>(null);
  const planDaysRef = useRef(planDaysState);
  const locationsRef = useRef(locations);
  useEffect(() => {
    planDaysRef.current = planDaysState;
    locationsRef.current = locations;
  }, [planDaysState, locations]);

  /** Show a workspace (from the cache, or as the backend sent it) and remember it as what's shown. */
  function showWorkspace(workspace: Partial<SharedTripWorkspaceData>) {
    const trip = workspace.trip ?? null;
    if (trip) {
      setLoadedTrip(trip);
      if (trip.name) setCurrentTripTitle(trip.name);
      if (trip.tripType) setTripType(trip.tripType);
      if (trip.preferences?.excludedLocations && trip.preferences.excludedLocations.length > 0) {
        setExcludedLocations(
          trip.preferences.excludedLocations as VerifiedPlace[]
        );
      } else if (trip.excludedLocations && trip.excludedLocations.length > 0) {
        setExcludedLocations(
          trip.excludedLocations as VerifiedPlace[]
        );
      } else if (profile?.preferences?.excludedLocations && profile.preferences.excludedLocations.length > 0) {
        setExcludedLocations(profile.preferences.excludedLocations as VerifiedPlace[]);
      }
    } else if (workspace.tripTitle) {
      setCurrentTripTitle(workspace.tripTitle);
    }
    const startDate = trip?.startDate ?? workspace.startDate;
    const endDate = trip?.endDate ?? workspace.endDate;
    if (startDate && endDate) setCustomTripDates({ startDate, endDate });
    const nextLocations = workspace.locations ?? [];
    const nextDays = workspace.days ?? [];
    if (nextLocations.length > 0 || nextDays.length > 0) {
      setLocations(nextLocations);
      onLocationsChange?.(nextLocations);
      setPlanDays(nextDays);
      shownPlanRef.current = { days: nextDays, locations: nextLocations };
      planDaysRef.current = nextDays;
      locationsRef.current = nextLocations;
    }
    if (workspace.additionalStops && workspace.additionalStops.length > 0) {
      setAdditionalStops(workspace.additionalStops);
    }
    if (workspace.rawPlanDays) setRawPlanDays(workspace.rawPlanDays);
    if (workspace.planBudget !== undefined) setPlanBudget(workspace.planBudget);
    if (workspace.routeData !== undefined) setRouteData(workspace.routeData);
  }

  /** Whether the plan on screen is still the one last shown (the traveler hasn't edited it since). */
  function planUntouched(): boolean {
    const shown = shownPlanRef.current;
    return !shown || (planDaysRef.current === shown.days && locationsRef.current === shown.locations);
  }

  // A fresh copy of the trip from the backend (GET /trips/{id}/workspace: trip, plan and route in one request).
  // Kept in a ref so re-planning handlers can ask for one too.
  // `force` shows the backend's copy even over edits made here (a refused edit, see the trip-conflict effect).
  const refreshWorkspaceRef = useRef<((options?: { force?: boolean }) => Promise<void>) | null>(null);

  /**
   * After showing a plan generate just returned: if weather, photos or place details were still coming in, fetch
   * the saved plan (the backend answers once it's saved, with them) and show it unless the traveler has edited.
   */
  function followUpWhileEnriching(plan: TripPlanResponse, shown?: { days: PlanDaySummary[]; locations: TripLocation[] }) {
    if (shown) {
      shownPlanRef.current = shown;
      planDaysRef.current = shown.days;
      locationsRef.current = shown.locations;
    }
    if (plan.status === "enriching") {
      window.setTimeout(() => void refreshWorkspaceRef.current?.(), 500);
    }
  }

  // Show the trip at once from whatever cache has it (memory, the tab, or IndexedDB from an earlier visit), then
  // fetch it fresh in one request and show that unless the traveler has started editing. Generates the plan if the
  // trip has none yet.
  useEffect(() => {
    if (!tripId) return;
    let isMounted = true;
    let showingCache = false;

    const cached = readSharedTripWorkspace(tripId);
    if (cached && (cached.locations.length > 0 || cached.days.length > 0)) {
      showWorkspace(cached);
      showingCache = true;
      setPageLoading(false);
    } else {
      // Not in this tab yet: an earlier visit's copy may be in IndexedDB, usually well before the network answers.
      void readSharedTripWorkspaceAsync(tripId).then((stored) => {
        if (!isMounted || !stored || shownPlanRef.current) return;
        showWorkspace(stored);
        showingCache = true;
        setPageLoading(false);
      });
    }

    async function fetchWorkspace(force = false) {
      let token: string | undefined = undefined;
      try {
        if (auth.currentUser) token = await auth.currentUser.getIdToken();
      } catch {
        // guest or unauthenticated
      }
      const workspace = await getTripWorkspace(tripId!, token);
      let { plan } = workspace;
      let route = workspace.route ?? null;
      const trip = workspace.trip;

      // If not generated or empty, trigger on-demand generation
      if (plan.status === "not_generated" || !plan.days || plan.days.length === 0) {
        try {
          plan = (await generateAndGetPlan(tripId!, token)).plan;
          if (trip?.tripType !== "destination" && !route) {
            route = await getTripRoute(tripId!, token).catch(() => null);
          }
        } catch (genErr) {
          console.warn("Could not generate on-demand recommendations:", genErr);
        }
      }
      if (!isMounted) return;
      if (!force && showingCache && !planUntouched()) return; // the traveler's edits win; they save on their own

      if (trip?.startDate && trip?.endDate) {
        persistTripDatesToStorage(tripId, trip.startDate, trip.endDate);
      }
      const fresh = workspaceFromPlan(trip, plan, route);
      showWorkspace(fresh);
      saveSharedTripWorkspace(tripId, fresh);
      setCurrentSaveStatus("Saved to cloud");
      if (plan.status === "enriching") followUpWhileEnriching(plan);
    }

    refreshWorkspaceRef.current = async (options) => {
      try {
        await fetchWorkspace(options?.force);
      } catch (err) {
        if (isAccessDenied(err)) {
          forgetSharedTripWorkspace(tripId!);
          if (isMounted) setAccessDenied(true);
          return;
        }
        console.warn("Background refresh of the trip failed:", err);
      }
    };

    async function loadTripAndPlan() {
      if (!showingCache) {
        setPageLoading(true);
        setPageError(null);
      }
      try {
        await fetchWorkspace();
      } catch (err: unknown) {
        if (!isMounted) return;
        if (isAccessDenied(err)) {
          forgetSharedTripWorkspace(tripId!);
          setAccessDenied(true);
          return;
        }
        console.error("Error loading trip data:", err);
        // A signed-out visitor on a trip that isn't public: sign in first, then come back to it.
        if (!auth.currentUser && err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          const next = encodeURIComponent(window.location.pathname + window.location.search);
          router.replace(`${routes.login}?next=${next}`);
          return;
        }
        const gone = err instanceof ApiError && (err.status === 404 || err.status === 403);
        if (!showingCache || gone) {
          setPageError(
            err instanceof Error
              ? err.message
              : "Failed to load itinerary. Showing baseline preview."
          );
        }
      } finally {
        if (isMounted) {
          setPageLoading(false);
        }
      }
    }

    loadTripAndPlan();

    return () => {
      isMounted = false;
      refreshWorkspaceRef.current = null;
    };
    // showWorkspace/planUntouched only touch state setters and refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tripId, onLocationsChange]);

  // Apply persisted custom dates on mount when in local/preview mode so reloads keep the updated schedule
  const appliedInitialDatesRef = useRef(false);
  useEffect(() => {
    if (appliedInitialDatesRef.current || tripId || !customTripDates) return;
    appliedInitialDatesRef.current = true;
    const adjusted = adjustLocalPlanForDates(
      customTripDates.startDate,
      customTripDates.endDate,
      planDaysState,
      locations
    );
    setPlanDays(adjusted.days);
    setLocations(adjusted.locations);
    onLocationsChange?.(adjusted.locations);
  }, [tripId, customTripDates, planDaysState, locations, onLocationsChange]);

  const selectedLocation =
    locations.find((location) => location.id === selectedId) ?? null;

  const selectedIndex = selectedLocation
    ? locations.findIndex((location) => location.id === selectedLocation.id)
    : -1;

  const [prevIncoming, setPrevIncoming] = useState(incomingLocations);
  if (incomingLocations !== prevIncoming) {
    setPrevIncoming(incomingLocations);
    if (incomingLocations) {
      setLocations(incomingLocations);
      setSelectedId((current) =>
        current && incomingLocations.some((location) => location.id === current)
          ? current
          : null
      );
      if (!incomingLocations.length) setShowDetails(false);
    }
  }

  // Safe fallback handlers for Next.js standalone page execution
  const handleBack = onBack ?? (() => router.push(routes.myTrips));

  const handleShare =
    onShare ??
    (() => {
      setIsShareModalOpen(true);
    });

  const handleViewCalendar =
    onViewCalendar ??
    (() => {
      // Save current state to shared workspace immediately so /calendar opens instantaneously without API reloads
      saveSharedTripWorkspace(tripId, {
        trip: loadedTrip,
        tripTitle: currentTripTitle,
        tripType,
        startDate: tripStartDate,
        endDate: tripEndDate,
        locations,
        days: planDaysState,
        additionalStops,
        rawPlanDays,
        planBudget,
        routeData,
      });
      void flushPlanSave();
      router.push(tripId ? `/calendar?id=${encodeURIComponent(tripId)}` : "/calendar");
    });

  // Owners and editors can rearrange the plan (and a preview without a saved trip is the viewer's own).
  const canEditPlan = !tripId || canEditMustVisit;
  const editDays = React.useMemo(() => planDays(planDaysState, locations), [planDaysState, locations]);

  const dayGroups = React.useMemo<DayGroupedLocations[]>(() => {
    if (planDaysState.length === 0) return groupLocationsByDayAndTime(locations);
    return planDaysState.map((day) => {
      const visits = visitsOn(locations, day.dayNumber);
      return {
        dayNumber: day.dayNumber,
        dayTitle: day.dayTitle,
        dayDate: day.dayDate,
        dayWeather: day.dayWeather,
        locations: visits,
        totalStops: visits.length,
      };
    });
  }, [locations, planDaysState]);

  const [selectedDayFilter, setSelectedDayFilter] = useState<number | null>(null);
  const defaultPreviewStart = React.useMemo(() => getTodayDateString(), []);
  const defaultPreviewEnd = React.useMemo(
    () => addDaysIso(defaultPreviewStart, Math.max(0, dayGroups.length - 1)),
    [defaultPreviewStart, dayGroups.length]
  );
  const tripStartDate = customTripDates?.startDate || loadedTrip?.startDate || defaultPreviewStart;
  const tripEndDate = customTripDates?.endDate || loadedTrip?.endDate || defaultPreviewEnd;

  // Keep shared workspace cache synchronized with any state changes on the trip-planning page
  useEffect(() => {
    if (pageLoading) return;
    if (locations.length === 0 && planDaysState.length === 0 && !loadedTrip) return;
    saveSharedTripWorkspace(tripId, {
      trip: loadedTrip,
      tripTitle: currentTripTitle,
      tripType,
      startDate: tripStartDate,
      endDate: tripEndDate,
      locations,
      days: planDaysState,
      additionalStops,
      rawPlanDays,
      planBudget,
      routeData,
    });
  }, [
    tripId,
    pageLoading,
    loadedTrip,
    currentTripTitle,
    tripType,
    tripStartDate,
    tripEndDate,
    locations,
    planDaysState,
    additionalStops,
    rawPlanDays,
    planBudget,
    routeData,
  ]);

  // Extract calendar dates for the navigation bar
  const dayNavItems: DayNavItem[] = React.useMemo(() => {
    return dayGroups.map((group) => {
      let displayDate = "";
      if (group.dayDate && !group.dayDate.toLowerCase().startsWith("day ")) {
        const match = group.dayDate.match(/([A-Za-z]{3}\s+\d{1,2})/);
        displayDate = match ? match[1] : group.dayDate;
      } else if (tripStartDate) {
        try {
          const base = new Date(`${tripStartDate}T12:00:00`);
          if (!isNaN(base.getTime())) {
            const d = new Date(base);
            d.setDate(d.getDate() + (group.dayNumber - 1));
            displayDate = d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
          }
        } catch {
          // ignore
        }
      }
      return {
        dayNumber: group.dayNumber,
        dayTitle: group.dayTitle,
        displayDate,
        totalStops: group.totalStops,
      };
    });
  }, [dayGroups, tripStartDate]);

  // Derive active day filter: resets to null if selected day is not in current dayGroups
  const activeDayFilter =
    selectedDayFilter !== null && dayGroups.some((g) => g.dayNumber === selectedDayFilter)
      ? selectedDayFilter
      : null;

  const visibleDayGroups = React.useMemo(() => {
    if (activeDayFilter === null) return dayGroups;
    return dayGroups.filter((g) => g.dayNumber === activeDayFilter);
  }, [dayGroups, activeDayFilter]);

  const visibleLocations = React.useMemo(() => {
    if (activeDayFilter === null) return locations;
    return locations.filter((loc) => loc.dayNumber === activeDayFilter);
  }, [locations, activeDayFilter]);

  // Keep the route strip's ends in step with its size, and the selected stop scrolled into view on it.
  useEffect(() => {
    updateCrumbEdges();
    window.addEventListener("resize", updateCrumbEdges);
    return () => window.removeEventListener("resize", updateCrumbEdges);
  }, [visibleLocations, updateCrumbEdges]);
  useEffect(() => {
    if (!selectedId) return;
    const stop = crumbRef.current?.querySelector<HTMLElement>(`[data-crumb-id="${CSS.escape(selectedId)}"]`);
    stop?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
  }, [selectedId]);

  const [editError, setEditError] = useState<string | null>(null);
  const [editWarning, setEditWarning] = useState<string | null>(null);
  const [timeEditorError, setTimeEditorError] = useState<string | null>(null);
  const editErrorTimer = useRef<number | null>(null);
  const editWarningTimer = useRef<number | null>(null);

  function showEditError(message: string, ms = 6500) {
    setNotice("");
    setEditWarning(null);
    setEditError(message);
    if (editErrorTimer.current != null) window.clearTimeout(editErrorTimer.current);
    editErrorTimer.current = window.setTimeout(() => setEditError(null), ms);
  }

  function showEditWarning(message: string, ms = 8000) {
    setEditError(null);
    setEditWarning(message);
    if (editWarningTimer.current != null) window.clearTimeout(editWarningTimer.current);
    editWarningTimer.current = window.setTimeout(() => setEditWarning(null), ms);
  }

  // An edit the backend refused because someone else changed the trip first (409 trip_conflict, Story 12). Never
  // retried on its own: say so, drop what was waiting to be saved (it was made on the old trip), and show the
  // latest trip, even over edits made here, which is what the toast is for.
  const [conflictToast, setConflictToast] = useState<string | null>(null);
  const planSaveEpoch = useRef(0);
  useEffect(() => {
    if (!tripId) return;
    return onTripConflict((conflictTripId) => {
      if (conflictTripId !== tripId) return;
      setConflictToast(TRIP_CONFLICT_MESSAGE);
      planSaveEpoch.current += 1; // saves already queued behind the refused one are not sent
      if (saveTimer.current != null) window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
      pendingSave.current = null;
      void (refreshWorkspaceRef.current?.({ force: true }) ?? Promise.resolve()).then(() => {
        setEditError(null);
        setMustVisitError(null);
        setExcludedError(null);
        setEditedByHand(false);
        setCurrentSaveStatus("Saved to cloud");
      });
    });
  }, [tripId]);

  // Other members with this trip open, named from the members the trip already carries.
  const viewerUids = usePresence(tripId, firebaseUser?.uid, Boolean(tripId && myRole && !accessDenied));
  const viewers = React.useMemo(
    () => viewerUids.map((uid) => ({ uid, username: loadedTrip?.tripMembers?.[uid]?.username ?? null })),
    [viewerUids, loadedTrip?.tripMembers],
  );

  /** Resolves once no plan save is waiting on its timer or running, so a live update never lands over unsaved edits. */
  async function whenPlanSaveIdle(): Promise<void> {
    for (;;) {
      await saveChain.current;
      if (saveTimer.current == null && pendingSave.current == null) return;
      await new Promise((resolve) => window.setTimeout(resolve, 100));
    }
  }

  // Edits other members make show up here as they happen (Story 12): trips/{id}/live/state tells this page the trip
  // moved on, then the trip is fetched through the API as usual. Only for people on the trip.
  useLiveTrip(tripId, {
    enabled: Boolean(tripId && myRole && !accessDenied),
    shownVersion: loadedTrip?.version,
    whenIdle: whenPlanSaveIdle,
    refetch: () => refreshWorkspaceRef.current?.({ force: true }) ?? Promise.resolve(),
    onAccessDenied: () => {
      if (tripId) forgetSharedTripWorkspace(tripId);
      setAccessDenied(true);
    },
    onRemoved: () => {
      if (tripId) forgetSharedTripWorkspace(tripId);
      setFlashMessage("You no longer have access to this trip.");
      router.replace(routes.myTrips);
    },
  });

  function flash(message: string, ms = 2800) {
    setEditError(null);
    setTimeEditorError(null);
    setNotice(message);
    window.setTimeout(() => setNotice(""), ms);
  }

  /** Save one version of the plan, one save at a time so they land in order. */
  function runPlanSave(days: PlanDayEdit[]): Promise<void> {
    if (!tripId) return saveChain.current;
    const epoch = planSaveEpoch.current;
    saveChain.current = saveChain.current.then(async () => {
      if (epoch !== planSaveEpoch.current) return; // a conflict came up while this waited: the latest trip replaced it
      setCurrentSaveStatus("Saving…");
      try {
        const token = (await firebaseUser?.getIdToken()) ?? undefined;
        const saved = await savePlanDays(tripId, days, token);
        setRawPlanDays(saved);
        const mealCosts = new Map(
          saved.flatMap((day) => day.activities)
            .filter((a) => a.isMeal && a.placeId && a.estimatedCostUsd != null)
            .map((a) => [a.placeId as string, { estimatedCostUsd: a.estimatedCostUsd, costNote: a.costNote }])
        );
        if (mealCosts.size > 0) {
          setLocations((current) =>
            current.map((loc) => {
              const cost = loc.isMeal && loc.placeId ? mealCosts.get(loc.placeId) : undefined;
              return cost && cost.estimatedCostUsd !== loc.estimatedCostUsd ? { ...loc, ...cost } : loc;
            })
          );
        }
        setCurrentSaveStatus(saveTimer.current == null ? "Saved to cloud" : "Unsaved changes");
      } catch (err) {
        setCurrentSaveStatus("Not saved");
        if (isTripConflict(err)) return; // the trip-conflict effect shows the toast and the latest trip
        showEditError(
          err instanceof ApiError ? err.message : "Couldn't save your changes. Check your connection and try again."
        );
      }
    });
    return saveChain.current;
  }

  /** Save the edited plan a moment after the last change, so a quick run of edits is one save. */
  function schedulePlanSave(next: TripLocation[]) {
    if (!tripId || !canEditMustVisit || planDaysState.length === 0) return;
    pendingSave.current = toPlanEdit(next, planDaysState);
    setEditedByHand(true);
    setCurrentSaveStatus("Unsaved changes");
    if (saveTimer.current != null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => void flushPlanSave(), 300);
  }

  /** Save any edit still waiting for its timer now, e.g. before leaving for the calendar. */
  function flushPlanSave(): Promise<void> {
    if (saveTimer.current != null) window.clearTimeout(saveTimer.current);
    saveTimer.current = null;
    const days = pendingSave.current;
    pendingSave.current = null;
    return days ? runPlanSave(days) : saveChain.current;
  }

  /** Apply an edit to the itinerary, say what happened, and save it. */
  function commitEdit(next: TripLocation[], message: string, overran = false, warning: string | null = null) {
    if (refuseViewOnlyEdit()) return;
    setLocations(next);
    onLocationsChange?.(next);
    const fullWarning = overran
      ? [warning, "The day now runs until midnight, so check its later times."].filter(Boolean).join(" ")
      : warning;
    if (fullWarning) {
      showEditWarning(fullWarning);
    } else {
      setEditWarning(null);
      flash(message, 2800);
    }
    schedulePlanSave(next);
  }

  /** A place taken out of the plan goes back among the suggestions, so it can be added again. */
  function offerAgain(location: TripLocation) {
    const suggestion = suggestionFromVisit(location);
    if (!suggestion) return;
    setAdditionalStops((current) =>
      current.some((s) => (s.placeId || s.place_id) === suggestion.placeId) ? current : [...current, suggestion]
    );
  }

  function addAt(dayNumber: number, index: number, suggestion: SwapSuggestion) {
    if (refuseViewOnlyEdit()) return;
    if (isPlanned(locations, suggestion)) {
      showEditError(`${suggestion.name} is already in your itinerary.`);
      return;
    }
    const newVisit = visitFromSuggestion(suggestion);
    const result = insertVisit(locations, editDays, dayNumber, index, newVisit);
    const validation = validateModifiedLocations(
      locations,
      result.locations,
      [newVisit.id],
      editDays,
      tripStartDate
    );
    if (validation.error) {
      setInsertAt(null);
      showEditError(validation.error);
      return;
    }
    setInsertAt(null);
    setSuggestions((current) => current.filter((s) => s.id !== suggestion.id));
    commitEdit(result.locations, `Added ${suggestion.name} to Day ${dayNumber}.`, result.overran, validation.warning);
    onAddSuggestedStop?.(suggestion);
  }

  function moveTo(id: string, dayNumber: number, index: number) {
    if (refuseViewOnlyEdit()) return;
    const visit = locations.find((loc) => loc.id === id);
    if (!visit) return;
    const result = insertVisit(locations, editDays, dayNumber, index, visit);
    const validation = validateModifiedLocations(
      locations,
      result.locations,
      [id],
      editDays,
      tripStartDate
    );
    if (validation.error) {
      showEditError(validation.error);
      return;
    }
    commitEdit(result.locations, `Moved ${visit.name} to Day ${dayNumber}.`, result.overran, validation.warning);
  }

  /** One step earlier or later in the day; past either end, onto the end of the day before or the start of the next. */
  function nudge(location: TripLocation, step: -1 | 1) {
    const dayNumber = location.dayNumber ?? 1;
    const day = visitsOn(locations, dayNumber);
    const index = day.findIndex((loc) => loc.id === location.id);
    const dayAt = editDays.findIndex((d) => d.dayNumber === dayNumber);
    if (step === -1 && index > 0) return moveTo(location.id, dayNumber, index - 1);
    if (step === 1 && index < day.length - 1) return moveTo(location.id, dayNumber, index + 1);
    const neighbor = editDays[dayAt + step];
    if (!neighbor) return;
    moveTo(location.id, neighbor.dayNumber, step === -1 ? visitsOn(locations, neighbor.dayNumber).length : 0);
  }

  function removeFromPlan(location: TripLocation) {
    if (refuseViewOnlyEdit()) return;
    if (location.mustVisit) {
      showEditError(`${location.name} is a must-visit place. Remove it from your must-visit places to take it out.`);
      return;
    }
    if (selectedId === location.id) {
      setSelectedId(null);
      setShowDetails(false);
    }
    offerAgain(location);
    commitEdit(removeVisit(locations, location.id), `Removed ${location.name} from Day ${location.dayNumber ?? 1}.`);
  }

  function saveTimes(
    id: string,
    start: string,
    end: string,
    targetDayNumber?: number,
    targetDate?: string
  ) {
    if (refuseViewOnlyEdit()) {
      setEditingTimeId(null);
      return;
    }
    const visit = locations.find((loc) => loc.id === id);
    if (!visit) {
      setEditingTimeId(null);
      return;
    }

    let resolvedDayNumber = targetDayNumber ?? visit.dayNumber ?? 1;
    if (targetDate) {
      const dateCheck = validateActivityDateInTrip(
        targetDate,
        editDays,
        tripStartDate,
        tripEndDate,
        visit.name
      );
      if (!dateCheck.valid || dateCheck.dayNumber == null) {
        const msg = dateCheck.error || `That date is outside your trip plan for ${visit.name}.`;
        setTimeEditorError(msg);
        showEditWarning(msg);
        return;
      }
      resolvedDayNumber = dateCheck.dayNumber;
    }

    const startMin = toMinutes(start);
    const endMin = toMinutes(end);
    if (startMin == null || endMin == null || endMin <= startMin) {
      const msg = `Invalid time for ${visit.name}: the end time must be after the start time.`;
      setTimeEditorError(msg);
      showEditError(msg);
      return;
    }
    const result = retimeVisit(locations, editDays, id, start, end, resolvedDayNumber);
    const validation = validateModifiedLocations(
      locations,
      result.locations,
      [id],
      editDays,
      tripStartDate
    );
    if (validation.error) {
      setTimeEditorError(validation.error);
      showEditError(validation.error);
      return;
    }
    setTimeEditorError(null);
    setEditingTimeId(null);
    const movedDay = resolvedDayNumber !== (visit.dayNumber ?? 1);
    const summaryMsg = movedDay
      ? `Moved ${visit.name} to Day ${resolvedDayNumber}${
          targetDate ? ` (${formatIsoDateDisplay(targetDate)})` : ""
        }.`
      : `Updated the schedule for ${visit.name}.`;
    commitEdit(result.locations, summaryMsg, result.overran, validation.warning);
  }

  /** Where a dragged visit would land: its position among the day's other visits. */
  function landingIndex(dayVisits: TripLocation[], slot: number): number {
    const draggedId = dragging?.kind === "visit" ? dragging.id : null;
    return dayVisits.slice(0, slot).filter((loc) => loc.id !== draggedId).length;
  }

  function dragOverSlot(event: DragEvent, dayNumber: number, index: number) {
    if (!dragging || !canEditPlan) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = dragging.kind === "visit" ? "move" : "copy";
    if (dropAt?.dayNumber !== dayNumber || dropAt.index !== index) setDropAt({ dayNumber, index });
  }

  function dropOnSlot(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    const target = dropAt;
    const item = dragging;
    setDragging(null);
    setDropAt(null);
    if (!target || !item) return;
    if (item.kind === "visit") {
      moveTo(item.id, target.dayNumber, target.index);
    } else {
      const suggestion = additionalStops.find((s) => s.id === item.id);
      if (suggestion) addAt(target.dayNumber, target.index, suggestion);
    }
  }

  function endDrag() {
    setDragging(null);
    setDropAt(null);
  }

  const handleEditLocation =
    onEditLocation ??
    ((location: TripLocation) => {
      setTimeEditorError(null);
      setEditingFocusField("time");
      setEditingTimeId(location.id);
    });

  const scrollSidebarToTop = React.useCallback(() => {
    listRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  }, []);

  const closeAssistant = React.useCallback(() => {
    setAssistantOpen(false);
    setAssistantPlaceId(null);
  }, []);

  // Place links in the assistant's answers ([[place:id|Name]]) open the place's card beside the chat, and show it
  // on the map: an itinerary stop is selected, a suggestion previewed. Places the trip page doesn't show stay text.
  const canOpenAssistantPlace = (placeId: string) =>
    locations.some((loc) => loc.placeId === placeId) ||
    additionalStops.some((stop) => (stop.placeId ?? stop.place_id) === placeId);

  const openAssistantPlace = (placeId: string) => {
    setAssistantPlaceId(placeId);
    const stop = locations.find((loc) => loc.placeId === placeId);
    if (stop) {
      if (selectedId !== stop.id) void selectLocation(stop);
      return;
    }
    const suggestion = additionalStops.find((s) => (s.placeId ?? s.place_id) === placeId);
    if (suggestion) setViewingStopId(suggestion.id);
  };

  const closeAssistantPlace = () => {
    setAssistantPlaceId(null);
    setViewingStopId(null);
  };

  const assistantStop = assistantPlaceId ? locations.find((loc) => loc.placeId === assistantPlaceId) ?? null : null;
  const assistantSuggestion =
    assistantPlaceId && !assistantStop
      ? additionalStops.find((stop) => (stop.placeId ?? stop.place_id) === assistantPlaceId) ?? null
      : null;

  async function selectLocation(location: TripLocation) {
    setViewingStopId(null);
    if (selectedId === location.id) {
      setSelectedId(null);
      setShowDetails(false);
      scrollSidebarToTop();
      return;
    }
    setSelectedId(location.id);
    setShowDetails(true);
    scrollSidebarToTop();
    // Ranked against the itinerary as it is now, so a swap made earlier is never offered again.
    setSuggestions(
      location.placeId && additionalStops.length > 0
        ? rankSwapSuggestions(location, additionalStops, locations)
        : location.suggestions ?? []
    );
    setSuggestionsError(null);

    if (!loadSuggestions) return;
    setSuggestionsLoading(true);
    try {
      const result = await loadSuggestions(location);
      setSuggestions(result ?? []);
    } catch {
      setSuggestions([]);
      setSuggestionsError("Suggested alternatives could not be loaded.");
    } finally {
      setSuggestionsLoading(false);
    }
  }

  async function replaceLocation(suggestion: SwapSuggestion) {
    if (!selectedLocation || swappingId) return;
    if (refuseViewOnlyEdit()) return;
    setSwappingId(suggestion.id);
    try {
      const apiLocation = await onSwapLocation?.(selectedLocation, suggestion);
      const replacement = apiLocation ?? visitFromSuggestion(suggestion);
      const nextLocations = replaceVisit(locations, selectedLocation.id, replacement);
      const validation = validateModifiedLocations(
        locations,
        nextLocations,
        [replacement.id],
        editDays,
        tripStartDate
      );
      if (validation.error) {
        setSuggestionsError(validation.error);
        showEditError(validation.error);
        return;
      }
      offerAgain(selectedLocation);
      setSelectedId(null);
      setShowDetails(false);
      commitEdit(nextLocations, `${suggestion.name} replaced ${selectedLocation.name}.`, false, validation.warning);
    } catch {
      setSuggestionsError("This stop could not be replaced. Please try again.");
    } finally {
      setSwappingId(null);
    }
  }

  /** From the selected stop's suggestions: add the place just before or after it, keeping the stop. */
  function addBesideSelected(suggestion: SwapSuggestion, where: "before" | "after") {
    if (!selectedLocation) return;
    const dayNumber = selectedLocation.dayNumber ?? 1;
    const index = visitsOn(locations, dayNumber).findIndex((loc) => loc.id === selectedLocation.id);
    addAt(dayNumber, where === "before" ? index : index + 1, suggestion);
  }

  /**
   * From the suggested stops panel: the traveler picks where it goes. Every gap in the itinerary becomes a
   * "Place it here" target, and the list scrolls to the day whose stops are nearest it to start from.
   */
  function handleAddSuggestedStop(suggestion: SwapSuggestion) {
    if (placing?.id === suggestion.id) {
      setPlacing(null);
      return;
    }
    setPlacing(suggestion);
    setInsertAt(null);
    setEditingTimeId(null);
    setSelectedId(null);
    setShowDetails(false);
    const closest = nearestVisits(locations, suggestion, 1)[0]?.visit;
    const nearest = nearestDay(locations, editDays, suggestion);
    window.requestAnimationFrame(() =>
      (closest
        ? document.getElementById(`plan-visit-${closest.id}`)
        : document.getElementById(`plan-day-${nearest}`)
      )?.scrollIntoView({ behavior: "smooth", block: closest ? "center" : "start" })
    );
  }

  function placeAt(dayNumber: number, slot: number) {
    if (!placing) return;
    const suggestion = placing;
    setPlacing(null);
    addAt(dayNumber, slot, suggestion);
  }

  // Escape stops choosing a spot.
  useEffect(() => {
    if (!placing) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setPlacing(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [placing]);

  // Activity style definitions and matcher
  const activityStyleGroups = React.useMemo(
    () => [
      {
        id: "culture",
        label: "Culture & Sights",
        categories: ["museum", "art", "historic", "monument", "landmark", "worship", "castle", "heritage", "plaza", "sight"],
      },
      {
        id: "foodie",
        label: "Food & Dining",
        categories: ["restaurant", "cafe", "food", "market", "bakery", "bar", "bistro", "eatery"],
      },
      {
        id: "outdoors",
        label: "Nature & Outdoors",
        categories: ["park", "nature", "beach", "viewpoint", "garden", "lake", "mountain", "trail", "scenic"],
      },
      {
        id: "entertainment",
        label: "Entertainment & Leisure",
        categories: ["entertainment", "nightlife", "performing_arts", "theatre", "shopping", "attraction", "theme_park"],
      },
    ],
    []
  );

  const matchesActivityStyle = React.useCallback(
    (stop: SwapSuggestion, styleId: string): boolean => {
      if (styleId === "all") return true;
      const group = activityStyleGroups.find((g) => g.id === styleId);
      if (!group) {
        if (styleId === "other") {
          return !activityStyleGroups.some((g) => matchesActivityStyle(stop, g.id));
        }
        return stop.category?.toLowerCase() === styleId.toLowerCase();
      }
      if (styleId === "foodie" && stop.isMeal) return true;
      const cat = (stop.category || "").toLowerCase();
      if (group.categories.some((c) => cat.includes(c))) return true;
      const types = (stop.types || []).map((t) => t.toLowerCase());
      return types.some((t) => group.categories.some((c) => t.includes(c)));
    },
    [activityStyleGroups]
  );

  // Helper distance calculation (Haversine formula in km)
  const distanceBetweenKm = (a: { lat: number; lng: number }, b: { lat: number; lng: number }): number => {
    const toRad = (d: number) => (d * Math.PI) / 180;
    const dLat = toRad(b.lat - a.lat);
    const dLng = toRad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371 * Math.asin(Math.sqrt(h));
  };

  const cleanCityName = (name: string): string => {
    if (!name) return "";
    let cleaned = name.trim();
    cleaned = cleaned.split(",")[0].trim();
    cleaned = cleaned.replace(/^(City of|Town of|Comune di)\s+/i, "");
    cleaned = cleaned.replace(/^\d+\s+/, "");
    return cleaned;
  };

  // Identify the major cities/towns for this trip to avoid listing dozens of tiny communes or micro-localities
  interface MajorHub {
    name: string;
    coords: { lat: number; lng: number };
    count: number;
  }

  const majorHubs = React.useMemo<MajorHub[]>(() => {
    const hubMap = new Map<string, { latSum: number; lngSum: number; count: number }>();

    // 1. Collect declared trip destinations and stops
    const declaredNames: string[] = [];
    if (loadedTrip?.primaryDestination) declaredNames.push(cleanCityName(loadedTrip.primaryDestination));
    if (loadedTrip?.startingCity) declaredNames.push(cleanCityName(loadedTrip.startingCity));
    if (loadedTrip?.endingCity) declaredNames.push(cleanCityName(loadedTrip.endingCity));
    if (loadedTrip?.stopsAlongWay) loadedTrip.stopsAlongWay.forEach((s) => declaredNames.push(cleanCityName(s)));
    if (loadedTrip?.stops) loadedTrip.stops.forEach((s) => s.name && declaredNames.push(cleanCityName(s.name)));
    planDaysState.forEach((d) => {
      const match = d.dayTitle.match(/(?:·|:|-)\s*([^·:-]+)$/);
      if (match && match[1]) declaredNames.push(cleanCityName(match[1]));
    });

    // 2. Identify cities from the planned itinerary locations
    locations.forEach((loc) => {
      const coords = getNormalizedCoords(loc);
      if (!coords) return;
      const addr = loc.address || loc.formattedAddress;
      const rawCity = addr ? formatShortAddress(addr, loc.name).split(",")[0].trim() : "";
      const city = cleanCityName(rawCity);
      if (!city || /^\d+$/.test(city)) return;

      const existing = hubMap.get(city);
      if (existing) {
        existing.latSum += coords.lat;
        existing.lngSum += coords.lng;
        existing.count += 1;
      } else {
        hubMap.set(city, { latSum: coords.lat, lngSum: coords.lng, count: 1 });
      }
    });

    // 3. Keep major hubs that have multiple planned stops, or are declared trip destinations
    const hubs: MajorHub[] = [];
    hubMap.forEach((data, name) => {
      const isDeclared = declaredNames.some(
        (d) => d.toLowerCase() === name.toLowerCase() || name.toLowerCase().includes(d.toLowerCase())
      );
      if (isDeclared || data.count >= 2 || hubMap.size <= 4) {
        hubs.push({
          name,
          coords: { lat: data.latSum / data.count, lng: data.lngSum / data.count },
          count: data.count,
        });
      }
    });

    // Merge hubs that are very close to each other (< 5 km) under the higher-count city name
    const mergedHubs: MajorHub[] = [];
    hubs.sort((a, b) => b.count - a.count).forEach((hub) => {
      const close = mergedHubs.find((m) => distanceBetweenKm(m.coords, hub.coords) < 5);
      if (!close) {
        mergedHubs.push(hub);
      }
    });

    // Fallback: If no hubs found from locations, cluster additionalStops with coords
    if (mergedHubs.length === 0 && additionalStops.length > 0) {
      additionalStops.forEach((stop) => {
        const coords = getNormalizedCoords(stop);
        if (!coords) return;
        const addr = stop.address || stop.formattedAddress;
        const city = cleanCityName(addr ? formatShortAddress(addr, stop.name).split(",")[0].trim() : "");
        if (!city || /^\d+$/.test(city)) return;

        const nearHub = mergedHubs.find((h) => distanceBetweenKm(h.coords, coords) < 15);
        if (nearHub) {
          nearHub.count += 1;
        } else {
          mergedHubs.push({ name: city, coords, count: 1 });
        }
      });
    }

    return mergedHubs;
  }, [locations, loadedTrip, planDaysState, additionalStops]);

  // Pins a suggestion to its nearest major city or town hub
  const getSuggestionLocation = React.useCallback(
    (stop: SwapSuggestion): string => {
      const coords = getNormalizedCoords(stop);
      if (coords && majorHubs.length > 0) {
        let closestHub: MajorHub | null = null;
        let minKm = Infinity;
        for (const hub of majorHubs) {
          const d = distanceBetweenKm(coords, hub.coords);
          if (d < minKm) {
            minKm = d;
            closestHub = hub;
          }
        }
        // If within 35 km (approx 22 miles) of a major hub, pin it to that major city/town
        if (closestHub && minKm <= 35) {
          return closestHub.name;
        }
      }

      // If outside all major hubs or coords unavailable, fallback to cleaned city from address
      const addr = stop.address || stop.formattedAddress;
      if (addr) {
        const short = formatShortAddress(addr, stop.name);
        if (short) {
          const city = cleanCityName(short.split(",")[0].trim());
          if (city && city.length > 1 && !/^\d+$/.test(city)) {
            const matchingHub = majorHubs.find((h) =>
              addr.toLowerCase().includes(h.name.toLowerCase())
            );
            if (matchingHub) return matchingHub.name;
            return city;
          }
        }
      }

      return majorHubs[0]?.name || "Other";
    },
    [majorHubs]
  );

  const styleOptions = React.useMemo(() => {
    const options: { id: string; label: string; count: number }[] = [];
    activityStyleGroups.forEach((group) => {
      const count = additionalStops.filter((s) => matchesActivityStyle(s, group.id)).length;
      if (count > 0) {
        options.push({ id: group.id, label: group.label, count });
      }
    });
    const uncategorizedCount = additionalStops.filter(
      (s) => !activityStyleGroups.some((g) => matchesActivityStyle(s, g.id))
    ).length;
    if (uncategorizedCount > 0) {
      options.push({ id: "other", label: "Other Activities", count: uncategorizedCount });
    }
    return options;
  }, [additionalStops, activityStyleGroups, matchesActivityStyle]);

  const locationOptions = React.useMemo(() => {
    const counts = new Map<string, number>();
    additionalStops.forEach((stop) => {
      const loc = getSuggestionLocation(stop);
      counts.set(loc, (counts.get(loc) ?? 0) + 1);
    });
    return Array.from(counts.entries())
      .map(([label, count]) => ({ id: label, label, count }))
      .sort((a, b) => b.count - a.count);
  }, [additionalStops, getSuggestionLocation]);

  // Additional activities matching search query, selected style, and selected location
  const foldText = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const shownStops = React.useMemo(() => {
    const words = foldText(stopQuery).split(/\s+/).filter(Boolean);
    return additionalStops.filter((stop) => {
      // 1. Style filter
      if (selectedStyleFilter !== "all") {
        if (!matchesActivityStyle(stop, selectedStyleFilter)) return false;
      }

      // 2. Location filter
      if (selectedLocationFilter !== "all") {
        const loc = getSuggestionLocation(stop);
        if (loc.toLowerCase() !== selectedLocationFilter.toLowerCase()) return false;
      }

      // 3. Search text
      if (words.length === 0) return true;
      const text = foldText(
        [
          stop.name,
          stop.category?.replace(/_/g, " "),
          stop.matchLabel,
          stop.summary,
          stop.description,
          stop.address,
          stop.formattedAddress,
          stop.about,
          ...(stop.types ?? []).map((t) => t.replace(/_/g, " ")),
        ]
          .filter(Boolean)
          .join(" ")
      );
      return words.every((word) => text.includes(word));
    });
  }, [additionalStops, stopQuery, selectedStyleFilter, selectedLocationFilter, matchesActivityStyle, getSuggestionLocation]);
  const viewingStop = additionalStops.find((stop) => stop.id === viewingStopId) ?? null;
  // While choosing where a suggested stop goes: the planned visits nearest it, closest first.
  const placingNear = React.useMemo(() => (placing ? nearestVisits(locations, placing, 3) : []), [placing, locations]);
  const nearRank = (id: string) => placingNear.findIndex((entry) => entry.visit.id === id);

  /** "Near Casa Batlló · Day 2 · 0.4 mi": the planned visit a suggestion is closest to. */
  function nearLine(place: SwapSuggestion): string | null {
    const closest = nearestVisits(locations, place, 1)[0];
    if (!closest) return null;
    return `Near ${closest.visit.name} · Day ${closest.visit.dayNumber ?? 1} · ${milesLabel(closest.distanceKm)}`;
  }

  /** The suggested stop's add button: starts choosing where it goes (or cancels that), or shows it's added. */
  function renderStopAddButton(suggestion: SwapSuggestion, large = false): ReactNode {
    const isAdded = isPlanned(locations, suggestion);
    const isPlacing = placing?.id === suggestion.id;
    if (!canEditPlan && !isAdded) return null;
    return (
      <button
        type="button"
        disabled={isAdded || !canEditPlan}
        title={isAdded ? undefined : isPlacing ? "Stop choosing a spot" : "Choose where it goes in your itinerary"}
        aria-pressed={isPlacing}
        onClick={(event) => {
          event.stopPropagation();
          handleAddSuggestedStop(suggestion);
        }}
        className={`rounded-lg font-semibold transition-colors shrink-0 ${large ? "px-4 py-2 text-xs" : "px-2.5 py-0.5 text-[11px]"} ${
          isAdded
            ? "bg-emerald-500/10 text-emerald-600 border border-emerald-500/30 cursor-default"
            : isPlacing
              ? "bg-amber text-white border-0 cursor-pointer"
              : "bg-amber/10 text-amber hover:bg-amber hover:text-white border-0 cursor-pointer"
        }`}
      >
        {isAdded ? "✓ In your itinerary" : isPlacing ? "Cancel" : large ? "+ Add to itinerary" : "+ Add"}
      </button>
    );
  }

  /**
   * The gap before, between or after a day's visits: a place to add a stop (the picker opens right there), and
   * where a dragged visit or suggestion lands. The last slot of a day is always shown, so an empty day can be filled.
   */
  function renderSlot(day: DayGroupedLocations, slot: number): ReactNode {
    const visits = day.locations;
    const isEnd = slot === visits.length;
    if (insertAt?.dayNumber === day.dayNumber && insertAt.index === slot) {
      const before = visits[slot - 1];
      const after = visits[slot];
      const label =
        before && after
          ? `Day ${day.dayNumber}, between ${before.name} and ${after.name}`
          : before
            ? `Day ${day.dayNumber}, after ${before.name}`
            : after
              ? `Day ${day.dayNumber}, before ${after.name}`
              : `Day ${day.dayNumber}`;
      return (
        <div className="py-2">
          <InsertStopPicker
            label={label}
            options={suggestionsForSlot(additionalStops, locations, [before, after].filter((v): v is TripLocation => Boolean(v)))}
            onPick={(suggestion) => addAt(day.dayNumber, slot, suggestion)}
            onClose={() => setInsertAt(null)}
          />
        </div>
      );
    }
    if (!canEditPlan) return isEnd ? null : <div className="h-3" />;

    const landing = landingIndex(visits, slot);
    const isDropTarget = dragging != null && dropAt?.dayNumber === day.dayNumber && dropAt.index === landing;
    const dragProps = {
      onDragOver: (event: DragEvent) => dragOverSlot(event, day.dayNumber, landing),
      onDrop: dropOnSlot,
    };
    if (placing) {
      const closestId = placingNear[0]?.visit.id;
      const besideClosest = closestId != null && (visits[slot - 1]?.id === closestId || visits[slot]?.id === closestId);
      return (
        <div className={isEnd ? "pt-2" : "py-1"}>
          <button
            type="button"
            onClick={() => placeAt(day.dayNumber, slot)}
            className={`w-full flex items-center gap-2 rounded-lg border px-2 py-1 text-[11px] font-semibold cursor-pointer hover:bg-amber hover:text-white hover:border-amber transition-colors ${
              besideClosest ? "border-amber bg-amber/15 text-amber" : "border-dashed border-amber/70 bg-amber/5 text-amber"
            }`}
          >
            {besideClosest && (
              <span className="rounded-full bg-amber text-white px-1.5 text-[10px] leading-4 shrink-0">Closest</span>
            )}
            <span aria-hidden="true">＋</span>
            <span className="truncate">
              {visits.length === 0
                ? `Place it on Day ${day.dayNumber}`
                : slot === 0
                  ? `Place it before ${visits[0].name}`
                  : isEnd
                    ? `Place it at the end of Day ${day.dayNumber}`
                    : `Place it between ${visits[slot - 1].name} and ${visits[slot].name}`}
            </span>
          </button>
        </div>
      );
    }
    if (dragging) {
      return (
        <div {...dragProps} className={isEnd ? "py-1.5" : "py-[3px]"}>
          <div
            className={`rounded-full transition-all ${
              isDropTarget ? "h-1.5 bg-amber" : isEnd && visits.length === 0 ? "h-10 border border-dashed border-border rounded-lg" : "h-1.5 bg-transparent"
            }`}
          />
        </div>
      );
    }
    const open = () => {
      setEditingTimeId(null);
      setInsertAt({ dayNumber: day.dayNumber, index: slot });
    };
    if (isEnd) {
      return (
        <div {...dragProps} className="pt-2">
          <button
            type="button"
            onClick={open}
            className={`w-full rounded-lg border border-dashed border-border bg-transparent text-[11px] font-semibold text-muted hover:text-amber hover:border-amber/60 cursor-pointer transition-colors ${
              visits.length === 0 ? "py-5" : "py-1.5"
            }`}
          >
            {visits.length === 0 ? `No plans for Day ${day.dayNumber} yet. + Add a place` : `+ Add a place to Day ${day.dayNumber}`}
          </button>
        </div>
      );
    }
    return (
      <div {...dragProps} className="group/slot relative h-3">
        <button
          type="button"
          onClick={open}
          className="absolute inset-x-0 top-1/2 -translate-y-1/2 z-[1] flex items-center gap-2 bg-transparent border-0 p-0 cursor-pointer opacity-0 group-hover/slot:opacity-100 focus-visible:opacity-100 transition-opacity"
          aria-label={slot === 0 ? `Add a place before ${visits[0].name}` : `Add a place between ${visits[slot - 1].name} and ${visits[slot].name}`}
        >
          <span className="h-px flex-1 bg-amber/50" />
          <span className="rounded-full bg-panel border border-amber/60 px-2 text-[10px] font-semibold text-amber leading-4">
            + Add here
          </span>
          <span className="h-px flex-1 bg-amber/50" />
        </button>
      </div>
    );
  }

  const DEFAULT_SIDEBAR_WIDTH = 384;
  const MIN_SIDEBAR_WIDTH = 300;
  const MAX_SIDEBAR_WIDTH = 720;
  const SIDEBAR_WIDTH_KEY = "waypoint_sidebar_width";
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    try {
      const saved = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
      if (saved >= MIN_SIDEBAR_WIDTH && saved <= MAX_SIDEBAR_WIDTH) return saved;
    } catch {
      // No storage (private mode, or rendering on the server): the default width
    }
    return DEFAULT_SIDEBAR_WIDTH;
  });
  const [isResizingSidebar, setIsResizingSidebar] = useState<boolean>(false);
  const sidebarRef = useRef<HTMLElement | null>(null);

  const clampSidebarWidth = React.useCallback((nextWidth: number) => {
    const viewportCap = typeof window !== "undefined" ? Math.max(MIN_SIDEBAR_WIDTH, Math.floor(window.innerWidth * 0.6)) : MAX_SIDEBAR_WIDTH;
    return Math.min(Math.min(MAX_SIDEBAR_WIDTH, viewportCap), Math.max(MIN_SIDEBAR_WIDTH, Math.round(nextWidth)));
  }, []);

  // Remember the traveler's width for next time.
  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(sidebarWidth));
    } catch {
      // Storage unavailable: the width just isn't remembered
    }
  }, [sidebarWidth]);

  // Dragging writes the width straight to the sidebar's CSS variable, once per frame, instead of re-rendering the
  // whole planner on every pointer move; the width is committed to state when the drag ends. Pointer capture keeps
  // the drag going when the pointer crosses the map or leaves the window, and works for touch and pens too.
  const handleStartResizeSidebar = React.useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const handle = event.currentTarget;
      const sidebar = sidebarRef.current;
      handle.setPointerCapture(event.pointerId);
      const startX = event.clientX;
      const startWidth = sidebar?.getBoundingClientRect().width ?? sidebarWidth;
      let width = clampSidebarWidth(startWidth);
      let frame: number | null = null;
      setIsResizingSidebar(true);

      const handleMove = (moveEvent: PointerEvent) => {
        width = clampSidebarWidth(startWidth + moveEvent.clientX - startX);
        if (frame != null) return;
        frame = window.requestAnimationFrame(() => {
          frame = null;
          sidebar?.style.setProperty("--sidebar-width", `${width}px`);
        });
      };

      const handleEnd = () => {
        if (frame != null) window.cancelAnimationFrame(frame);
        sidebar?.style.setProperty("--sidebar-width", `${width}px`);
        setSidebarWidth(width);
        setIsResizingSidebar(false);
        handle.removeEventListener("pointermove", handleMove);
        handle.removeEventListener("pointerup", handleEnd);
        handle.removeEventListener("pointercancel", handleEnd);
      };

      handle.addEventListener("pointermove", handleMove);
      handle.addEventListener("pointerup", handleEnd);
      handle.addEventListener("pointercancel", handleEnd);
    },
    [sidebarWidth, clampSidebarWidth]
  );

  const handleSelectDay = (dayNum: number | null) => {
    setSelectedDayFilter(dayNum);
    setSelectedId(null);
    setShowDetails(false);
    scrollSidebarToTop();
  };

  useEffect(() => {
    scrollSidebarToTop();
  }, [selectedId, showDetails, activeDayFilter, scrollSidebarToTop]);

  return (
    <div
      // Fills the window under the app nav (SiteHeader).
      className={`relative h-[calc(100dvh-var(--nav-height))] bg-ground font-body text-ink flex flex-col overflow-hidden ${
        isResizingSidebar ? "select-none cursor-col-resize" : ""
      }`}
    >
      {accessDenied && (
        <div className="absolute inset-0 z-50 flex items-center justify-center bg-ground p-6">
          <div className="wp-state" role="alert" style={{ maxWidth: "26rem" }}>
            <h1 className="wp-h3" style={{ marginBottom: "var(--space-2)" }}>
              You don&apos;t have access to this trip
            </h1>
            <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)", marginBottom: "var(--space-5)" }}>
              It may have been deleted, or you may no longer be on it. Ask the owner to invite you again.
            </p>
            <Button onClick={handleBack}>Back to My Trips</Button>
          </div>
        </div>
      )}

      {/* Top Navigation Header */}
      <PlanningHeader
        tripTitle={currentTripTitle}
        canEditTitle={canEditPlan}
        onRenameTrip={handleRenameTrip}
        tripType={loadedTrip?.tripType ?? tripType}
        stopCount={locations.length}
        saveStatus={currentSaveStatus}
        isLoading={activeLoading}
        tempUnit={activeTempUnit}
        onTempUnitChange={handleTempUnitChange}
        onBack={handleBack}
        onShare={handleShare}
        onMembers={myRole ? () => setIsMembersOpen(true) : undefined}
        role={myRole === "owner" || myRole === "editor" ? myRole : null}
        viewers={viewers}
        regenerateHref={tripId && canEditMustVisit ? `/trips/create?edit=${encodeURIComponent(tripId)}` : null}
        locationSharing={
          tripId && myRole
            ? { enabled: locationSharing.enabled, status: locationSharing.status, onToggle: locationSharing.toggle }
            : null
        }
        startDate={tripStartDate}
        endDate={tripEndDate}
        canEditDates={canEditPlan}
        isUpdatingDates={isUpdatingDates}
        onConfirmDates={handleDatesChange}
        onDateValidationError={(err) => {
          if (err) {
            showEditError(err);
          } else {
            setEditError(null);
          }
        }}
      />

      {/* Main Workspace */}
      <main className="flex-1 min-h-0 flex flex-col lg:flex-row">
        {/* Left Stops & Suggestions Sidebar (Resizable on desktop) */}
        <aside
          ref={sidebarRef}
          style={{ "--sidebar-width": `${sidebarWidth}px` } as React.CSSProperties}
          className={`relative order-2 lg:order-1 w-full lg:w-[var(--sidebar-width)] h-1/2 lg:h-full shrink-0 bg-panel border-t lg:border-t-0 lg:border-r border-border flex flex-col z-10 min-w-0 ${
            // Follows the pointer exactly while dragged; eases into place when reset or nudged with the keys.
            isResizingSidebar
              ? "will-change-[width]"
              : "motion-safe:transition-[width] motion-safe:duration-200 motion-safe:ease-out"
          }`}
        >
          {/* Drag-to-resize handle on right edge of left sidebar */}
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize left sidebar"
            aria-valuemin={MIN_SIDEBAR_WIDTH}
            aria-valuemax={MAX_SIDEBAR_WIDTH}
            aria-valuenow={sidebarWidth}
            tabIndex={0}
            title="Drag to resize sidebar (double-click to reset)"
            onPointerDown={handleStartResizeSidebar}
            onDoubleClick={() => setSidebarWidth(DEFAULT_SIDEBAR_WIDTH)}
            onKeyDown={(event) => {
              if (event.key === "ArrowLeft") {
                event.preventDefault();
                setSidebarWidth((w) => clampSidebarWidth(w - 24));
              } else if (event.key === "ArrowRight") {
                event.preventDefault();
                setSidebarWidth((w) => clampSidebarWidth(w + 24));
              }
            }}
            className={`hidden lg:flex absolute top-0 -right-1.5 bottom-0 w-3 z-30 cursor-col-resize items-center justify-center group focus:outline-none touch-none`}
          >
            <div
              className={`h-full w-0.5 transition-colors ${
                isResizingSidebar ? "bg-amber" : "bg-transparent group-hover:bg-amber/60 group-focus-visible:bg-amber"
              }`}
            />
            <div
              className={`absolute flex flex-col items-center justify-center gap-0.5 h-9 w-3.5 rounded-full border shadow-xs transition-all ${
                isResizingSidebar
                  ? "bg-amber text-white border-amber scale-105"
                  : "bg-panel text-muted border-border group-hover:border-amber group-hover:text-amber"
              }`}
            >
              <span className="w-0.5 h-3 rounded-full bg-current opacity-80" />
            </div>
          </div>

          {/* Calendar Dates Navigation Row at top of sidebar */}
          <DayNavigationRow
            dayItems={dayNavItems}
            selectedDay={activeDayFilter}
            onSelectDay={handleSelectDay}
          />

          {showDetails && (
            <div className="px-5 py-3 border-b border-border shrink-0">
              <button
                onClick={() => {
                  setSelectedId(null);
                  setShowDetails(false);
                  scrollSidebarToTop();
                }}
                className="flex items-center gap-2 text-xs font-semibold text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer transition-colors"
              >
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                >
                  <path d="M13 8H3M7 4 3 8l4 4" />
                </svg>
                Back to all {locations.length} stops
              </button>
            </div>
          )}

          {editError && (
            <div
              className="mx-5 mt-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2.5 text-xs text-red-700 font-medium flex items-start justify-between gap-2 shadow-2xs"
              role="alert"
            >
              <div className="flex items-start gap-2 min-w-0">
                <svg
                  className="shrink-0 mt-0.5 text-red-600"
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                >
                  <circle cx="8" cy="8" r="6.5" />
                  <path d="M8 4.5v4M8 11h.01" />
                </svg>
                <span className="leading-snug">{editError}</span>
              </div>
              <button
                type="button"
                onClick={() => setEditError(null)}
                aria-label="Dismiss error"
                className="text-red-700/70 hover:text-red-700 bg-transparent border-0 p-0.5 cursor-pointer shrink-0 leading-none"
              >
                ✕
              </button>
            </div>
          )}

          {editWarning && !editError && (
            <div
              className="mx-5 mt-3 rounded-lg border border-amber/50 bg-amber/10 px-3 py-2.5 text-xs text-amber-800 dark:text-amber font-medium flex items-start justify-between gap-2 shadow-2xs"
              role="status"
            >
              <div className="flex items-start gap-2 min-w-0">
                <svg
                  className="shrink-0 mt-0.5 text-amber"
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                >
                  <path d="M8 2.2 14.5 13.5H1.5L8 2.2Z" strokeLinejoin="round" />
                  <path d="M8 6.5v3.2M8 11.6h.01" strokeLinecap="round" />
                </svg>
                <span className="leading-snug">{editWarning}</span>
              </div>
              <button
                type="button"
                onClick={() => setEditWarning(null)}
                aria-label="Dismiss warning"
                className="text-amber/70 hover:text-amber bg-transparent border-0 p-0.5 cursor-pointer shrink-0 leading-none"
              >
                ✕
              </button>
            </div>
          )}

          {notice && !editError && !editWarning && (
            <div
              className="mx-5 mt-4 rounded border border-amber/30 bg-amber/10 px-3 py-2 text-sm text-amber font-medium"
              role="status"
            >
              {notice}
            </div>
          )}

          <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-5 py-4">
            {activeLoading ? (
              <div className="space-y-3" aria-label="Loading trip locations">
                {[0, 1, 2].map((item) => (
                  <div key={item} className="h-28 rounded-md bg-surface animate-pulse" />
                ))}
              </div>
            ) : activeError ? (
              <div className="rounded-md border border-border bg-surface p-5 text-center">
                <p className="text-sm font-semibold">Trip locations could not be loaded</p>
                <p className="text-xs text-muted mt-2">{activeError}</p>
                {onRetryLocations && (
                  <button
                    onClick={onRetryLocations}
                    className="mt-4 rounded bg-amber px-3 py-2 text-xs font-semibold text-white border-0 cursor-pointer"
                  >
                    Try again
                  </button>
                )}
              </div>
            ) : !showDetails ? (
              <div className="space-y-4">
                {placing && (
                  <div
                    className="rounded-xl px-3.5 py-2.5 bg-amber text-white flex items-center justify-between gap-3 shadow-sm"
                    role="status"
                  >
                    <p className="text-xs font-semibold min-w-0">
                      Choose where to add <span className="underline">{placing.name}</span>
                      <span className="block font-normal opacity-90">
                        {placingNear[0]
                          ? `Closest to ${placingNear[0].visit.name} (Day ${placingNear[0].visit.dayNumber ?? 1}, ${milesLabel(placingNear[0].distanceKm)}). `
                          : ""}
                        Click a spot below. Esc cancels.
                      </span>
                    </p>
                    <button
                      type="button"
                      onClick={() => setPlacing(null)}
                      className="rounded-md bg-white/20 hover:bg-white/30 px-2.5 py-1 text-xs font-semibold text-white border-0 cursor-pointer shrink-0"
                    >
                      Cancel
                    </button>
                  </div>
                )}

                {mustVisitContext && (
                  <section className="rounded-xl border border-border bg-surface/40 p-3">
                    <button
                      type="button"
                      onClick={() => setIsMustVisitOpen((open) => !open)}
                      className="w-full flex items-center justify-between gap-2 bg-transparent border-0 p-0 cursor-pointer text-left"
                      aria-expanded={isMustVisitOpen}
                    >
                      <span>
                        <span className="block font-display text-sm font-bold text-ink">★ Must-visit places</span>
                        <span className="block text-[11px] text-muted mt-0.5">
                          {savedMustVisit.length > 0
                            ? `${savedMustVisit.length} always kept in your plan`
                            : "Places you already know you want to visit"}
                        </span>
                      </span>
                      <span className="text-xs font-semibold text-amber">{isMustVisitOpen ? "Hide" : "Edit"}</span>
                    </button>
                    {isMustVisitOpen && (
                      <div className="mt-3">
                        <MustVisitPicker
                          key={mustVisitQuery ?? ""}
                          initialQuery={mustVisitQuery ?? undefined}
                          id="trip-must-visit"
                          context={mustVisitContext}
                          value={savedMustVisit}
                          onChange={(next) => void handleMustVisitChange(next)}
                          disabled={!canEditMustVisit || mustVisitSaving}
                        />
                        {mustVisitSaving && (
                          <p className="text-[11px] text-muted mt-2">Saving and replanning your itinerary…</p>
                        )}
                        {!canEditMustVisit && (
                          <p className="text-[11px] text-muted mt-2">Only the trip&apos;s owner and editors can change these.</p>
                        )}
                        {mustVisitError && <p className="text-xs text-red-600 mt-2">{mustVisitError}</p>}
                      </div>
                    )}
                  </section>
                )}

                <section className="rounded-xl border border-border bg-surface/40 p-3">
                  <button
                    type="button"
                    onClick={() => setIsExcludedOpen((open) => !open)}
                    className="w-full flex items-center justify-between gap-2 bg-transparent border-0 p-0 cursor-pointer text-left"
                    aria-expanded={isExcludedOpen}
                  >
                    <span>
                      <span className="block font-display text-sm font-bold text-ink flex items-center gap-1.5">
                        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-muted shrink-0">
                          <path d="M4 4l8 8M12 4l-8 8" />
                        </svg>
                        <span>Locations & Activities to Not Suggest</span>
                      </span>
                      <span className="block text-[11px] text-muted mt-0.5">
                        {excludedLocations.length > 0
                          ? `${excludedLocations.length} place${excludedLocations.length === 1 ? "" : "s"} or activit${excludedLocations.length === 1 ? "y" : "ies"} excluded from suggestions`
                          : "Places, activities, or cities to avoid suggesting on this trip"}
                      </span>
                      {(!loadedTrip?.preferences?.excludedLocations || loadedTrip.preferences.excludedLocations.length === 0) &&
                        profile?.preferences?.excludedLocations &&
                        profile.preferences.excludedLocations.length > 0 &&
                        excludedLocations.length > 0 && (
                          <span className="block text-[10px] text-[#8a5b12] font-medium mt-1">
                            ✨ Auto-filled from your profile preferences
                          </span>
                      )}
                    </span>
                    <span className="text-xs font-semibold text-amber">{isExcludedOpen ? "Hide" : "Edit"}</span>
                  </button>
                  {isExcludedOpen && (
                    <div className="mt-3">
                      <LocationMultiPicker
                        label="Add location or activity to not suggest"
                        placeholder="Search places, activities, or cities to avoid..."
                        places={excludedLocations}
                        onAddPlace={handleAddExcludedLocation}
                        onRemovePlace={handleRemoveExcludedLocation}
                        disabled={!canEditMustVisit || excludedSaving}
                      />
                      {excludedSaving && (
                        <p className="text-[11px] text-muted mt-2">Saving and updating suggestions…</p>
                      )}
                      {!canEditMustVisit && (
                        <p className="text-[11px] text-muted mt-2">Only the trip&apos;s owner and editors can change these.</p>
                      )}
                      {excludedError && <p className="text-xs text-red-600 mt-2">{excludedError}</p>}
                    </div>
                  )}
                </section>

                {planBudget && (
                  <BudgetTracker
                    summary={planBudget}
                    visits={locations}
                    onChangeBudget={canEditMustVisit ? handleBudgetChange : undefined}
                    hasEdits={editedByHand}
                    tripId={tripId}
                    originCity={loadedTrip?.startingCity}
                    destinationCity={loadedTrip?.primaryDestination}
                    startDate={tripStartDate}
                    endDate={tripEndDate}
                    preferredAirline={loadedTrip?.preferences?.preferredAirline ?? profile?.preferences?.preferredAirline}
                  />
                )}

                {visibleDayGroups.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border p-8 text-center bg-surface/30 my-4">
                    <p className="text-sm font-semibold text-ink">
                      {selectedDayFilter !== null
                        ? `No itinerary stops for Day ${selectedDayFilter}`
                        : "No itinerary stops yet"}
                    </p>
                    {selectedDayFilter !== null ? (
                      <button
                        onClick={() => setSelectedDayFilter(null)}
                        className="mt-2 text-xs font-semibold text-amber hover:underline bg-transparent border-0 cursor-pointer"
                      >
                        View all days
                      </button>
                    ) : (
                      <p className="text-xs text-muted mt-1 max-w-xs mx-auto">
                        Build a trip from the create page or select stops from suggested detours.
                      </p>
                    )}
                  </div>
                ) : (
                  visibleDayGroups.map((dayGroup) => {
                    const isFiltered = activeDayFilter === dayGroup.dayNumber;
                    return (
                      <section
                        key={`day-${dayGroup.dayNumber}`}
                        id={`plan-day-${dayGroup.dayNumber}`}
                        className="rounded-xl border border-border/70 bg-surface/30 p-2 space-y-3 scroll-mt-4 min-w-0 overflow-hidden"
                      >
                        {/* Sticky header for each day with increased height, day traversal controls, and weather below title */}
                        <header
                          onDragOver={(event) => dragOverSlot(event, dayGroup.dayNumber, 0)}
                          onDrop={dropOnSlot}
                          onClick={() => handleSelectDay(isFiltered ? null : dayGroup.dayNumber)}
                          role="button"
                          tabIndex={0}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              handleSelectDay(isFiltered ? null : dayGroup.dayNumber);
                            }
                          }}
                          aria-label={`${dayGroup.dayTitle}: ${
                            isFiltered ? "Click to view all days" : "Click to focus Day " + dayGroup.dayNumber
                          }`}
                          className={`sticky top-0 z-10 bg-panel/95 backdrop-blur-md rounded-xl p-3.5 sm:p-4 border shadow-xs flex flex-col gap-2 min-h-[72px] justify-center transition-all cursor-pointer hover:border-amber/50 w-full min-w-0 overflow-hidden ${
                            dragging && dropAt?.dayNumber === dayGroup.dayNumber && dropAt.index === 0
                              ? "border-amber"
                              : isFiltered
                                ? "border-amber/60 bg-amber/[0.04] ring-1 ring-amber/20"
                                : "border-border/80"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-3 min-w-0">
                            <div className="min-w-0 flex items-center gap-2">
                              <div className="min-w-0">
                                <h2 className="font-display text-sm font-bold text-ink leading-tight truncate">
                                  {dayGroup.dayTitle}
                                </h2>
                                {dayGroup.dayDate && (
                                  <p className="text-[11px] text-muted truncate mt-0.5 font-medium">
                                    {dayGroup.dayDate}
                                  </p>
                                )}
                              </div>
                            </div>

                            <span className="rounded-full bg-surface px-2.5 py-1 text-[11px] font-semibold text-muted shrink-0 border border-border/50">
                              {dayGroup.totalStops} {dayGroup.totalStops === 1 ? "stop" : "stops"}
                            </span>
                          </div>

                          {/* Weather of the day sitting below the day numbering title */}
                          <div className={isFiltered ? "w-full min-w-0 overflow-hidden" : "flex items-center gap-2 flex-wrap min-w-0"}>
                            <DayWeatherTile
                              weather={dayGroup.dayWeather}
                              variant={isFiltered ? "detailed" : "compact"}
                              unit={activeTempUnit}
                            />
                            {!isFiltered && dayGroup.dayWeather?.condition && (
                              <span className="text-xs text-muted font-medium capitalize hidden sm:inline">
                                {dayGroup.dayWeather.condition}
                              </span>
                            )}
                          </div>
                        </header>

                        {/* Activity tiles for this day, with a slot before, between and after them to add a place,
                            and drag and drop to rearrange them (also across days). */}
                        <div
                          className="flex flex-col"
                          onDragOver={(event) =>
                            dayGroup.locations.length === 0 && dragOverSlot(event, dayGroup.dayNumber, 0)
                          }
                          onDrop={dropOnSlot}
                        >
                          {dayGroup.locations.map((location, position) => {
                            const stopIndex = locations.findIndex((loc) => loc.id === location.id);
                            const displayTimeWindow =
                              location.timeWindow ||
                              formatTimeWindow(location.startTime, location.endTime) ||
                              (location.status && location.status.includes(":") ? location.status : null);
                            const displayAddress = formatShortAddress(
                              location.formattedAddress || location.formatted_address,
                              location.name
                            );
                            const isDragged = dragging?.kind === "visit" && dragging.id === location.id;

                            return (
                              <React.Fragment key={location.id}>
                                {renderSlot(dayGroup, position)}
                                <article
                                  id={`plan-visit-${location.id}`}
                                  onClick={() => selectLocation(location)}
                                  draggable={canEditPlan && editingTimeId !== location.id}
                                  onDragStart={(event) => {
                                    event.dataTransfer.setData("text/plain", location.id);
                                    event.dataTransfer.effectAllowed = "move";
                                    setDragging({ kind: "visit", id: location.id });
                                  }}
                                  onDragEnd={endDrag}
                                  onDragOver={(event) => {
                                    // The top half of a card drops before it, the bottom half after it.
                                    const box = event.currentTarget.getBoundingClientRect();
                                    const after = event.clientY > box.top + box.height / 2;
                                    dragOverSlot(
                                      event,
                                      dayGroup.dayNumber,
                                      landingIndex(dayGroup.locations, position + (after ? 1 : 0))
                                    );
                                  }}
                                  onDrop={dropOnSlot}
                                  className={`group rounded-xl border bg-panel hover:border-amber/60 cursor-pointer transition-all shadow-sm p-3.5 flex flex-col gap-2.5 overflow-hidden ${
                                    isDragged ? "opacity-40" : ""
                                  } ${
                                    nearRank(location.id) === 0
                                      ? "border-amber ring-2 ring-amber/40"
                                      : nearRank(location.id) > 0
                                        ? "border-amber/60"
                                        : "border-border"
                                  }`}
                                >
                                  {placing && nearRank(location.id) >= 0 && (
                                    <p className="-mt-1 text-[11px] font-semibold text-amber">
                                      {nearRank(location.id) === 0 ? "Closest" : "Also nearby"} ·{" "}
                                      {milesLabel(placingNear[nearRank(location.id)].distanceKm)} from {placing.name}
                                    </p>
                                  )}
                                  {/* Header: drag handle, stop number, the full name (up to two lines), and the edit controls */}
                                  <div className="flex items-start justify-between gap-2.5">
                                    <div className="flex items-start gap-2 min-w-0 flex-1">
                                      {canEditPlan && (
                                        <span
                                          className="text-muted/70 group-hover:text-muted cursor-grab active:cursor-grabbing pt-1 shrink-0 select-none"
                                          title="Drag to move"
                                          aria-hidden="true"
                                        >
                                          <svg width="10" height="16" viewBox="0 0 10 16" fill="currentColor">
                                            <circle cx="2.5" cy="3" r="1.3" />
                                            <circle cx="7.5" cy="3" r="1.3" />
                                            <circle cx="2.5" cy="8" r="1.3" />
                                            <circle cx="7.5" cy="8" r="1.3" />
                                            <circle cx="2.5" cy="13" r="1.3" />
                                            <circle cx="7.5" cy="13" r="1.3" />
                                          </svg>
                                        </span>
                                      )}
                                      <span className="w-6 h-6 rounded-full bg-surface text-ink flex items-center justify-center text-xs font-bold shrink-0 border border-border/80">
                                        {stopIndex + 1}
                                      </span>
                                      <h3 className="font-display font-semibold text-sm text-ink leading-snug line-clamp-2 pt-0.5 group-hover:text-amber transition-colors">
                                        {location.name}
                                      </h3>
                                    </div>

                                    {canEditPlan && (
                                      <div className="flex items-center gap-0.5 shrink-0" onClick={(event) => event.stopPropagation()}>
                                        <button
                                          type="button"
                                          onClick={() => nudge(location, -1)}
                                          disabled={stopIndex === 0}
                                          className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer rounded hover:bg-surface transition-colors disabled:opacity-30 disabled:cursor-default"
                                          aria-label={`Move ${location.name} earlier`}
                                          title="Move earlier"
                                        >
                                          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
                                            <path d="M4 10l4-4 4 4" />
                                          </svg>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => nudge(location, 1)}
                                          disabled={stopIndex === locations.length - 1}
                                          className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer rounded hover:bg-surface transition-colors disabled:opacity-30 disabled:cursor-default"
                                          aria-label={`Move ${location.name} later`}
                                          title="Move later"
                                        >
                                          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
                                            <path d="M4 6l4 4 4-4" />
                                          </svg>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => handleEditLocation(location)}
                                          className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer rounded hover:bg-surface transition-colors"
                                          aria-label={`Change the time of ${location.name}`}
                                          title="Change the time"
                                        >
                                          <svg width="14" height="14" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
                                            <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                                          </svg>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => void excludeFromTrip(location)}
                                          className="text-muted hover:text-red-600 bg-transparent border-0 p-1 cursor-pointer rounded hover:bg-surface transition-colors"
                                          aria-label={`Remove ${location.name}`}
                                          title={location.mustVisit ? "Must-visit places stay in the plan" : "Remove from the plan"}
                                        >
                                          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
                                            <path d="M4 4l8 8M12 4l-8 8" />
                                          </svg>
                                        </button>
                                      </div>
                                    )}
                                  </div>

                                  {/* Below header: Picture on the bottom left, details on the right */}
                                  <div className="flex items-stretch gap-3 min-h-[92px]">
                                    <PlaceImage
                                      name={location.name}
                                      lat={getNormalizedCoords(location)?.lat}
                                      lng={getNormalizedCoords(location)?.lng}
                                      imageUrl={location.imageUrl}
                                      stored={location}
                                      priority={stopIndex < 6}
                                      className="w-28 h-24 shrink-0 rounded-lg border border-border/50"
                                      imgClassName="transition-transform duration-300 group-hover:scale-105"
                                    />

                                    <div className="min-w-0 flex-1 flex flex-col justify-between py-0.5">
                                      <div>
                                        <div className="flex items-center gap-2 flex-wrap text-xs text-muted">
                                          {location.nights != null && location.nights > 0 && (
                                            <span>
                                              {location.nights} {location.nights === 1 ? "night" : "nights"} stay
                                            </span>
                                          )}
                                          {location.rating != null && (
                                            <span className="flex items-center gap-0.5 text-xs text-amber font-semibold">
                                              ★ {location.rating.toFixed(1)}
                                              {location.userRatingsTotal ? (
                                                <span className="text-muted font-normal text-[11px]">
                                                  ({location.userRatingsTotal > 1000
                                                    ? `${(location.userRatingsTotal / 1000).toFixed(1)}k`
                                                    : location.userRatingsTotal})
                                                </span>
                                              ) : null}
                                            </span>
                                          )}
                                        </div>

                                        {displayAddress && (
                                          <p className="text-[11px] text-muted truncate mt-1">
                                            {displayAddress}
                                          </p>
                                        )}
                                      </div>

                                      {/* Prominently show Date, Time Window, Cost, Weather, and Type Badges */}
                                      <div className="mt-auto pt-2 flex items-center gap-2 flex-wrap">
                                        {editingTimeId === location.id ? (
                                          <TimeRangeEditor
                                            start={location.startTime?.slice(0, 5) || "09:00"}
                                            end={
                                              location.endTime?.slice(0, 5) ||
                                              `${String(Math.min(23, Math.floor((toMinutes(location.startTime) ?? 540) / 60) + 1)).padStart(2, "0")}:00`
                                            }
                                            date={resolveIsoDateForDay(
                                              location.dayNumber ?? dayGroup.dayNumber,
                                              editDays,
                                              tripStartDate,
                                              location.planDate
                                            )}
                                            dayNumber={location.dayNumber ?? dayGroup.dayNumber}
                                            days={editDays}
                                            tripStartDate={tripStartDate}
                                            tripEndDate={tripEndDate}
                                            activityName={location.name}
                                            focusField={editingFocusField}
                                            error={timeEditorError}
                                            onDateWarning={(msg) => {
                                              if (msg) showEditWarning(msg);
                                            }}
                                            onSave={(start, end, targetDay, targetDate) =>
                                              saveTimes(location.id, start, end, targetDay, targetDate)
                                            }
                                            onCancel={() => {
                                              setTimeEditorError(null);
                                              setEditingTimeId(null);
                                            }}
                                          />
                                        ) : (
                                          <>
                                            {canEditPlan && (
                                              <button
                                                type="button"
                                                onClick={(event) => {
                                                  event.stopPropagation();
                                                  setTimeEditorError(null);
                                                  setEditingFocusField("date");
                                                  setEditingTimeId(location.id);
                                                }}
                                                title="Change the date via calendar"
                                                aria-label={`Change the date of ${location.name}`}
                                                className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-0.5 text-[11px] font-semibold text-ink border border-border/80 cursor-pointer hover:border-amber hover:text-amber transition-colors"
                                              >
                                                <svg
                                                  width="11"
                                                  height="11"
                                                  viewBox="0 0 16 16"
                                                  fill="none"
                                                  stroke="currentColor"
                                                  strokeWidth="1.7"
                                                  strokeLinecap="round"
                                                  strokeLinejoin="round"
                                                >
                                                  <rect x="2" y="3" width="12" height="11" rx="2" />
                                                  <path d="M2 6.5h12M5.5 1.5v3M10.5 1.5v3" />
                                                </svg>
                                                <span>
                                                  {formatIsoDateDisplay(
                                                    resolveIsoDateForDay(
                                                      location.dayNumber ?? dayGroup.dayNumber,
                                                      editDays,
                                                      tripStartDate,
                                                      location.planDate
                                                    )
                                                  ).replace(/,\s*\d{4}$/, "") || `Day ${location.dayNumber ?? dayGroup.dayNumber}`}
                                                </span>
                                              </button>
                                            )}
                                            {displayTimeWindow && (
                                              <button
                                                type="button"
                                                disabled={!canEditPlan}
                                                onClick={(event) => {
                                                  event.stopPropagation();
                                                  setTimeEditorError(null);
                                                  setEditingFocusField("time");
                                                  setEditingTimeId(location.id);
                                                }}
                                                title={canEditPlan ? "Change the date or time" : undefined}
                                                className="inline-flex items-center gap-1 rounded-md bg-amber/10 px-2 py-0.5 text-[11px] font-semibold text-amber border border-amber/20 cursor-pointer enabled:hover:bg-amber/20 disabled:cursor-default"
                                              >
                                                <svg
                                                  width="11"
                                                  height="11"
                                                  viewBox="0 0 16 16"
                                                  fill="none"
                                                  stroke="currentColor"
                                                  strokeWidth="2"
                                                >
                                                  <circle cx="8" cy="8" r="7" />
                                                  <path d="M8 4v4l2.5 2.5" />
                                                </svg>
                                                <span>{displayTimeWindow}</span>
                                              </button>
                                            )}
                                          </>
                                        )}
                                        {location.type && (
                                          <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-muted font-medium border border-border/40">
                                            {location.type}
                                          </span>
                                        )}
                                        <CostBadge visit={location} />
                                        <ActivityWeatherTile
                                          weather={location.weather}
                                          dayWeather={dayGroup.dayWeather}
                                          startTime={location.startTime}
                                          endTime={location.endTime}
                                          variant="pill"
                                          unit={activeTempUnit}
                                        />
                                        {location.mustVisit && (
                                          <span
                                            className="rounded-md bg-amber/10 text-amber border border-amber/30 px-2 py-0.5 text-[11px] font-semibold"
                                            title="On your must-visit list"
                                          >
                                            ★ Must-visit
                                          </span>
                                        )}
                                      </div>
                                    </div>
                                  </div>
                                </article>
                              </React.Fragment>
                            );
                          })}
                          {renderSlot(dayGroup, dayGroup.locations.length)}
                        </div>
                      </section>
                    );
                  })
                )}
              </div>
            ) : selectedLocation ? (
              <div className="space-y-4">
                {/* Selected Stop Card */}
                <section className="rounded-xl border border-border overflow-hidden bg-panel shadow-sm">
                  <div className="relative">
                    <PlaceImage
                      key={selectedLocation.id}
                      name={selectedLocation.name}
                      lat={getNormalizedCoords(selectedLocation)?.lat}
                      lng={getNormalizedCoords(selectedLocation)?.lng}
                      imageUrl={selectedLocation.imageUrl}
                      stored={selectedLocation}
                      priority
                      className="h-40 w-full"
                    />
                    <span className="absolute top-2 left-2 rounded bg-panel/95 px-2 py-1 text-xs font-semibold text-amber shadow-sm">
                      Stop {selectedIndex + 1}
                    </span>
                  </div>

                  <div className="p-4">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <h2 className="font-display text-lg font-bold leading-tight">
                          {selectedLocation.name}
                        </h2>
                        {selectedLocation.description && (
                          <p className="text-xs text-muted mt-1.5 leading-relaxed">
                            {selectedLocation.description}
                          </p>
                        )}
                        {selectedLocation.estimatedCostUsd != null && (
                          <p className="text-xs text-muted mt-1.5 flex items-center gap-1.5">
                            <CostBadge visit={selectedLocation} />
                            <span>{selectedLocation.costNote ?? "Estimated cost for one traveler"}</span>
                          </p>
                        )}
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {canEditPlan && (
                          <button
                            type="button"
                            onClick={() => {
                              void excludeFromTrip(selectedLocation);
                              setSelectedId(null);
                              setShowDetails(false);
                            }}
                            className="text-xs border rounded-lg px-2.5 py-1 font-medium transition-colors cursor-pointer flex items-center gap-1.5 text-muted hover:text-red-600 bg-surface hover:bg-surface/80 border-border"
                            aria-label={`Remove ${selectedLocation.name}`}
                            title={selectedLocation.mustVisit ? "Must-visit places stay in the plan" : "Remove from the plan"}
                          >
                            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                              <path d="M4 4l8 8M12 4l-8 8" />
                            </svg>
                            <span>Remove</span>
                          </button>
                        )}
                        <button
                          onClick={() => handleEditLocation(selectedLocation)}
                          hidden={!canEditPlan}
                          className="text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer shrink-0"
                          aria-label={`Change the date or time of ${selectedLocation.name}`}
                          title="Change the date or time"
                        >
                          <svg
                            width="15"
                            height="15"
                            viewBox="0 0 20 20"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.5"
                          >
                            <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                          </svg>
                        </button>
                      </div>
                    </div>

                    {(selectedLocation.nights != null ||
                      selectedLocation.type ||
                      selectedLocation.status ||
                      selectedLocation.timeWindow ||
                      selectedLocation.startTime ||
                      selectedLocation.dayNumber != null) && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4 pt-3 border-t border-border">
                        {selectedLocation.dayNumber != null && (
                          <div>
                            <p className="text-xs text-muted">Day &amp; Date</p>
                            <p className="text-xs font-semibold mt-0.5">
                              Day {selectedLocation.dayNumber}
                              {(() => {
                                const iso = resolveIsoDateForDay(
                                  selectedLocation.dayNumber,
                                  editDays,
                                  tripStartDate,
                                  selectedLocation.planDate
                                );
                                return iso ? ` · ${formatIsoDateDisplay(iso).replace(/,\s*\d{4}$/, "")}` : "";
                              })()}
                            </p>
                            {canEditPlan && editingTimeId !== selectedLocation.id && (
                              <button
                                type="button"
                                onClick={() => {
                                  setTimeEditorError(null);
                                  setEditingFocusField("date");
                                  setEditingTimeId(selectedLocation.id);
                                }}
                                className="mt-0.5 inline-flex items-center gap-1 text-[11px] font-semibold text-muted hover:text-amber bg-transparent border-0 p-0 cursor-pointer"
                              >
                                <svg
                                  width="11"
                                  height="11"
                                  viewBox="0 0 16 16"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="1.7"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                >
                                  <rect x="2" y="3" width="12" height="11" rx="2" />
                                  <path d="M2 6.5h12M5.5 1.5v3M10.5 1.5v3" />
                                </svg>
                                <span>Change date</span>
                              </button>
                            )}
                          </div>
                        )}
                        {(selectedLocation.timeWindow || selectedLocation.startTime) && (
                          <div>
                            <p className="text-xs text-muted">Time Window</p>
                            <p className="text-xs font-semibold text-amber mt-0.5 flex items-center gap-1">
                              <svg
                                width="11"
                                height="11"
                                viewBox="0 0 16 16"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="2"
                              >
                                <circle cx="8" cy="8" r="7" />
                                <path d="M8 4v4l2.5 2.5" />
                              </svg>
                              <span>
                                {selectedLocation.timeWindow ||
                                  formatTimeWindow(selectedLocation.startTime, selectedLocation.endTime)}
                              </span>
                            </p>
                            {canEditPlan && editingTimeId !== selectedLocation.id && (
                              <button
                                type="button"
                                onClick={() => {
                                  setTimeEditorError(null);
                                  setEditingFocusField("time");
                                  setEditingTimeId(selectedLocation.id);
                                }}
                                className="mt-0.5 text-[11px] font-semibold text-muted hover:text-amber bg-transparent border-0 p-0 cursor-pointer"
                              >
                                Change time
                              </button>
                            )}
                          </div>
                        )}
                        {selectedLocation.nights != null && selectedLocation.nights > 0 && (
                          <div>
                            <p className="text-xs text-muted">Stay</p>
                            <p className="text-xs font-semibold mt-0.5">
                              {selectedLocation.nights}{" "}
                              {selectedLocation.nights === 1 ? "night" : "nights"}
                            </p>
                          </div>
                        )}
                        {selectedLocation.type && (
                          <div>
                            <p className="text-xs text-muted">Type</p>
                            <p className="text-xs font-semibold mt-0.5 truncate">
                              {selectedLocation.type}
                            </p>
                          </div>
                        )}
                      </div>
                    )}

                    {editingTimeId === selectedLocation.id && (
                      <div className="mt-3">
                        <TimeRangeEditor
                          start={selectedLocation.startTime?.slice(0, 5) || "09:00"}
                          end={selectedLocation.endTime?.slice(0, 5) || "10:30"}
                          date={resolveIsoDateForDay(
                            selectedLocation.dayNumber ?? 1,
                            editDays,
                            tripStartDate,
                            selectedLocation.planDate
                          )}
                          dayNumber={selectedLocation.dayNumber ?? 1}
                          days={editDays}
                          tripStartDate={tripStartDate}
                          tripEndDate={tripEndDate}
                          activityName={selectedLocation.name}
                          focusField={editingFocusField}
                          error={timeEditorError}
                          onDateWarning={(msg) => {
                            if (msg) showEditWarning(msg);
                          }}
                          onSave={(start, end, targetDay, targetDate) =>
                            saveTimes(selectedLocation.id, start, end, targetDay, targetDate)
                          }
                          onCancel={() => {
                            setTimeEditorError(null);
                            setEditingTimeId(null);
                          }}
                        />
                      </div>
                    )}

                    {/* Weather Forecast Section for Planned Time at Location */}
                    <div className="mt-4 pt-3 border-t border-border">
                      <ActivityWeatherTile
                        activityName={selectedLocation.name}
                        locationName={
                          selectedLocation.formattedAddress ||
                          selectedLocation.formatted_address ||
                          selectedLocation.address ||
                          undefined
                        }
                        time={
                          selectedLocation.timeWindow ||
                          formatTimeWindow(selectedLocation.startTime, selectedLocation.endTime) ||
                          selectedLocation.startTime ||
                          undefined
                        }
                        weather={selectedLocation.weather}
                        dayWeather={
                          selectedLocation.dayWeather ??
                          dayGroups.find((d) => d.dayNumber === (selectedLocation.dayNumber ?? 1))?.dayWeather
                        }
                        startTime={selectedLocation.startTime}
                        endTime={selectedLocation.endTime}
                        variant="detail"
                        unit={activeTempUnit}
                      />
                    </div>

                    <div className="mt-4 pt-3 border-t border-border">
                      <PlaceFacts
                        reasons={selectedLocation.reasons}
                        score={selectedLocation.score}
                        isMeal={selectedLocation.isMeal}
                        about={selectedLocation.about}
                        address={selectedLocation.address}
                        openingHours={selectedLocation.openingHours}
                        hoursSource={selectedLocation.hoursSource}
                        phone={selectedLocation.phone}
                        website={selectedLocation.website}
                        wikipediaUrl={selectedLocation.wikipediaUrl}
                      />
                    </div>
                  </div>
                </section>

                {selectedLocation?.mustVisit && (
                  <div className="rounded-lg border border-amber/30 bg-amber/10 p-3 text-xs text-amber font-medium">
                    ★ This is one of your must-visit places, so it stays in your plan. Remove it from your
                    must-visit places to swap it out.
                  </div>
                )}

                {/* Suggestions List */}
                <div className="flex items-end justify-between gap-3 pt-1">
                  <div>
                    <h2 className="font-display text-base font-bold">Suggested Swaps</h2>
                    <p className="text-xs text-muted">
                      {selectedLocation?.isMeal
                        ? "Other places to eat nearby, best matches first."
                        : "Similar places nearby, best matches first."}
                    </p>
                  </div>
                  {!suggestionsLoading && (
                    <span className="text-xs text-muted shrink-0 font-medium">
                      {suggestions.length} available
                    </span>
                  )}
                </div>

                {suggestionsLoading ? (
                  <div className="space-y-2" aria-label="Loading suggested swaps">
                    {[0, 1, 2].map((item) => (
                      <div key={item} className="h-24 rounded-md bg-surface animate-pulse" />
                    ))}
                  </div>
                ) : suggestionsError ? (
                  <div className="rounded-lg border border-border bg-surface p-3 text-xs text-muted">
                    {suggestionsError}
                  </div>
                ) : suggestions.length ? (
                  suggestions.map((suggestion) => (
                    <article
                      key={suggestion.id}
                      className="group flex rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
                    >
                      <PlaceImage
                        name={suggestion.name}
                        lat={getNormalizedCoords(suggestion)?.lat}
                        lng={getNormalizedCoords(suggestion)?.lng}
                        imageUrl={suggestion.imageUrl}
                        stored={suggestion}
                        className="w-24 shrink-0 self-stretch"
                        imgClassName="transition-transform duration-300 group-hover:scale-105"
                        showCredit={false}
                      />

                      <div className="min-w-0 flex-1 p-3">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <h3 className="font-display text-sm font-semibold leading-tight truncate">
                              {suggestion.name}
                            </h3>
                            <div className="flex items-center gap-2 mt-1">
                              {suggestion.matchLabel && (
                                <span className="text-xs font-semibold text-amber">
                                  {suggestion.matchLabel}
                                </span>
                              )}
                              {suggestion.travelTime && (
                                <span className="text-xs text-muted">
                                  {suggestion.travelTime}
                                </span>
                              )}
                              <CostBadge visit={suggestion} />
                              {suggestion.rating != null && (
                                <span className="text-xs text-amber font-semibold flex items-center gap-0.5">
                                  ★ {suggestion.rating.toFixed(1)}
                                </span>
                              )}
                            </div>
                            {suggestion.formattedAddress && (
                              <p className="text-[11px] text-muted truncate mt-0.5">
                                {suggestion.formattedAddress}
                              </p>
                            )}
                          </div>

                          {canEditPlan && (
                            <button
                              disabled={swappingId != null || Boolean(selectedLocation?.mustVisit)}
                              title={
                                selectedLocation?.mustVisit
                                  ? "This is a must-visit. Remove it from your must-visit places to swap it."
                                  : `Replace ${selectedLocation?.name ?? "this stop"} with ${suggestion.name}`
                              }
                              onClick={() => replaceLocation(suggestion)}
                              className="rounded-lg bg-amber/10 px-2.5 py-1 text-xs font-semibold text-amber border-0 cursor-pointer hover:bg-amber hover:text-white transition-colors shrink-0 disabled:opacity-50"
                            >
                              {swappingId === suggestion.id ? "Swapping…" : "Swap"}
                            </button>
                          )}
                        </div>

                        {canEditPlan && (
                          <div className="flex items-center justify-between gap-1.5 mt-2" role="group" aria-label={`Add ${suggestion.name} as well`}>
                            <div className="flex items-center gap-1.5">
                              <span className="text-[11px] text-muted">Keep this stop and add it</span>
                              <button
                                type="button"
                                disabled={swappingId != null}
                                onClick={() => addBesideSelected(suggestion, "before")}
                                className="rounded-md border border-border bg-transparent px-2 py-0.5 text-[11px] font-semibold text-ink cursor-pointer hover:border-amber hover:text-amber transition-colors disabled:opacity-50"
                              >
                                Before
                              </button>
                              <button
                                type="button"
                                disabled={swappingId != null}
                                onClick={() => addBesideSelected(suggestion, "after")}
                                className="rounded-md border border-border bg-transparent px-2 py-0.5 text-[11px] font-semibold text-ink cursor-pointer hover:border-amber hover:text-amber transition-colors disabled:opacity-50"
                              >
                                After
                              </button>
                            </div>
                            <button
                              type="button"
                              onClick={() => void excludeFromTrip(suggestion)}
                              className="text-[11px] text-muted hover:text-rose-600 bg-transparent border-0 px-1 py-0.5 cursor-pointer rounded hover:bg-surface transition-colors flex items-center gap-1"
                              title="Exclude from trip and avoid suggesting again"
                            >
                              <svg width="10" height="10" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                                <path d="M4 4l8 8M12 4l-8 8" />
                              </svg>
                              <span>Exclude</span>
                            </button>
                          </div>
                        )}

                        {suggestion.description && (
                          <p className="text-xs text-muted mt-2 leading-relaxed line-clamp-2">
                            {suggestion.description}
                          </p>
                        )}
                      </div>
                    </article>
                  ))
                ) : (
                  <div className="rounded-xl border border-border bg-surface p-4 text-center">
                    <p className="text-xs text-muted">
                      No swap suggestions are available for this stop.
                    </p>
                  </div>
                )}
              </div>
            ) : null}
          </div>

          <div className="hidden lg:flex shrink-0 border-t border-border p-4 items-center justify-between gap-3 bg-panel">
            <div>
              <p className="text-xs font-semibold">Route Updated</p>
              <p className="text-xs text-muted mt-0.5">{currentSaveStatus}</p>
            </div>
            <button
              onClick={handleViewCalendar}
              className="rounded-lg bg-ink text-white px-4 py-2 text-xs font-semibold border-0 cursor-pointer hover:bg-amber transition-colors"
            >
              View Calendar
            </button>
          </div>
        </aside>

        {/* Right Map Canvas Area with Overlays */}
        <PlanningMapArea
          locations={locations}
          selectedLocation={selectedLocation}
          previewLocation={viewingStop}
          onDismissPreview={() => setViewingStopId(null)}
          onSelectLocation={selectLocation}
          selectedDay={activeDayFilter}
          tripId={tripId}
          routeData={routeData}
          tripType={loadedTrip?.tripType ?? tripType}
          startCityName={loadedTrip?.startingCity}
          destinationCityName={loadedTrip?.primaryDestination}
          preferredAirline={loadedTrip?.preferences?.preferredAirline ?? profile?.preferences?.preferredAirline}
          startDate={tripStartDate}
          endDate={tripEndDate}
          isLoading={activeLoading}
          selfPosition={locationSharing.position}
          memberLocations={otherMemberLocations}
          renderMap={renderMap}
        >
          {/* Top right of the map: the trip assistant (Story 8) and Additional Activities as pills side by side.
              Opening one shows its card under the pills and collapses the other. */}
          {(additionalStops.length > 0 || (tripId && myRole)) && (
            <div className="absolute top-4 right-14 bottom-36 z-20 flex flex-col items-end gap-2 pointer-events-none [&>*]:pointer-events-auto">
              <div className="flex flex-wrap items-center justify-end gap-2">
                {tripId && myRole && (
                  <button
                    type="button"
                    onClick={() => {
                      setAssistantOpen((isOpen) => !isOpen);
                      setAssistantPlaceId(null);
                      setIsAddStopsOpen(false); // the two share this corner
                    }}
                    aria-pressed={assistantOpen}
                    className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold shadow-md backdrop-blur transition-all cursor-pointer group ${
                      assistantOpen
                        ? "border-amber bg-amber text-white"
                        : "border-border bg-panel/95 text-ink hover:border-amber/70 hover:bg-panel"
                    }`}
                    aria-label={assistantOpen ? "Close the trip assistant" : "Open the trip assistant"}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
                      className={`transition-transform group-hover:scale-110 ${assistantOpen ? "" : "text-amber"}`}>
                      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                    </svg>
                    <span>Ask about this trip</span>
                  </button>
                )}
                {additionalStops.length > 0 && !isAddStopsOpen && (
                  <button
                    onClick={() => {
                      setIsAddStopsOpen(true);
                      setAssistantOpen(false); // they share the right side of the map
                    }}
                    className="flex items-center gap-2 rounded-xl border border-border bg-panel/95 backdrop-blur px-3.5 py-2 text-xs font-semibold text-ink shadow-md hover:border-amber/70 hover:bg-panel transition-all cursor-pointer group"
                    aria-label="Expand additional activities menu"
                  >
                    <span className="w-2 h-2 rounded-full bg-amber group-hover:scale-125 transition-transform" />
                    <span>Additional Activities</span>
                    <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                      {additionalStops.length}
                    </span>
                    <svg
                      width="14"
                      height="14"
                      viewBox="0 0 16 16"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.5"
                    >
                      <path d="M6 4l4 4-4 4" />
                    </svg>
                  </button>
                )}
              </div>
              {additionalStops.length > 0 && isAddStopsOpen ? (
                <div className="w-80 sm:w-96 rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col min-h-0 max-h-full transition-all animate-in fade-in zoom-in-95 duration-150">
                  {/* Tile Header */}
                  <div className="p-3.5 border-b border-border flex items-center justify-between bg-surface/50">
                    <div className="min-w-0 pr-2">
                      <div className="flex items-center gap-1.5">
                        <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                        <h3 className="font-display text-sm font-bold text-ink truncate">
                          Additional Activities
                        </h3>
                        <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                          {additionalStops.length}
                        </span>
                      </div>
                      <p className="text-[11px] text-muted truncate mt-0.5">
                        Extra activities to add to your plan
                      </p>
                    </div>

                    <button
                      onClick={() => {
                        setIsAddStopsOpen(false);
                        setViewingStopId(null);
                      }}
                      className="text-muted hover:text-ink p-1.5 rounded-lg hover:bg-surface transition-colors cursor-pointer shrink-0"
                      aria-label="Collapse additional activities menu"
                      title="Collapse menu"
                    >
                      <svg
                        width="15"
                        height="15"
                        viewBox="0 0 16 16"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.5"
                      >
                        <path d="M4 6l4 4 4-4" />
                      </svg>
                    </button>
                  </div>

                  {viewingStop ? (
                    /* One suggested stop, up close: what it is and how to reach it, before adding it */
                    <div className="overflow-y-auto min-h-0">
                      <div className="relative">
                        <PlaceImage
                          key={viewingStop.id}
                          name={viewingStop.name}
                          lat={getNormalizedCoords(viewingStop)?.lat}
                          lng={getNormalizedCoords(viewingStop)?.lng}
                          imageUrl={viewingStop.imageUrl}
                          stored={viewingStop}
                          priority
                          className="h-40 w-full"
                        />
                        <button
                          type="button"
                          onClick={() => setViewingStopId(null)}
                          className="absolute top-2 left-2 rounded-md bg-panel/95 px-2 py-1 text-xs font-semibold text-ink border-0 shadow-sm cursor-pointer hover:text-amber"
                        >
                          ← All suggestions
                        </button>
                      </div>
                      <div className="p-3.5 space-y-3">
                        <div>
                          <h4 className="font-display text-base font-bold leading-tight text-ink">{viewingStop.name}</h4>
                          <div className="flex items-center gap-2 flex-wrap mt-1 text-[11px]">
                            {viewingStop.category && (
                              <span className="rounded bg-surface px-2 py-0.5 text-muted font-medium border border-border/40 capitalize">
                                {viewingStop.category.replace(/_/g, " ")}
                              </span>
                            )}
                            {viewingStop.matchLabel && <span className="font-semibold text-amber">{viewingStop.matchLabel}</span>}
                            <CostBadge visit={viewingStop} />
                            {viewingStop.rating != null && (
                              <span className="text-amber font-semibold">
                                ★ {viewingStop.rating.toFixed(1)}
                                {viewingStop.userRatingsTotal ? ` (${viewingStop.userRatingsTotal.toLocaleString()})` : ""}
                              </span>
                            )}
                          </div>
                          {(viewingStop.summary || viewingStop.description) && (
                            <p className="text-xs text-muted mt-2 leading-relaxed">
                              {viewingStop.summary || viewingStop.description}
                            </p>
                          )}
                        </div>
                        <div className="flex items-center gap-2 flex-wrap">
                          {renderStopAddButton(viewingStop, true)}
                          {canEditPlan && (
                            <button
                              type="button"
                              onClick={() => {
                                void excludeFromTrip(viewingStop);
                                setViewingStopId(null);
                              }}
                              className="rounded-lg px-3 py-2 text-xs font-semibold text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 transition-colors cursor-pointer flex items-center gap-1.5"
                              title="Exclude this location/activity from suggestions"
                            >
                              <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                                <path d="M4 4l8 8M12 4l-8 8" />
                              </svg>
                              <span>Exclude from trip</span>
                            </button>
                          )}
                          {canEditPlan && !isPlanned(locations, viewingStop) && (
                            <span className="text-[11px] text-muted">or drag its card into your itinerary</span>
                          )}
                        </div>
                        {nearestVisits(locations, viewingStop, 3).length > 0 && (
                          <div className="pt-3 border-t border-border">
                            <p className="text-[11px] font-semibold uppercase tracking-wider text-muted mb-1.5">
                              Closest in your plan
                            </p>
                            <ul className="list-none p-0 m-0 space-y-1">
                              {nearestVisits(locations, viewingStop, 3).map(({ visit, distanceKm }) => (
                                <li key={visit.id}>
                                  <button
                                    type="button"
                                    onClick={() => selectLocation(visit)}
                                    title={`Show ${visit.name} in your itinerary`}
                                    className="w-full flex items-center justify-between gap-2 rounded-md bg-transparent border-0 px-1.5 py-1 text-left cursor-pointer hover:bg-surface"
                                  >
                                    <span className="min-w-0">
                                      <span className="block text-xs font-semibold text-ink truncate">{visit.name}</span>
                                      <span className="block text-[11px] text-muted">
                                        Day {visit.dayNumber ?? 1}
                                        {visit.startTime ? ` · ${formatTimeWindow(visit.startTime, visit.endTime)}` : ""}
                                      </span>
                                    </span>
                                    <span className="text-[11px] font-semibold text-amber shrink-0">{milesLabel(distanceKm)}</span>
                                  </button>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                        <div className="pt-3 border-t border-border">
                          <PlaceFacts
                            reasons={viewingStop.reasons}
                            score={viewingStop.score}
                            isMeal={viewingStop.isMeal}
                            about={viewingStop.about}
                            address={viewingStop.address || viewingStop.formattedAddress}
                            openingHours={viewingStop.openingHours}
                            hoursSource={viewingStop.hoursSource}
                            phone={viewingStop.phone}
                            website={viewingStop.website}
                            wikipediaUrl={viewingStop.wikipediaUrl}
                          />
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      {/* Filter Controls: Style, Location & Search */}
                      <div className="p-3 border-b border-border bg-surface/30 space-y-2">
                        {/* Style and Location Selectors */}
                        <div className="grid grid-cols-2 gap-2">
                          {/* Activity Style Selector */}
                          <div>
                            <label className="block text-[10px] font-semibold text-muted uppercase tracking-wider mb-1">
                              Style
                            </label>
                            <select
                              value={selectedStyleFilter}
                              onChange={(e) => setSelectedStyleFilter(e.target.value)}
                              aria-label="Filter by activity style"
                              className="w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-xs text-ink focus:outline-none focus:border-amber cursor-pointer truncate"
                            >
                              <option value="all">All Styles ({additionalStops.length})</option>
                              {styleOptions.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                  {opt.label} ({opt.count})
                                </option>
                              ))}
                            </select>
                          </div>

                          {/* Location Selector */}
                          <div>
                            <label className="block text-[10px] font-semibold text-muted uppercase tracking-wider mb-1">
                              Location
                            </label>
                            <select
                              value={selectedLocationFilter}
                              onChange={(e) => setSelectedLocationFilter(e.target.value)}
                              aria-label="Filter by location"
                              className="w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-xs text-ink focus:outline-none focus:border-amber cursor-pointer truncate"
                            >
                              <option value="all">All Locations ({additionalStops.length})</option>
                              {locationOptions.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                  {opt.label} ({opt.count})
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>

                        {/* Search Input */}
                        <div className="relative">
                          <svg
                            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
                            width="13"
                            height="13"
                            viewBox="0 0 16 16"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.8"
                            aria-hidden="true"
                          >
                            <circle cx="7" cy="7" r="4.5" />
                            <path d="M10.5 10.5 14 14" />
                          </svg>
                          <input
                            type="search"
                            value={stopQuery}
                            onChange={(e) => setStopQuery(e.target.value)}
                            placeholder="Search activities (museum, cafe, scenic…)"
                            aria-label="Search additional activities"
                            className="w-full rounded-lg border border-border bg-surface pl-8 pr-2.5 py-1.5 text-xs text-ink focus:outline-none focus:border-amber"
                          />
                        </div>

                        {/* Filter Status Counter & Reset */}
                        {(stopQuery.trim() || selectedStyleFilter !== "all" || selectedLocationFilter !== "all") && (
                          <div className="flex items-center justify-between text-[11px] text-muted pt-0.5">
                            <span>
                              {shownStops.length} of {additionalStops.length} match
                            </span>
                            <button
                              type="button"
                              onClick={() => {
                                setStopQuery("");
                                setSelectedStyleFilter("all");
                                setSelectedLocationFilter("all");
                              }}
                              className="text-amber hover:underline cursor-pointer font-medium bg-transparent border-0 p-0"
                            >
                              Reset filters
                            </button>
                          </div>
                        )}
                      </div>

                      {/* Additional Activities List (scrollable) */}
                      <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0">
                        {shownStops.length === 0 && (
                          <div className="text-xs text-muted text-center py-6 space-y-2">
                            <p>No activities match the selected filters.</p>
                            {(stopQuery.trim() || selectedStyleFilter !== "all" || selectedLocationFilter !== "all") && (
                              <button
                                type="button"
                                onClick={() => {
                                  setStopQuery("");
                                  setSelectedStyleFilter("all");
                                  setSelectedLocationFilter("all");
                                }}
                                className="font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline block mx-auto"
                              >
                                Clear all filters
                              </button>
                            )}
                            {mustVisitContext && canEditMustVisit && stopQuery.trim() && (
                              <button
                                type="button"
                                onClick={() => {
                                  setMustVisitQuery(stopQuery.trim());
                                  setIsMustVisitOpen(true);
                                  setShowDetails(false);
                                  listRef.current?.scrollTo({ top: 0, behavior: "smooth" });
                                }}
                                className="font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline block mx-auto mt-2"
                              >
                                Search every place on your trip for &quot;{stopQuery.trim()}&quot;
                              </button>
                            )}
                          </div>
                        )}
                        {shownStops.map((suggestion) => {
                          const isAdded = isPlanned(locations, suggestion);
                          return (
                            <article
                              key={suggestion.id}
                              draggable={canEditPlan && !isAdded}
                              onDragStart={(event) => {
                                event.dataTransfer.setData("text/plain", suggestion.name);
                                event.dataTransfer.effectAllowed = "copy";
                                setDragging({ kind: "suggestion", id: suggestion.id });
                              }}
                              onDragEnd={endDrag}
                              onClick={() => setViewingStopId(suggestion.id)}
                              title={canEditPlan && !isAdded ? "Click for details, or drag into your itinerary" : "Click for details"}
                              className="group flex h-[108px] shrink-0 rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm cursor-pointer"
                            >
                              <PlaceImage
                                name={suggestion.name}
                                lat={getNormalizedCoords(suggestion)?.lat}
                                lng={getNormalizedCoords(suggestion)?.lng}
                                imageUrl={suggestion.imageUrl}
                                stored={suggestion}
                                className="w-24 h-full shrink-0"
                                imgClassName="transition-transform duration-300 group-hover:scale-105"
                                showCredit={false}
                              />

                              <div className="min-w-0 flex-1 p-2.5 flex flex-col justify-between overflow-hidden">
                                <div>
                                  <div className="flex items-center justify-between gap-1.5">
                                    <h4 className="font-display text-xs font-semibold leading-tight truncate group-hover:text-amber transition-colors">
                                      {suggestion.name}
                                    </h4>

                                    <div className="flex items-center gap-1 shrink-0">
                                      {renderStopAddButton(suggestion)}
                                      {canEditPlan && (
                                        <button
                                          type="button"
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            void excludeFromTrip(suggestion);
                                          }}
                                          className="text-muted hover:text-rose-600 bg-transparent border-0 p-0.5 cursor-pointer rounded hover:bg-surface transition-colors flex items-center justify-center"
                                          title="Exclude from trip and avoid suggesting again"
                                          aria-label={`Exclude ${suggestion.name}`}
                                        >
                                          <svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                                            <path d="M4 4l8 8M12 4l-8 8" />
                                          </svg>
                                        </button>
                                      )}
                                    </div>
                                  </div>

                                  <div className="flex items-center gap-1.5 mt-0.5 text-[10px] overflow-hidden whitespace-nowrap">
                                    {suggestion.matchLabel && (
                                      <span className="font-semibold text-amber shrink-0">
                                        {suggestion.matchLabel}
                                      </span>
                                    )}
                                    {suggestion.travelTime && (
                                      <span className="text-muted truncate">
                                        {suggestion.travelTime}
                                      </span>
                                    )}
                                    <CostBadge visit={suggestion} className="shrink-0" />
                                    {suggestion.rating != null && (
                                      <span className="text-amber font-semibold flex items-center gap-0.5 shrink-0 ml-auto">
                                        ★ {suggestion.rating.toFixed(1)}
                                      </span>
                                    )}
                                  </div>

                                  {nearLine(suggestion) ? (
                                    <p className="text-[10px] text-ink/80 font-medium truncate mt-0.5">{nearLine(suggestion)}</p>
                                  ) : (
                                    suggestion.formattedAddress && (
                                      <p className="text-[10px] text-muted truncate mt-0.5">
                                        {suggestion.formattedAddress}
                                      </p>
                                    )
                                  )}
                                </div>

                                {suggestion.description && (
                                  <p className="text-[10px] text-muted mt-1 leading-tight line-clamp-2">
                                    {suggestion.description}
                                  </p>
                                )}
                              </div>
                            </article>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
              ) : tripId && myRole && assistantOpen ? (
                /* The chat, and a place it linked to beside it (on narrower screens, in its place until closed) */
                <div className="flex min-h-0 max-h-[42rem] flex-1 items-start justify-end gap-2">
                  {(assistantStop ?? assistantSuggestion) && (
                    <div
                      key={assistantPlaceId}
                      className="flex max-h-full w-80 flex-col overflow-hidden rounded-2xl border border-border bg-panel/95 shadow-xl backdrop-blur-md animate-in fade-in zoom-in-95 duration-150 origin-top-right sm:w-96 xl:w-80"
                    >
                      {assistantStop ? (
                        <AssistantPlaceCard
                          place={assistantStop}
                          when={`Day ${assistantStop.dayNumber ?? 1}${
                            assistantStop.startTime
                              ? ` · ${formatTimeWindow(assistantStop.startTime, assistantStop.endTime)}`
                              : ""
                          }`}
                          onClose={closeAssistantPlace}
                        />
                      ) : assistantSuggestion ? (
                        <AssistantPlaceCard
                          place={assistantSuggestion}
                          when={null}
                          actions={renderStopAddButton(assistantSuggestion, true)}
                          onClose={closeAssistantPlace}
                        />
                      ) : null}
                    </div>
                  )}
                  <div
                    className={`h-full min-h-0 w-80 flex-col overflow-hidden rounded-2xl border border-border bg-panel/95 shadow-xl backdrop-blur-md animate-in fade-in zoom-in-95 duration-150 origin-top-right sm:w-96 ${
                      assistantStop ?? assistantSuggestion ? "hidden xl:flex" : "flex"
                    }`}
                  >
                    <AssistantPanel
                      tripId={tripId}
                      onClose={closeAssistant}
                      canOpenPlace={canOpenAssistantPlace}
                      onOpenPlace={openAssistantPlace}
                    />
                  </div>
                </div>
              ) : null}
            </div>
          )}

          {/* Bottom Floating Route Breadcrumb */}
          {!!visibleLocations.length && (
            <div className="absolute bottom-16 left-4 right-4 z-20 flex justify-center pointer-events-none">
              <div className="max-w-full rounded-xl border border-border bg-panel/95 shadow-md backdrop-blur py-1.5 pointer-events-auto">
                <div
                  ref={crumbRef}
                  onScroll={updateCrumbEdges}
                  onWheel={(event) => {
                    const strip = crumbRef.current;
                    if (strip && Math.abs(event.deltaY) > Math.abs(event.deltaX)) strip.scrollLeft += event.deltaY;
                  }}
                  className="overflow-x-auto px-3 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                  style={crumbMask(crumbEdges)}
                >
                  <div className="flex items-center min-w-max gap-1">
                    {visibleLocations.map((location, index) => {
                      const globalIndex = locations.findIndex((loc) => loc.id === location.id);
                      const stopNumber = globalIndex >= 0 ? globalIndex + 1 : index + 1;
                      return (
                      <React.Fragment key={location.id}>
                        {index > 0 && <div className="w-4 md:w-6 h-px bg-amber/50" />}
                        <button
                          data-crumb-id={location.id}
                          onClick={() => {
                            if (selectedId === location.id) {
                              setSelectedId(null);
                              setShowDetails(false);
                            } else {
                              selectLocation(location);
                            }
                          }}
                          className="flex items-center gap-1.5 bg-transparent border-0 px-2 py-1 cursor-pointer group rounded-lg hover:bg-surface transition-colors"
                        >
                          <span
                            className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold transition-colors ${
                              selectedId === location.id
                                ? "bg-amber text-white shadow-sm ring-2 ring-amber/30 scale-110"
                                : selectedId
                                  ? "bg-surface text-muted/50 opacity-60"
                                  : "bg-surface text-muted group-hover:bg-amber/20"
                            }`}
                          >
                            {stopNumber}
                          </span>
                          <span
                            className={`text-xs max-w-20 truncate ${
                              selectedId === location.id
                                ? "text-ink font-bold"
                                : selectedId
                                  ? "text-muted/50"
                                  : "text-muted"
                            }`}
                          >
                            {location.name.split(",")[0]}
                          </span>
                        </button>
                      </React.Fragment>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          )}
        </PlanningMapArea>
      </main>


      <ShareTripModal
        isOpen={isShareModalOpen}
        onClose={() => setIsShareModalOpen(false)}
        tripId={tripId || ""}
        tripName={currentTripTitle}
        onManageMembers={
          myRole === "owner"
            ? () => {
                setIsShareModalOpen(false);
                setIsMembersOpen(true);
              }
            : undefined
        }
        isOwner={myRole === "owner"}
        tripIsPublic={Boolean(loadedTrip?.isPublic)}
        tripIsListed={Boolean(loadedTrip?.isSharedOnHomepage)}
        onPublicUpdated={({ isPublic, isListed }) => {
          if (loadedTrip) {
            setLoadedTrip({
              ...loadedTrip,
              isPublic,
              isSharedOnHomepage: isListed,
              visibility: isPublic ? "public" : "private",
            });
          }
        }}
        onExport={
          loadedTrip
            ? (format) =>
                exportTrip(
                  format,
                  exportDataFromTrip(loadedTrip, rawPlanDays, {
                    budget: planBudget,
                    name: currentTripTitle,
                    tempUnit: activeTempUnit,
                  })
                )
            : undefined
        }
      />

      <Toast message={conflictToast} onClose={() => setConflictToast(null)} />

      <Modal open={isMembersOpen} onClose={() => setIsMembersOpen(false)} title="Members" size="wide">
        <TripMembersPanel
          tripId={tripId || ""}
          currentUserId={firebaseUser?.uid}
          onChanged={() => void refreshWorkspaceRef.current?.()}
          onLeft={() => {
            setIsMembersOpen(false);
            if (tripId) forgetSharedTripWorkspace(tripId);
            handleBack();
          }}
        />
      </Modal>
    </div>
  );
}

export default function TripPlanningPage() {
  return (
    <Suspense
      fallback={
        <div className="h-[calc(100dvh-var(--nav-height))] w-full flex flex-col items-center justify-center bg-ground text-ink">
          <div className="w-8 h-8 border-4 border-amber border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-sm font-semibold text-muted">Loading your itinerary workspace...</p>
        </div>
      }
    >
      <TripPlanningContent />
    </Suspense>
  );
}
