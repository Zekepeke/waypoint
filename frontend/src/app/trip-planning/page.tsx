"use client";

import Icon from "@/components/Icon";
import React, { useState, useEffect, useLayoutEffect, useMemo, useRef, Suspense, type DragEvent, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  TRIP_CONFLICT_MESSAGE,
  isPlanGenerationFailed,
  isTripConflict,
  PLAN_GENERATION_FAILED_MESSAGE,
  onTripConflict,
  generateAndGetPlan,
  getTripRoute,
  getTripWorkspace,
  cancelPlacePhotoLookups,
  prefetchPlacePhotos,
  setPhotoTrip,
  savePlanDays,
  addPinnedItem,
  removePinnedItem,
  addBooking,
  removeBooking,
  type BookingCreate,
  type PinnedItemAdded,
  type PinnedItemCreate,
  shareTripLocation,
  stopSharingTripLocation,
  updateTripBudget,
  updateTripDates,
  updateTripName,
  startTrip,
  updateTripExcludedLocations,
  updateTripPreferences,
  selectTripFlightOption,
  getTripFlightRoute,
  type FlightRouteResponse,
  selectSideTripFlight,
  getTripHotels,
  getTripStayHotels,
  getTripSideTripFlights,
  addTripAdditionalLocation,
  type SideTripFlights,
  type SuggestedPlace,
  selectStayHotel,
  type StayHotels,
  selectTripHotel,
  type MustVisitTripContext,
  type BudgetSummary,
  type FlightRouteResult,
  type HotelOption,
  type PlanDay,
  type PlanDayEdit,
  type SuggestionVote,
  type Pace,
  type TripPlanResponse,
  type TripRouteResult,
  type TripResponse,
  type TripType,
  getTripVersionPreview,
  restoreTripVersion,
  type TripVersion,
  type TripVersionPreview,
} from "@/lib/api";
import { attachAirports, buildFlightLegs, matchSideLeg, placeFlightLegs } from "@/lib/flightLegs";
import { LegFlightCard, MainFlightCard } from "@/components/planning/TripFlights";
import { buildTripLogistics, placeAroundVisits } from "@/lib/calendarLogistics";
import { landingOf, landingText } from "@/lib/flightLanding";
import { LogisticsTimeline } from "@/components/calendar/TripLogistics";
import { auth } from "@/lib/firebase";
import { Button, Modal, Toast } from "@/components/ui";
import TripMembersPanel from "@/components/planning/TripMembersPanel";
import VersionHistoryPanel, { formatVersionTime, prefetchTripVersions } from "@/components/planning/VersionHistoryPanel";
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
  mapPlanSuggestionToSwap,
  rankSwapSuggestions,
  type PlanDaySummary,
} from "@/lib/tripAdapter";
import { AVAILABLE_STYLES } from "@/app/trips/create/page";
import { hiddenDayLabel } from "@/lib/hiddenDates";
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
  isPinned,
  validateActivityDateInTrip,
  validateModifiedLocations,
  visitFromSuggestion,
  visitsOn,
} from "@/lib/itineraryEdits";
import InsertStopPicker from "@/components/itinerary/InsertStopPicker";
import TimeRangeEditor from "@/components/itinerary/TimeRangeEditor";
import MustVisitSection from "@/components/planning/MustVisitSection";
import { mustVisitStopGuard, useMustVisitResults } from "@/lib/mustVisit";
import { LocationMultiPicker, type VerifiedPlace } from "@/components/LocationPicker";
import TripUnavailable from "@/components/TripUnavailable";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";
import CopyTripDialog from "@/components/CopyTripDialog";
import { DayWeatherTile, ActivityWeatherTile, WeatherConditionIcon, formatTemp } from "@/components/WeatherTile";
import PlaceImage from "@/components/PlaceImage";
import SuggestedPlacesPanel from "@/components/planning/SuggestedPlacesPanel";
import PersonalPlanDay from "@/components/planning/PersonalPlanDay";
import { candidatesFromLocations, firstPinNumber, withPersonalStops } from "@/lib/personalPlans";
import { groupAddRefusal, shownStopCount, usePersonalPlans } from "@/lib/usePersonalPlans";

import SuggestionVoteButtons from "@/components/planning/SuggestionVoteButtons";
import PlanRetryAlert from "@/components/planning/PlanRetryAlert";
import FlaggedPinnedItems from "@/components/planning/FlaggedPinnedItems";
import NearbyEventsDialog from "@/components/events/NearbyEventsDialog";
import DayReasons from "@/components/planning/DayReasons";
import RegenerateDayControl, { type RegenerationPreview } from "@/components/planning/RegenerateDayControl";
import RegenerateDayBanner, { RegenerateUndoToast } from "@/components/planning/RegenerateDayBanner";
import ImportBookingDialog from "@/components/bookings/ImportBookingDialog";
import BookingDetails from "@/components/bookings/BookingDetails";
import {
  BOOKING_LABELS,
  bookedFlights,
  bookedHotelsByDate,
  bookingOf,
  cardBookingIds,
  slotAmongAll,
  summarizeRestored,
  withoutFlightStops,
} from "@/lib/bookings";
import { summarizeAdded } from "@/lib/pinnedEvents";

const PLAN_DATES_MISMATCH_MESSAGE = "Your plan doesn't match your trip dates. Try again to update it.";
import PlaceFacts from "@/components/PlaceFacts";
import BudgetTracker, { CostBadge, liveTripBudget } from "@/components/itinerary/BudgetTracker";
import AddExpenseModal from "@/components/budget/AddExpenseModal";
import LogExpenseButton from "@/components/budget/LogExpenseButton";
import { expensePlacesFrom, expensesAt, prefetchGroupBudget, presetFromPlace, type Expense, type ExpensePreset } from "@/lib/budget";
import { formatCents } from "@/lib/money";
import { useGroupBudget } from "@/lib/useGroupBudget";
import { fareOf, type SideTripsCost, type StayCost } from "@/lib/tripCosts";
import { getNormalizedCoords } from "@/lib/mapCache";
import { exportDataFromTrip, exportTrip } from "@/lib/tripExport";
import { useLocationSharing } from "@/lib/useLocationSharing";
import { useTripLocations } from "@/lib/useTripLocations";
import { sortByVotes, useSuggestionVotes } from "@/lib/useSuggestionVotes";
import {
  formatTimeWindow,
  formatShortAddress,
  groupLocationsByDayAndTime,
  PlanningHeader,
  ShareTripModal,
  DayNavigationRow,
  DayAccommodationBar,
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
import { AssistantPanel, AssistantPlaceCard, ResizeHandles, type AssistantPanelHandle } from "@/components/assistant";
import PlannerPanes from "@/components/planning/PlannerPanes";
import { PhoneSheet } from "@/components/ui";
import { changedPlaceIds, getAssistantPlace, type AssistantChangeSet, type AssistantVisitChange } from "@/lib/assistant";
import { previewLocations } from "@/lib/changePreview";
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
// The chat made larger with its button: the full height of the map, 40rem wide. From there (or from its usual size)
// the traveler can drag its edges to any size the map has room for.
const ASSISTANT_EXPANDED_WIDTH = 640;
const ASSISTANT_MIN_SIZE = { width: 320, height: 360 };
const ASSISTANT_RESIZE_MS = 260;
const ASSISTANT_RESIZE_EASING = "cubic-bezier(0.2, 0, 0, 1)"; // eases out: quick to move, gentle to settle
/** The chat's size when the traveler changed it (null: its usual size). `height` null: the map's full height. */
type AssistantSize = { width: number; height: number | null };

function addDaysIso(baseIso: string, offsetDays: number): string {
  const d = new Date(`${baseIso.slice(0, 10)}T12:00:00Z`);
  if (isNaN(d.getTime())) return baseIso;
  d.setUTCDate(d.getUTCDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

function formatDayDateLabel(isoDate: string): string {
  if (hiddenDayLabel(isoDate)) return ""; // a shared trip's stand-in date: the title already says "Day N"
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

// Previewing an assistant change: how each stop's card is marked.
const PREVIEW_CARD: Record<AssistantVisitChange, string> = {
  added: "border-(--color-success) ring-2 ring-(--color-success)/40",
  moved: "border-(--color-warning) ring-2 ring-(--color-warning)/30",
  retimed: "border-(--color-warning) ring-2 ring-(--color-warning)/30",
  removed: "border-dashed border-border opacity-50",
};
const PREVIEW_TAG: Record<AssistantVisitChange, { label: string; className: string }> = {
  added: { label: "New in this change", className: "text-(--color-success)" },
  moved: { label: "Moved here in this change", className: "text-(--color-warning)" },
  retimed: { label: "New time in this change", className: "text-(--color-warning)" },
  removed: { label: "Removed in this change", className: "text-muted line-through" },
};
// Previewing an earlier version: each stop is marked by how that version differs from the trip now.
const VERSION_TAG: Record<AssistantVisitChange, { label: string; className: string }> = {
  added: { label: "Removed since this version", className: "text-(--color-success)" },
  moved: { label: "On another day now", className: "text-(--color-warning)" },
  retimed: { label: "At another time now", className: "text-(--color-warning)" },
  removed: { label: "Added since this version", className: "text-muted line-through" },
};

/** The trip is gone, or the signed-in user isn't on it (and it isn't public): show "no access", not the raw error. */
function isAccessDenied(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  if (err.status === 404) return err.code === "TRIP_NOT_FOUND";
  return err.status === 403 && (err.code === "not_a_member" || err.code === "TRIP_ACCESS_DENIED");
}

/** Why the API refused the trip: there is none (404), or there is and this visitor may not see it (403). */
function accessReason(err: unknown): "missing" | "private" {
  return err instanceof ApiError && err.status === 404 ? "missing" : "private";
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
  // Places the assistant linked that the page doesn't show (a suggestion below Additional Activities' cut), fetched
  // when their link is opened, by place id.
  const [linkedPlaces, setLinkedPlaces] = useState<Record<string, SwapSuggestion>>({});
  const openingLinkRef = useRef<string | null>(null); // the link opened last, so a slower fetch can't replace it
  // Closed when the trip opens (its itinerary and map come first); its pill on the map opens it.
  const [assistantOpen, setAssistantOpen] = useState(false);
  // The chat made larger (its button) or dragged to a size of the traveler's own, for reading longer answers and
  // change cards. Each visit starts at its usual size.
  const [assistantSize, setAssistantSize] = useState<AssistantSize | null>(null);
  const assistantExpanded = assistantSize !== null;
  const assistantBoxRef = useRef<HTMLDivElement>(null);
  // The chat's size just before its button changed it, so the change can be animated from there (below).
  const assistantResizeFrom = useRef<DOMRect | null>(null);
  const toggleAssistantExpanded = () => {
    assistantResizeFrom.current = assistantBoxRef.current?.getBoundingClientRect() ?? null;
    const next = assistantSize ? null : { width: ASSISTANT_EXPANDED_WIDTH, height: null };
    setAssistantSize(next);
  };
  // Larger or back to its usual size: the new size comes from the page's layout (a CSS class, the map's height), so
  // it's measured once laid out and the chat animates from its old size to it before anything is painted.
  useLayoutEffect(() => {
    const from = assistantResizeFrom.current;
    const box = assistantBoxRef.current;
    assistantResizeFrom.current = null;
    if (!from || !box || typeof box.animate !== "function") return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const to = box.getBoundingClientRect();
    box.animate(
      [{ width: `${from.width}px`, height: `${from.height}px` }, { width: `${to.width}px`, height: `${to.height}px` }],
      { duration: ASSISTANT_RESIZE_MS, easing: ASSISTANT_RESIZE_EASING },
    );
  }, [assistantSize]);
  /** The largest the chat can be: up to the map's left and bottom edges (with a margin). */
  const assistantLimits = () => {
    const box = assistantBoxRef.current;
    const area = (box?.closest("[data-assistant-area]") as HTMLElement | null)?.offsetParent;
    if (!box || !area) return { width: window.innerWidth, height: window.innerHeight };
    const boxRect = box.getBoundingClientRect();
    const areaRect = area.getBoundingClientRect();
    return { width: boxRect.right - areaRect.left - 16, height: areaRect.bottom - boxRect.top - 16 };
  };
  /** While dragging, the chat's element is resized directly (re-rendering the whole page on every pointer move
   * would stutter); the size is kept in state once the drag ends. */
  const dragAssistantTo = (size: { width: number; height: number }) => {
    const box = assistantBoxRef.current;
    if (!box) return;
    box.style.width = `${size.width}px`;
    box.style.height = `${size.height}px`;
  };
  const endAssistantDrag = (size: { width: number; height: number }) => {
    setAssistantSize(size);
  };
  // An assistant change shown on the itinerary and map before it's applied ("Preview on trip"); editing is off
  // meanwhile, so what's previewed is what Apply writes.
  const [previewChange, setPreviewChange] = useState<AssistantChangeSet | null>(null);
  const [regen, setRegen] = useState<RegenerationPreview | null>(null); // a regenerated day being previewed (Story 11)
  const [regenUndo, setRegenUndo] = useState<{ changeId: string; dayLabel: string } | null>(null);
  const assistantRef = useRef<AssistantPanelHandle>(null);
  // Places an applied assistant change added, moved or retimed: their cards are highlighted for a few seconds.
  const [changedIds, setChangedIds] = useState<ReadonlySet<string>>(() => new Set());
  const changedTimer = useRef<number | null>(null);
  useEffect(() => () => {
    if (changedTimer.current != null) window.clearTimeout(changedTimer.current);
  }, []);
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
  // A newly picked flight lands at a different time, and the plan has the traveler's own changes: asked before the
  // days are planned again around it (which replaces them). `landsAt`: when it lands, as the airline gives it.
  const [flightReplan, setFlightReplan] = useState<{ landsAt: string | null } | null>(null);
  const [replanningForFlight, setReplanningForFlight] = useState(false);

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

  // Clean up pending auto-save timers on unmount to prevent background saves on unmounted component
  useEffect(() => {
    return () => {
      if (saveTimer.current != null) {
        window.clearTimeout(saveTimer.current);
        saveTimer.current = null;
      }
      pendingSave.current = null;
    };
  }, []);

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
  // The trip whose route came from the server on this visit. Until then a road trip's map waits for it (see
  // routePending below) rather than drawing a kept copy, or a line routed through every pin, and correcting itself.
  const [freshRouteFor, setFreshRouteFor] = useState<string | null>(null);
  // What the generated plan costs against the trip's budget; the tracker adds up edits on top of it.
  const [planBudget, setPlanBudget] = useState<BudgetSummary | null>(
    () => initialCachedWorkspace?.planBudget ?? null
  );
  const [selectedFlight, setSelectedFlight] = useState<FlightRouteResult | null>(null);
  const [selectedHotel, setSelectedHotel] = useState<HotelOption | null>(null);
  const [cityHotels, setCityHotels] = useState<Record<string, HotelOption>>({});
  const [dayHotels, setDayHotels] = useState<Record<number, HotelOption>>({});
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
              pacing: (found.pacing as Pace | undefined) ?? profile?.preferences?.pacing,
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
  // The trip couldn't be fetched and there is nothing to show instead (no copy kept from an earlier visit).
  const loadFailed = Boolean(tripId && pageError && !loadedTrip && !pageLoading);

  const [isShareModalOpen, setIsShareModalOpen] = useState(false);
  const [isMembersOpen, setIsMembersOpen] = useState(false);
  const [isVersionHistoryOpen, setIsVersionHistoryOpen] = useState(false);
  // An earlier version shown on the planner in place of the trip (nothing changes until Restore).
  const [versionPreview, setVersionPreview] = useState<TripVersionPreview | null>(null);
  const [restoringVersion, setRestoringVersion] = useState(false);
  const [accessDenied, setAccessDenied] = useState(false);
  const [accessKind, setAccessKind] = useState<"missing" | "private">("private");
  // Bumped by "Try again" on a trip that failed to load: the loading effect runs again.
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [isBudgetOpen, setIsBudgetOpen] = useState(false);
  const [additionalMenuTab, setAdditionalMenuTab] = useState<"suggestions" | "places" | "must-visit" | "exclude" | "styles">("suggestions");
  // The suggested city or park picked in the Locations tab, pinned and zoomed to on the map while that tab is open.
  const [pickedSuggestedPlace, setPickedSuggestedPlace] = useState<SuggestedPlace | null>(null);

  // Mutually exclusive map popup toggles: opening one automatically closes any other; closing returns to base state
  const toggleBudgetModal = () => {
    setIsBudgetOpen((prev) => {
      const next = !prev;
      if (next) {
        setAssistantOpen(false);
        setIsAddStopsOpen(false);
      }
      return next;
    });
  };

  // Stable, so the budget dropdown's click-outside listener isn't re-added on every render.
  const closeBudget = React.useCallback(() => setIsBudgetOpen(false), []);

  const toggleAssistantModal = () => {
    setAssistantOpen((prev) => {
      const next = !prev;
      if (next) {
        setIsBudgetOpen(false);
        setIsAddStopsOpen(false);
      } else {
        setAssistantPlaceId(null);
      }
      return next;
    });
  };

  const toggleAddStopsModal = () => {
    setIsAddStopsOpen((prev) => {
      const next = !prev;
      if (next) {
        setIsBudgetOpen(false);
        setAssistantOpen(false);
      } else {
        setViewingStopId(null);
      }
      return next;
    });
  };
  // A search handed over from the suggestions panel when it had no match (story 15).
  const [mustVisitQuery, setMustVisitQuery] = useState<string | null>(null);
  /** Open Additional Activities on its Must-visit tab, searching for `query` if given. */
  function openMustVisits(query?: string) {
    setMustVisitQuery(query?.trim() || null);
    setAdditionalMenuTab("must-visit");
    if (!isAddStopsOpen) toggleAddStopsModal();
    setInsertAt(null);
  }

  // Excluded locations (places/cities to not suggest)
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

  // Trip style preferences (included and excluded styles)
  const [stylesSaving, setStylesSaving] = useState(false);
  const [stylesError, setStylesError] = useState<string | null>(null);
  const [tripStyles, setTripStyles] = useState<string[]>(() => {
    const trip = initialCachedWorkspace?.trip;
    return trip?.preferences?.styles ?? profile?.preferences?.styles ?? [];
  });
  const [tripExcludedStyles, setTripExcludedStyles] = useState<string[]>(() => {
    const trip = initialCachedWorkspace?.trip;
    return trip?.preferences?.excludedStyles ?? profile?.preferences?.excludedStyles ?? [];
  });

  useEffect(() => {
    if (loadedTrip?.preferences?.styles) {
      setTripStyles(loadedTrip.preferences.styles);
    } else if (profile?.preferences?.styles && tripStyles.length === 0) {
      setTripStyles(profile.preferences.styles);
    }
    if (loadedTrip?.preferences?.excludedStyles) {
      setTripExcludedStyles(loadedTrip.preferences.excludedStyles);
    } else if (profile?.preferences?.excludedStyles && tripExcludedStyles.length === 0) {
      setTripExcludedStyles(profile.preferences.excludedStyles);
    }
  }, [loadedTrip, profile]);

  async function handleToggleTripStyle(styleValue: string) {
    if (refuseViewOnlyEdit()) return;
    const nextStyles = tripStyles.includes(styleValue)
      ? tripStyles.filter((s) => s !== styleValue)
      : [...tripStyles, styleValue];
    const nextExcluded = tripExcludedStyles.filter((s) => s !== styleValue);
    setTripStyles(nextStyles);
    setTripExcludedStyles(nextExcluded);
    if (!tripId) return;
    setStylesSaving(true);
    setStylesError(null);
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      await updateTripPreferences(tripId, { styles: nextStyles, excludedStyles: nextExcluded }, token);
    } catch (err) {
      setStylesError(err instanceof Error ? err.message : "Failed to update styles");
    } finally {
      setStylesSaving(false);
    }
  }

  async function handleToggleTripExcludedStyle(styleValue: string) {
    if (refuseViewOnlyEdit()) return;
    const nextExcluded = tripExcludedStyles.includes(styleValue)
      ? tripExcludedStyles.filter((s) => s !== styleValue)
      : [...tripExcludedStyles, styleValue];
    const nextStyles = tripStyles.filter((s) => s !== styleValue);
    setTripExcludedStyles(nextExcluded);
    setTripStyles(nextStyles);
    if (!tripId) return;
    setStylesSaving(true);
    setStylesError(null);
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      await updateTripPreferences(tripId, { styles: nextStyles, excludedStyles: nextExcluded }, token);
    } catch (err) {
      setStylesError(err instanceof Error ? err.message : "Failed to update styles");
    } finally {
      setStylesSaving(false);
    }
  }

  async function handleCycleTripStyle(styleValue: string) {
    if (refuseViewOnlyEdit()) return;
    let nextStyles: string[];
    let nextExcluded: string[];
    if (tripStyles.includes(styleValue)) {
      // Yes (Include) -> No (Exclude)
      nextStyles = tripStyles.filter((s) => s !== styleValue);
      nextExcluded = tripExcludedStyles.includes(styleValue) ? tripExcludedStyles : [...tripExcludedStyles, styleValue];
    } else if (tripExcludedStyles.includes(styleValue)) {
      // No (Exclude) -> Off (Neutral)
      nextStyles = tripStyles.filter((s) => s !== styleValue);
      nextExcluded = tripExcludedStyles.filter((s) => s !== styleValue);
    } else {
      // Off (Neutral) -> Yes (Include)
      nextStyles = [...tripStyles, styleValue];
      nextExcluded = tripExcludedStyles.filter((s) => s !== styleValue);
    }
    setTripStyles(nextStyles);
    setTripExcludedStyles(nextExcluded);
    if (!tripId) return;
    setStylesSaving(true);
    setStylesError(null);
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      await updateTripPreferences(tripId, { styles: nextStyles, excludedStyles: nextExcluded }, token);
    } catch (err) {
      setStylesError(err instanceof Error ? err.message : "Failed to update styles");
    } finally {
      setStylesSaving(false);
    }
  }


  // While an earlier version is previewed, its settings are the ones shown (read-only), like its itinerary: the
  // must-visits, excluded places and styles below all read the version's.
  const shownTrip = React.useMemo<TripResponse | null>(
    () => (versionPreview && loadedTrip ? { ...loadedTrip, ...versionPreview.trip } : loadedTrip),
    [loadedTrip, versionPreview]
  );
  const savedMustVisit = shownTrip?.mustVisit ?? [];
  const shownExcludedLocations = versionPreview
    ? ((shownTrip?.preferences?.excludedLocations ?? shownTrip?.excludedLocations ?? []) as VerifiedPlace[])
    : excludedLocations;
  const shownTripStyles = versionPreview ? shownTrip?.preferences?.styles ?? [] : tripStyles;
  const shownExcludedStyles = versionPreview ? shownTrip?.preferences?.excludedStyles ?? [] : tripExcludedStyles;
  const myRole = firebaseUser ? loadedTrip?.tripMembers?.[firebaseUser.uid]?.role : undefined;
  const mustVisitResults = useMustVisitResults(tripId);
  type MustVisitStop = { name: string; placeId?: string | null; mustVisit?: boolean };
  /** Why a must-visit stop can't be changed (null if it can): only while an entry on the current list matches it. */
  const guard = (stop: MustVisitStop, own: string) =>
    mustVisitStopGuard(stop, savedMustVisit, mustVisitResults, firebaseUser?.uid, own, myRole === "owner");
  const isGuarded = (stop: MustVisitStop) => guard(stop, "x") !== null;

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
    if (versionPreview) {
      showEditError("You're previewing an earlier version. Go back to the current trip to change it.");
      return true;
    }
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
  // The group's votes on the suggested activities (Story 41). Members only; only current members' votes count.
  const memberUids = React.useMemo(() => Object.keys(loadedTrip?.tripMembers ?? {}), [loadedTrip?.tripMembers]);
  const memberUsernames = React.useMemo(
    () =>
      Object.fromEntries(
        Object.entries(loadedTrip?.tripMembers ?? {}).map(([uid, member]) => [uid, member?.username ?? null]),
      ),
    [loadedTrip?.tripMembers],
  );
  const suggestionVotes = useSuggestionVotes(tripId, firebaseUser?.uid ?? null, Boolean(tripId && myRole), memberUids);
  // A suggestion the group picked shows as a must-visit only while that must-visit is still on the list.
  const mustVisitPlaceIds = React.useMemo(
    () => new Set((loadedTrip?.mustVisit ?? []).map((m) => m.placeId)),
    [loadedTrip?.mustVisit],
  );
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
    await saveExclusionsAndReplan(
      (token) => updateTripExcludedLocations(tripId!, next, token),
      "Itinerary and suggestions updated to exclude those locations.",
    );
  }

  // Single places taken out of the trip (a sight, a restaurant): kept apart from the excluded locations, because a
  // location also keeps everything around it off the trip and an activity is only itself.
  const [excludedActivities, setExcludedActivities] = useState<VerifiedPlace[]>([]);
  // The save of the excluded activities in flight, if any (see handleExcludedActivitiesChange).
  const exclusionSave = useRef<Promise<void>>(Promise.resolve());
  const [excludedActivitiesFor, setExcludedActivitiesFor] = useState<TripResponse | null>(null);
  if (loadedTrip && loadedTrip !== excludedActivitiesFor) {
    setExcludedActivitiesFor(loadedTrip);
    setExcludedActivities((loadedTrip.preferences?.excludedActivities ?? []) as VerifiedPlace[]);
  }
  const shownExcludedActivities = versionPreview
    ? ((shownTrip?.preferences?.excludedActivities ?? []) as VerifiedPlace[])
    : excludedActivities;

  /** Save the list of activities taken out. Nothing is planned again: the place is out of the itinerary and the
   * suggestions now, and every later replan leaves it out (the backend reads the list on each generation). */
  async function handleExcludedActivitiesChange(next: VerifiedPlace[], done: string) {
    if (refuseViewOnlyEdit()) return;
    const previous = excludedActivities;
    setExcludedActivities(next);
    if (!tripId) return;
    // Other pages' edits wait for this save (whenPlanSaveIdle): the plan save before it moves the trip's version, and
    // fetching the trip in between would show the place among the suggestions again and not yet excluded.
    const saving = saveExcludedActivities(next, previous, done);
    exclusionSave.current = saving;
    await saving;
  }

  async function saveExcludedActivities(next: VerifiedPlace[], previous: VerifiedPlace[], done: string) {
    if (!tripId) return;
    setExcludedSaving(true);
    setExcludedError(null);
    setCurrentSaveStatus("Saving…");
    try {
      await flushPlanSave(); // the place's removal from the itinerary saves first (each save moves the trip's version)
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripPreferences(tripId, { excludedActivities: next }, token);
      setLoadedTrip(updated);
      flash(done, 3500);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      setExcludedActivities(previous);
      if (!isTripConflict(err)) {
        setExcludedError(err instanceof ApiError ? err.message : "Couldn't save the excluded activities. Please try again.");
      }
      setCurrentSaveStatus("Not saved");
    } finally {
      setExcludedSaving(false);
    }
  }

  /** Save a change to what the trip leaves out, then plan it again so the itinerary and suggestions follow. */
  async function saveExclusionsAndReplan(save: (token?: string) => Promise<TripResponse>, done: string) {
    if (!tripId) return;
    setExcludedSaving(true);
    setExcludedError(null);
    setCurrentSaveStatus("Replanning…");
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await save(token);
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
      setPlanFailed(false);
      setSelectedId(null);
      setShowDetails(false);
      flash(done, 4000);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      if (isPlanGenerationFailed(err)) {
        showPlanGenerationFailed(); // what the trip leaves out was saved; only the new plan wasn't made
      } else if (!isTripConflict(err)) {
        setExcludedError(
          err instanceof ApiError ? err.message : "Couldn't update what this trip leaves out. Please try again."
        );
      }
      setCurrentSaveStatus("Not saved");
    } finally {
      setExcludedSaving(false);
    }
  }

  async function excludeFromTrip(target: TripLocation | SwapSuggestion) {
    if (refuseViewOnlyEdit()) return;
    if ("pinnedId" in target && target.pinnedId) {
      // A pinned event or booking isn't a place to leave out: removing it removes its pinned item.
      await removePinned(target.pinnedId, target.name);
      return;
    }
    if (isPlanned(locations, target)) {
      const loc = target as TripLocation;
      const why = guard(loc, `${loc.name} is a must-visit place. Remove it from your must-visit places to take it out.`);
      if (why) {
        showEditError(why);
        return;
      }
      removeFromPlan(loc, false); // not offered among the suggestions again: it's excluded
    }
    const targetId = target.placeId || target.id;
    if (excludedActivities.some((p) => p.placeId === targetId)) return;
    const place: VerifiedPlace = {
      placeId: targetId,
      name: target.name,
      description: target.formattedAddress || target.address || target.name,
    };
    // Out of the suggestions too (a removed visit is otherwise offered again), with no replan.
    setAdditionalStops((current) =>
      current.filter((sug) => (sug.placeId || sug.place_id || sug.id) !== targetId && sug.name !== target.name)
    );
    await handleExcludedActivitiesChange(
      [...excludedActivities, place],
      `${target.name} is excluded: it won't be suggested again, and future replans leave it out.`,
    );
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
      setPlanFailed(false);
      setCurrentSaveStatus("Saved to cloud");
      flash(plan.budget?.message ?? "Itinerary replanned for your new budget.", 4500);
    } catch (err) {
      setCurrentSaveStatus("Not saved");
      if (isTripConflict(err)) return; // the trip-conflict effect shows the toast and the latest trip
      if (isPlanGenerationFailed(err)) showPlanGenerationFailed();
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
      setPlanFailed(false);
      setCurrentSaveStatus("Saved to cloud");
      flash("Updated trip dates and replanned your itinerary.", 4000);
    } catch (err) {
      setCurrentSaveStatus("Saved locally");
      if (isTripConflict(err)) {
        // the trip-conflict effect shows the toast and the latest trip, with its own dates
      } else if (isPlanGenerationFailed(err)) {
        // The dates were saved but the plan wasn't replanned: show the plan as it's stored, not the local guess.
        showPlanGenerationFailed();
        await refreshWorkspaceRef.current?.({ force: true });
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
          if (isMounted && isPlanGenerationFailed(genErr)) showPlanGenerationFailed();
        }
      }
      if (!isMounted) return;
      if (!force && showingCache && !planUntouched()) return; // the traveler's edits win; they save on their own

      if (trip?.startDate && trip?.endDate) {
        persistTripDatesToStorage(tripId, trip.startDate, trip.endDate);
      }
      const fresh = workspaceFromPlan(trip, plan, route);
      showWorkspace(fresh);
      setFreshRouteFor(tripId);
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
          if (isMounted) {
            setAccessKind(accessReason(err));
            setAccessDenied(true);
          }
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
          setAccessKind(accessReason(err));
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
  }, [tripId, onLocationsChange, loadAttempt]);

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

  // Copy to My Trips: signed out, sign in first and come back here with the dialog open (?copy=1).
  const [isCopyOpen, setIsCopyOpen] = useState(false);
  // Starting the trip (Story 5): it then opens day by day, on Day 1, as itself and its shared photo album (/trip-album).
  const [isStartOpen, setIsStartOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const startTripNow = async () => {
    if (!tripId) return;
    setStarting(true);
    setStartError(null);
    try {
      await flushPlanSave(); // what's being saved goes in first
      await startTrip(tripId);
      router.push(`/trip-album?id=${encodeURIComponent(tripId)}`);
    } catch (err) {
      setStartError(err instanceof ApiError ? err.message : "We couldn't start the trip. Try again.");
      setStarting(false);
    }
  };
  const copyAfterSignIn = searchParams.get("copy") === "1";
  const communityViaParam = searchParams.get("via") === "browse" ? "&via=browse" : "";
  // Only for trips the viewer isn't on (a premade or community trip, a shared link): not their own or ones they're
  // invited to, which they already have. Signed out, nobody is on it yet.
  const canCopy = Boolean(tripId && loadedTrip && !myRole);
  const showCopyDialog = canCopy && (isCopyOpen || (copyAfterSignIn && Boolean(firebaseUser)));
  const handleCopy = () => {
    if (!tripId) return;
    if (!firebaseUser) {
      const back = `/trip-planning?id=${encodeURIComponent(tripId)}${communityViaParam}&copy=1`;
      router.push(`${routes.login}?next=${encodeURIComponent(back)}`);
      return;
    }
    setIsCopyOpen(true);
  };
  const closeCopy = () => {
    setIsCopyOpen(false);
    if (copyAfterSignIn && tripId) router.replace(`/trip-planning?id=${encodeURIComponent(tripId)}${communityViaParam}`);
  };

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

  // The group packing list (Sprint 3, Story 4): its own page, like the calendar. Members only.
  const handleViewPacking = tripId
    ? () => {
        void flushPlanSave();
        router.push(routes.tripPacking(tripId));
      }
    : undefined;

  // The group budget (Sprint 3, Story 6): its own page too. Members only.
  const handleViewBudget = tripId
    ? () => {
        void flushPlanSave();
        prefetchGroupBudget(tripId); // already on its way if the Trip menu started it
        router.push(routes.tripBudget(tripId));
      }
    : undefined;

  // Opening the Trip menu starts loading the pages it links to (their code, and the budget's numbers, which take the
  // longest), so the one picked opens without waiting on all of it.
  const warmTripPages = React.useCallback(() => {
    if (!tripId || !myRole) return;
    router.prefetch(routes.tripBudget(tripId));
    router.prefetch(routes.tripPacking(tripId));
    router.prefetch(`/calendar?id=${encodeURIComponent(tripId)}`);
    prefetchGroupBudget(tripId);
    // Version history is in the same menu: its list starts loading as the menu opens (owners and editors only).
    if (canEditMustVisit) prefetchTripVersions(tripId, loadedTrip?.version);
  }, [tripId, myRole, router, canEditMustVisit, loadedTrip?.version]);

  // Owners and editors can rearrange the plan (and a preview without a saved trip is the viewer's own).
  const canEditPlan = (!tripId || canEditMustVisit) && previewChange === null && versionPreview === null && regen === null;
  // Someone who can only look at the trip (a visitor, a shared link): nothing they do is saved, so no save status.
  const viewOnly = Boolean(tripId) && !canEditMustVisit;
  // The group budget (Story S3-6): a member logs what they spent at a stop from its card, and sees what the group
  // spent there, the way the album has photos and journal notes on each place. Members only.
  const isTripMember = Boolean(tripId && myRole);
  const groupBudget = useGroupBudget(tripId, isTripMember);
  const [expenseEditor, setExpenseEditor] = useState<
    { key: number; expense: Expense | null; preset: ExpensePreset | null } | null
  >(null);
  const [expenseNotice, setExpenseNotice] = useState<string | null>(null);
  const placesToLog = useMemo(() => expensePlacesFrom(locations), [locations]);
  // A community or premade trip opened from Browse Trips or the homepage (their links add ?via=browse), by someone
  // not on it: just the plan, without the traveler count, flights, hotels, weather or additional activities. A trip
  // opened from a share link keeps those.
  const communityView = viewOnly && searchParams.get("via") === "browse";
  // Browse Trips and the homepage now open trips in their own showcase (/trip-preview): a link made before that
  // (with ?via=browse) goes there, for anyone who can only look at the trip.
  useEffect(() => {
    if (communityView && tripId) router.replace(routes.tripPreview(tripId));
  }, [communityView, tripId, router]);
  // A trip whose planning is finished opens, for its people, as the trip and its photo album (its owner can take it
  // back to planning from there). Anyone else looking at a shared trip still sees it here.
  const finishedForMe = Boolean(loadedTrip?.finishedAt && myRole);
  useEffect(() => {
    if (finishedForMe && tripId) router.replace(`/trip-album?id=${encodeURIComponent(tripId)}`);
  }, [finishedForMe, tripId, router]);
  const previewSource = React.useMemo(
    () => previewChange ?? regen?.result ?? (versionPreview ? { preview: { days: versionPreview.days } } : null),
    [previewChange, regen, versionPreview]
  );
  const preview = React.useMemo(
    () => (previewSource ? previewLocations(locations, previewSource) : null),
    [locations, previewSource]
  );
  const previewTags = previewChange || regen ? PREVIEW_TAG : VERSION_TAG;

  // A version being previewed is compared with the trip again when the trip changes (another member's edit, or a
  // restore here that hit a conflict); a version that's gone, or is now the trip itself, ends the preview.
  const previewedVersion = versionPreview?.version.version ?? null;
  const previewComparedAt = useRef<number | undefined>(undefined);
  useEffect(() => {
    const shownVersion = loadedTrip?.version;
    if (!tripId || previewedVersion === null || previewComparedAt.current === shownVersion) return;
    let cancelled = false;
    getTripVersionPreview(tripId, previewedVersion)
      .then((shown) => {
        if (cancelled) return;
        previewComparedAt.current = shownVersion;
        setVersionPreview(shown);
      })
      .catch(() => {
        if (!cancelled) setVersionPreview(null);
      });
    return () => {
      cancelled = true;
    };
  }, [tripId, previewedVersion, loadedTrip?.version]);
  // Imported flights and hotels are shown on their cards (the flight card, the days' hotel bars), not as stops:
  // their stop stays in the plan (it holds the day's time for them), but the itinerary and map leave it out.
  // Removing one is on its card.
  const onCardBookingIds = React.useMemo(() => cardBookingIds(loadedTrip?.pinnedItems), [loadedTrip?.pinnedItems]);
  // Imported hotels, by the dates they cover: each day's hotel bar shows the booked one instead of a suggestion.
  const bookedHotels = React.useMemo(() => bookedHotelsByDate(loadedTrip?.pinnedItems), [loadedTrip?.pinnedItems]);
  // What the itinerary and map show: the trip's stops, or the previewed change's.
  const shownLocations = React.useMemo(
    () => withoutFlightStops(preview?.locations ?? locations, onCardBookingIds),
    [preview?.locations, locations, onCardBookingIds],
  );
  const editDays = React.useMemo(() => planDays(planDaysState, locations), [planDaysState, locations]);

  const dayGroups = React.useMemo<DayGroupedLocations[]>(() => {
    if (planDaysState.length === 0) return groupLocationsByDayAndTime(shownLocations);
    return planDaysState.map((day) => {
      const visits = visitsOn(shownLocations, day.dayNumber);
      return {
        dayNumber: day.dayNumber,
        dayTitle: day.dayTitle,
        dayDate: day.dayDate,
        dayWeather: day.dayWeather,
        dayReasons: day.dayReasons,
        locations: visits,
        totalStops: visits.length,
        planDate: day.planDate,
        kind: day.kind,
      };
    });
  }, [shownLocations, planDaysState]);

  // Helper to extract city/town name for a given day
  const getDayCity = React.useCallback((dayGroup: DayGroupedLocations, trip: TripResponse | null): string => {
    if (trip?.tripType === "destination" && trip?.primaryDestination) {
      return trip.primaryDestination.split(",")[0].trim().toLowerCase();
    }
    if (dayGroup.dayTitle) {
      const titleWithoutPrefix = dayGroup.dayTitle.replace(/^Day\s+\d+:\s*/i, "").trim();
      if (titleWithoutPrefix) {
        if (titleWithoutPrefix.includes(" to ")) {
          const parts = titleWithoutPrefix.split(" to ");
          return parts[parts.length - 1].split(",")[0].trim().toLowerCase();
        }
        return titleWithoutPrefix.split(",")[0].trim().toLowerCase();
      }
    }
    if (dayGroup.locations && dayGroup.locations.length > 0) {
      const lastLoc = dayGroup.locations[dayGroup.locations.length - 1];
      const addr = lastLoc.address || lastLoc.formattedAddress || lastLoc.formatted_address;
      if (addr) {
        const parts = addr.split(",");
        if (parts.length >= 2) {
          return parts[parts.length - 2].trim().toLowerCase();
        }
      }
      return lastLoc.name.split(",")[0].trim().toLowerCase();
    }
    return (trip?.primaryDestination || "trip").split(",")[0].trim().toLowerCase();
  }, []);

  const hotelsEnabled = (loadedTrip?.preferences?.suggestHotels ?? profile?.preferences?.suggestHotels) !== false;
  const flightsEnabled =
    (loadedTrip?.preferences?.suggestTransport ?? profile?.preferences?.suggestTransport) !== false;
  // A destination trip's extra destinations: side trips from its main one.
  // The extra destinations' names as the traveler gave them (`additionalStops`, or the stops after the first), else
  // the names the plan's days carry.
  const extraDestinationNames = React.useMemo(() => {
    if (loadedTrip?.additionalStops?.length) return loadedTrip.additionalStops;
    const saved = (loadedTrip?.stops ?? []).slice(1).map((st) => st.name).filter((n): n is string => Boolean(n));
    if (saved.length > 0) return saved;
    const fromPlan = new Map<number, string>();
    for (const d of rawPlanDays) {
      if (d.stopIndex != null && d.stopIndex >= 1 && d.stopName && !fromPlan.has(d.stopIndex)) fromPlan.set(d.stopIndex, d.stopName);
    }
    return [...fromPlan.entries()].sort((x, y) => x[0] - y[0]).map(([, name]) => name);
  }, [rawPlanDays, loadedTrip?.additionalStops, loadedTrip?.stops]);
  const extraDestinations = extraDestinationNames.length;

  // Road trips sleep somewhere new most nights: the hotels for each night (a stop's stay, or a night on the road)
  // come from one request per generated plan, and the picked day's go on the map.
  // `failed`: the request itself failed. Either way the lookup is over, which is what "hotels can't be located" needs.
  const [stayHotelsFor, setStayHotelsFor] = useState<{ tripId: string; stays: StayHotels[]; failed?: boolean } | null>(null);
  // The trip whose (single, destination-trip) hotel lookup has finished, with hotels or without.
  const [tripHotelsLookedUp, setTripHotelsLookedUp] = useState<string | null>(null);
  // The stays' hotels as last seen on this trip, so the map shows its hotel pins the moment it opens, until the
  // request for fresh ones answers.

  const stayHotelsKey = React.useMemo(
    () => rawPlanDays.map((d) => `${d.date}:${d.stopIndex ?? ""}:${d.overnight ?? ""}`).join("|"),
    [rawPlanDays]
  );
  // Only for the same plan (its days, stops and overnights): after the plan is regenerated, a remembered stay may be
  // in another city on the same date.
  const remembered = React.useMemo(() => readRememberedStays(tripId, stayHotelsKey), [tripId, stayHotelsKey]);
  const stayHotels = React.useMemo(
    () => (stayHotelsFor && stayHotelsFor.tripId === tripId ? stayHotelsFor.stays : remembered),
    [stayHotelsFor, tripId, remembered]
  );
  useEffect(() => {
    const perStay =
      (loadedTrip?.tripType ?? tripType) === "road_trip" ||
      ((loadedTrip?.tripType ?? tripType) === "destination" && extraDestinations > 0);
    if (!hotelsEnabled || !perStay || !tripId || pageLoading || stayHotelsKey === "") return;
    let cancelled = false;
    getTripStayHotels(tripId)
      .then((res) => {
        if (cancelled) return;
        setStayHotelsFor({ tripId, stays: res.stays ?? [] });
        rememberStays(tripId, stayHotelsKey, res.stays ?? []);
      })
      .catch(() => {
        // non-blocking: the map shows no hotel pins and the days say hotels can't be located
        if (!cancelled) setStayHotelsFor({ tripId, stays: [], failed: true });
      });
    return () => {
      cancelled = true;
    };
  }, [hotelsEnabled, tripId, pageLoading, stayHotelsKey, loadedTrip?.tripType, tripType, extraDestinations]);

  // A destination trip's flights to its extra destinations (or the notice that they are driven), once it has a plan.
  const [sideTripFlightsFor, setSideTripFlightsFor] = useState<{ tripId: string; flights: SideTripFlights } | null>(null);
  const sideTripFlights =
    flightsEnabled && sideTripFlightsFor && sideTripFlightsFor.tripId === tripId ? sideTripFlightsFor.flights : null;
  // The flight picked for each extra-destination leg (by leg index) in place of the one found: shown on the map and
  // counted by the cost tracker at once, and saved with the trip (then it is the leg's own flight, read back as such).
  const [sideLegPicksFor, setSideLegPicksFor] = useState<{ tripId: string | null; picks: Record<number, FlightRouteResult> }>(
    { tripId: null, picks: {} }
  );
  const sideLegPicks = React.useMemo(
    () => (sideLegPicksFor.tripId === tripId ? sideLegPicksFor.picks : {}),
    [sideLegPicksFor, tripId]
  );
  // The step after a flight is picked (afterFlightPicked, below), current on every render for the callback here.
  const afterFlightPickedRef = useRef<((before: FlightRouteResult | null | undefined, picked: FlightRouteResult) => void) | null>(null);
  const pickSideLeg = React.useCallback(
    (legIndex: number, flight: FlightRouteResult) => {
      setSideLegPicksFor((prev) => ({
        tripId,
        picks: { ...(prev.tripId === tripId ? prev.picks : {}), [legIndex]: flight },
      }));
      const leg = sideTripFlights?.legs.find((l) => l.index === legIndex);
      const key = (f: FlightRouteResult) => (f.id || f.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
      const optionIndex = leg?.options?.findIndex((o) => key(o) !== "" && key(o) === key(flight)) ?? -1;
      if (!tripId || optionIndex < 0) return; // nothing to match it to: the pick stays for this visit only
      const before = sideLegPicks[legIndex] ?? leg?.flight ?? null;
      void selectSideTripFlight(tripId, legIndex, optionIndex)
        .then((saved) => {
          setSideTripFlightsFor({ tripId, flights: saved });
          afterFlightPickedRef.current?.(before, flight);
          setSideLegPicksFor((prev) => {
            if (prev.tripId !== tripId) return prev;
            const rest = { ...prev.picks };
            delete rest[legIndex]; // saved: the leg's own flight now
            return { tripId, picks: rest };
          });
        })
        .catch(() => {
          // not saved (the trip changed meanwhile, or offline): the pick still shows for this visit
        });
    },
    [tripId, sideTripFlights, sideLegPicks]
  );
  // The flights of a destination trip (A to B, B to C, C to B, B to A…), each a pseudo-day in the day bar: no itinerary
  // day, just that flight's path highlighted on the map.
  const [pickedFlightLeg, setPickedFlightLeg] = useState<number | null>(null);
  const isDestinationTrip = (loadedTrip?.tripType ?? tripType) === "destination";
  const shownSuggestedPlace = isAddStopsOpen && additionalMenuTab === "places" ? pickedSuggestedPlace : null;
  // Adding the picked place to the trip, then on to the trip's form to regenerate it with the place in.
  const [addingPlace, setAddingPlace] = useState<{ placeId: string; error: string | null } | null>(null);
  const addSuggestedPlace = async (place: SuggestedPlace) => {
    if (!tripId) return;
    setAddingPlace({ placeId: place.placeId, error: null });
    try {
      await addTripAdditionalLocation(tripId, place);
      router.push(`/trips/create?edit=${encodeURIComponent(tripId)}`);
    } catch (err: unknown) {
      setAddingPlace({
        placeId: place.placeId,
        error: err instanceof Error ? err.message : `Couldn't add ${place.name}. Please try again.`,
      });
    }
  };
  const focusPlace = React.useMemo(
    () =>
      shownSuggestedPlace
        ? { id: shownSuggestedPlace.placeId, name: shownSuggestedPlace.name, lat: shownSuggestedPlace.latitude,
            lng: shownSuggestedPlace.longitude }
        : null,
    [shownSuggestedPlace],
  );

  // A road trip's route is the planner's own order (a round trip's way home, the cities added on the way): until the
  // server's arrives, a kept copy may be out of date and a line drawn through the pins takes the wrong roads, so the
  // map waits for it, briefly covered, and draws the right route once. It stops waiting after ROUTE_WAIT_MS.
  const [routeWaitOverFor, setRouteWaitOverFor] = useState<string | null>(null);
  const routePending =
    Boolean(tripId) && !isDestinationTrip && freshRouteFor !== tripId && routeWaitOverFor !== tripId;
  useEffect(() => {
    if (!routePending || !tripId) return;
    const timer = setTimeout(() => setRouteWaitOverFor(tripId), ROUTE_WAIT_MS);
    return () => clearTimeout(timer);
  }, [routePending, tripId]);
  // Where each stop of the plan is: the middle of the places its days visit, which is what the plan itself placed there.
  const stopCenters = React.useMemo(() => {
    const dayStop = new Map<number, number>();
    rawPlanDays.forEach((d, i) => {
      if (d.stopIndex != null) dayStop.set((d.dayIndex ?? i) + 1, d.stopIndex);
    });
    const sums = new Map<number, { lat: number; lng: number; n: number }>();
    for (const loc of locations) {
      const stop = dayStop.get(loc.dayNumber ?? 1);
      const at = getNormalizedCoords(loc);
      if (stop == null || !at) continue;
      const acc = sums.get(stop) ?? { lat: 0, lng: 0, n: 0 };
      sums.set(stop, { lat: acc.lat + at.lat, lng: acc.lng + at.lng, n: acc.n + 1 });
    }
    return new Map([...sums].map(([stop, v]) => [stop, { lat: v.lat / v.n, lng: v.lng / v.n }]));
  }, [rawPlanDays, locations]);
  // Each flight's legs reach the map at the airports it really uses: the home flight shown (the one picked, else the
  // trip's), and each side trip's flight (the traveler's pick for that leg, else the one found).
  const homeFlightForMap = selectedFlight ?? loadedTrip?.flightRoute?.flight ?? null;
  // A flight the traveler booked is the trip's flight: its confirmation number is on its booking (members only).
  const bookedFlightConfirmation = React.useMemo(() => {
    const flight = loadedTrip?.flightRoute?.flight;
    if (flight?.provider !== "booking" || !flight.id?.startsWith("booking-")) return null;
    return bookingOf(loadedTrip?.pinnedItems, flight.id.slice("booking-".length))?.confirmationNumber ?? null;
  }, [loadedTrip?.flightRoute?.flight, loadedTrip?.pinnedItems]);
  const bookedFlightRows = React.useMemo(
    () => bookedFlights(loadedTrip?.pinnedItems, loadedTrip?.flightRoute?.flight?.id),
    [loadedTrip?.pinnedItems, loadedTrip?.flightRoute?.flight?.id],
  );
  const sideTripsForMap = React.useMemo(
    () => sideTripFlights?.legs.map((leg) => ({ ...leg, flight: sideLegPicks[leg.index] ?? leg.flight ?? null })) ?? null,
    [sideTripFlights, sideLegPicks],
  );
  const flightLegs = React.useMemo(
    () =>
      isDestinationTrip
        ? attachAirports(buildFlightLegs({
            coordsByName: Object.fromEntries([
              [loadedTrip?.primaryDestination || loadedTrip?.stops?.[0]?.name || "", stopCenters.get(0)],
              ...extraDestinationNames.map((name, i) => [name, stopCenters.get(i + 1)] as const),
            ]),
            origin: loadedTrip?.startingCity,
            hub: loadedTrip?.primaryDestination || loadedTrip?.stops?.[0]?.name || rawPlanDays.find((d) => d.stopIndex === 0)?.stopName,
            extras: extraDestinationNames,
            homeFlightExists: loadedTrip?.flightRoute?.hasFlight !== false,
            extrasFlown: sideTripFlights?.mode !== "road",
          }), { homeFlight: homeFlightForMap, sideTrips: sideTripsForMap })
        : [],
    [isDestinationTrip, loadedTrip?.startingCity, loadedTrip?.primaryDestination, loadedTrip?.stops, rawPlanDays, extraDestinationNames, stopCenters,
      loadedTrip?.flightRoute?.hasFlight, sideTripFlights?.mode, homeFlightForMap, sideTripsForMap],
  );
  // Each flight where it happens among the days (the day bar), in the same order as the map's.
  const placedFlightLegs = React.useMemo(
    () => placeFlightLegs(flightLegs, rawPlanDays.map((d) => d.stopIndex), rawPlanDays.map((d) => d.kind)),
    [flightLegs, rawPlanDays],
  );
  const activeFlightLeg = pickedFlightLeg != null && pickedFlightLeg < flightLegs.length ? pickedFlightLeg : null;
  // The additional destinations' flights that fly each leg between destinations (placed between their days in the
  // itinerary); the rest (driven, or not matched to a leg) are listed on the flight card above the days.
  const sideLegMatches = React.useMemo(
    () => placedFlightLegs.map((leg) => matchSideLeg(leg, sideTripFlights?.legs)),
    [placedFlightLegs, sideTripFlights],
  );
  const unplacedSideLegs = React.useMemo(
    () => (sideTripFlights?.legs ?? []).filter((side) => !sideLegMatches.some((m) => m?.leg.index === side.index)),
    [sideTripFlights, sideLegMatches],
  );
  useEffect(() => {
    if ((loadedTrip?.tripType ?? tripType) !== "destination" || extraDestinations === 0) return;
    if (!flightsEnabled) return; // flight suggestions switched off for this trip: none asked for or shown
    if (!tripId || pageLoading || stayHotelsKey === "") return;
    let cancelled = false;
    getTripSideTripFlights(tripId)
      .then((flights) => {
        if (!cancelled) setSideTripFlightsFor({ tripId, flights });
      })
      .catch(() => {
        // non-blocking: the plan stands without the panel
      });
    return () => {
      cancelled = true;
    };
  }, [tripId, pageLoading, stayHotelsKey, loadedTrip?.tripType, tripType, extraDestinations, flightsEnabled]);

  // The stay (a stop's, or a night on the road) the given day sleeps in, once the road trip's hotels have loaded.
  // A round trip's last day is the drive home: no night is slept, so no hotel is shown or pinned for it, not even
  // last night's (the day's line starts where the road was left instead). A one-way trip ends at its destination's
  // hotel, so its last day keeps it.
  const lastDayNumber = React.useMemo(
    () => (dayGroups.length > 0 ? Math.max(...dayGroups.map((g) => g.dayNumber)) : null),
    [dayGroups]
  );
  const isRoundRoadTrip =
    (loadedTrip?.tripType ?? tripType) === "road_trip" &&
    Boolean(loadedTrip?.roundTrip ?? loadedTrip?.isRoundTrip ?? loadedTrip?.preferences?.roundTrip);
  // The way home needs no hotel: a round road trip's last day, and a destination trip's day home (its flights only).
  const homeBoundDay = React.useCallback(
    (dayNumber: number | null | undefined) =>
      dayNumber != null &&
      ((isRoundRoadTrip && dayNumber === lastDayNumber) ||
        planDaysState.find((d) => d.dayNumber === dayNumber)?.kind === "departure"),
    [isRoundRoadTrip, lastDayNumber, planDaysState]
  );
  const stayForDayNumber = React.useCallback(
    (dayNumber: number): StayHotels | null => {
      if (homeBoundDay(dayNumber)) return null;
      const date = planDaysState.find((d) => d.dayNumber === dayNumber)?.planDate;
      return date ? stayHotels.find((st) => st.dates.includes(date)) ?? null : null;
    },
    [planDaysState, stayHotels, homeBoundDay]
  );
  // A road trip with its own hotels per night never falls back to the trip-wide hotel (the final destination's).
  // Each night's hotel comes from the place that night is slept: on a road trip, and on a destination trip with extra
  // destinations (the main one and each side trip). A single destination keeps the one trip-wide hotel.
  const isRoadTripHotels =
    (loadedTrip?.tripType ?? tripType) === "road_trip" ||
    ((loadedTrip?.tripType ?? tripType) === "destination" && extraDestinations > 0);
  // What the cost tracker adds up: every stay with its hotel (the traveler's pick, else the suggested one), and
  // every extra-destination leg with its flight.
  const trackerStays = React.useMemo<StayCost[]>(
    () =>
      stayHotels.map((st) => ({
        name: st.name,
        checkInDate: st.checkInDate,
        nights: st.nights,
        hotel: st.hotels.hotel ?? st.hotels.options[0] ?? null,
      })),
    [stayHotels]
  );
  const trackerSideTrips = React.useMemo<SideTripsCost | null>(() => {
    if (!sideTripFlights || sideTripFlights.legs.length === 0) return null;
    return {
      mode: sideTripFlights.mode === "road" ? "road" : "flight",
      legs: sideTripFlights.legs.map((leg) => ({
        label: `${leg.origin.split(",")[0]} → ${leg.destination.split(",")[0]}`,
        flight: sideLegPicks[leg.index] ?? leg.flight ?? null,
      })),
    };
  }, [sideTripFlights, sideLegPicks]);

  // A destination trip's day home holds only the way home: its flights (the picks), and checking out. The same entries
  // the calendar shows (lib/calendarLogistics).
  const logisticsByDate = React.useMemo(
    () =>
      buildTripLogistics({
        dates: rawPlanDays.map((d) => d.date),
        tripType: loadedTrip?.tripType ?? tripType,
        homeFlight: flightsEnabled ? selectedFlight ?? loadedTrip?.flightRoute?.flight ?? null : null,
        originName: loadedTrip?.startingCity,
        destinationName: loadedTrip?.primaryDestination ?? loadedTrip?.destinationSummary,
        sideTripFlights,
        sideLegPicks,
        planDays: rawPlanDays,
        hotelsEnabled,
        stays: stayHotels,
        hotelOptions: loadedTrip?.hotelOptions ?? null,
        pinnedItems: loadedTrip?.pinnedItems ?? null,
      }),
    [rawPlanDays, loadedTrip, tripType, flightsEnabled, selectedFlight, sideTripFlights, sideLegPicks, hotelsEnabled,
     stayHotels]
  );

  // Whether to say "Hotels cannot be located currently" for a day: the lookup has finished and found no lodging for it.
  // While it is still looking, the day says nothing (no flash of the message before the hotels arrive).
  const hotelsUnavailableForDay = React.useCallback(
    (dayNumber: number): boolean => {
      if (!hotelsEnabled || !tripId || homeBoundDay(dayNumber)) return false; // the way home needs no hotel
      if (isRoadTripHotels) {
        if (stayHotelsFor?.tripId !== tripId) return false;
        const stay = stayForDayNumber(dayNumber);
        return !stay || !stay.hotels.hasHotels || stay.hotels.options.length === 0;
      }
      return tripHotelsLookedUp === tripId && (loadedTrip?.hotelOptions?.options?.length ?? 0) === 0 && !selectedHotel;
    },
    [hotelsEnabled, tripId, isRoadTripHotels, stayHotelsFor, stayForDayNumber, tripHotelsLookedUp, loadedTrip, selectedHotel,
     homeBoundDay]
  );

  // Whether the hotels a day's route starts and ends at have been looked up (found or not), so the map can draw it once.
  const dayRouteDataReady =
    !hotelsEnabled ||
    !tripId ||
    (isRoadTripHotels
      ? stayHotelsFor?.tripId === tripId || stayHotels.length > 0
      : tripHotelsLookedUp === tripId || (loadedTrip?.hotelOptions?.options?.length ?? 0) > 0 || Boolean(selectedHotel));

  // Retrieve hotel for a specific day: checks day override, city hotel, or default trip hotel
  const getHotelForDay = React.useCallback(
    (dayGroup: DayGroupedLocations): HotelOption | null => {
      if (!hotelsEnabled || homeBoundDay(dayGroup.dayNumber)) return null;
      if (dayHotels[dayGroup.dayNumber]) return dayHotels[dayGroup.dayNumber];
      if (isRoadTripHotels) {
        // Each night is somewhere new: this day's hotel is the one at the place it ends, never the trip-wide one
        // (the final destination's). Nothing until that place's hotels are found.
        const stay = stayForDayNumber(dayGroup.dayNumber);
        return stay ? stay.hotels.hotel ?? stay.hotels.options[0] ?? null : null;
      }
      const city = getDayCity(dayGroup, loadedTrip);
      if (city && cityHotels[city]) return cityHotels[city];
      return selectedHotel ?? loadedTrip?.hotelOptions?.hotel ?? null;
    },
    [hotelsEnabled, dayHotels, cityHotels, selectedHotel, loadedTrip, getDayCity, isRoadTripHotels, stayForDayNumber,
     homeBoundDay]
  );

  // When a user selects a hotel for a day, update the hotel for that day AND all days in that same city/town
  const handleHotelSelectForDay = React.useCallback(
    (dayNumber: number, hotel: HotelOption) => {
      const stay = isRoadTripHotels ? stayForDayNumber(dayNumber) : null;
      if (isRoadTripHotels && !stay) return; // no stay found for this day: nothing to pick for
      if (stay) {
        // A pick for one place the road trip sleeps: every night of that stay, and no other place's. It is saved
        // with the trip, so it is there next visit.
        setStayHotelsFor((prev) =>
          prev && prev.tripId === tripId
            ? {
                ...prev,
                stays: prev.stays.map((st) =>
                  st.checkInDate === stay.checkInDate && st.kind === stay.kind
                    ? { ...st, hotels: { ...st.hotels, hotel } }
                    : st
                ),
              }
            : prev
        );
        if (tripId && canEditPlan) {
          selectStayHotel(tripId, { checkInDate: stay.checkInDate, kind: stay.kind, hotelId: hotel.id }).catch(() => {
            // The pick still holds for this visit; saving it again happens on the next pick.
          });
        }
        setDayHotels((prev) => {
          const next = { ...prev };
          for (const g of planDaysState) {
            if (g.planDate && stay.dates.includes(g.planDate)) next[g.dayNumber] = hotel;
          }
          return next;
        });
        return;
      }
      setSelectedHotel(hotel);
      const dayGroup = dayGroups.find((g) => g.dayNumber === dayNumber);
      const city = dayGroup ? getDayCity(dayGroup, loadedTrip) : "";

      if (city) {
        setCityHotels((prev) => ({ ...prev, [city]: hotel }));
      }

      setDayHotels((prev) => {
        const next = { ...prev };
        dayGroups.forEach((dg) => {
          if (!city || getDayCity(dg, loadedTrip) === city) {
            next[dg.dayNumber] = hotel;
          }
        });
        return next;
      });

      if (tripId && canEditPlan) {
        const opts = loadedTrip?.hotelOptions?.options || [];
        const idx = opts.findIndex((o) => o.id === hotel.id || o.name === hotel.name);
        selectTripHotel(tripId, {
          optionIndex: idx >= 0 ? idx : undefined,
          hotelId: hotel.id,
        }).catch(() => {
          // The pick still holds for this visit; saving it again happens on the next pick.
        });
      }
    },
    [dayGroups, loadedTrip, tripId, getDayCity, canEditPlan, isRoadTripHotels, stayForDayNumber, planDaysState]
  );

  // Pre-select suggested hotel across days/cities when trip hotelOptions are loaded
  useEffect(() => {
    if (!hotelsEnabled || isRoadTripHotels) return; // a road trip's days each get their own (see getHotelForDay)
    const defaultHotel = loadedTrip?.hotelOptions?.hotel;
    if (!defaultHotel) return;

    if (!selectedHotel) {
      setSelectedHotel(defaultHotel);
    }

    setCityHotels((prev) => {
      const primaryCity = (loadedTrip?.primaryDestination || "").split(",")[0].trim().toLowerCase();
      if (primaryCity && !prev[primaryCity]) {
        return { ...prev, [primaryCity]: defaultHotel };
      }
      return prev;
    });

    setDayHotels((prev) => {
      if (Object.keys(prev).length === 0 && dayGroups.length > 0) {
        const next: Record<number, HotelOption> = {};
        dayGroups.forEach((dg) => {
          next[dg.dayNumber] = defaultHotel;
        });
        return next;
      }
      return prev;
    });
  }, [loadedTrip?.hotelOptions?.hotel, hotelsEnabled, isRoadTripHotels, dayGroups, loadedTrip?.primaryDestination, selectedHotel]);

  // If hotels are enabled but not yet fetched for this saved trip, pre-fetch them so they are pre-selected. Once
  // per trip per visit: a trip with no hotels answers with an empty list, which mustn't ask again (each ask costs a
  // provider search and Firestore reads).
  const hotelsAskedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!hotelsEnabled || !tripId || pageLoading || !loadedTrip) return;
    if (loadedTrip.hotelOptions?.options && loadedTrip.hotelOptions.options.length > 0) return;
    if (hotelsAskedFor.current === tripId) return;
    hotelsAskedFor.current = tripId;
    const askedFor = tripId;
    getTripHotels(tripId)
      .then((res) => {
        // Still this trip (the page may have moved to another meanwhile); other re-renders don't drop the answer.
        if (!res || hotelsAskedFor.current !== askedFor) return;
        if (res.hotel) setSelectedHotel((current) => current ?? res.hotel ?? null);
        setLoadedTrip((prev) => (prev ? { ...prev, hotelOptions: res } : prev));
        setTripHotelsLookedUp(askedFor);
      })
      .catch(() => {
        // Non-blocking: the days say hotels can't be located
        if (hotelsAskedFor.current === askedFor) setTripHotelsLookedUp(askedFor);
      });
  }, [hotelsEnabled, tripId, pageLoading, loadedTrip]);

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
            // A shared trip's days have no dates to show: the day's own "Day N" title says which it is.
            displayDate = hiddenDayLabel(tripStartDate) ? "" : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
          }
        } catch {
          // ignore
        }
      }
      const activeHotel = getHotelForDay(group);
      return {
        dayNumber: group.dayNumber,
        dayTitle: group.dayTitle,
        displayDate,
        totalStops: group.totalStops,
        hotelName: activeHotel?.name,
        hotelNightPrice: activeHotel?.pricePerNightUsd,
      };
    });
  }, [dayGroups, tripStartDate, getHotelForDay]);

  // Derive active day filter: resets to null if selected day is not in current dayGroups
  const activeDayFilter =
    selectedDayFilter !== null && dayGroups.some((g) => g.dayNumber === selectedDayFilter)
      ? selectedDayFilter
      : null;

  const activeDayGroup = React.useMemo(() => {
    if (activeDayFilter != null) {
      return dayGroups.find((g) => g.dayNumber === activeDayFilter) || dayGroups[0] || null;
    }
    return dayGroups[0] || null;
  }, [dayGroups, activeDayFilter]);

  const activeDayHotel = React.useMemo(() => {
    if (!hotelsEnabled) return null;
    if (!activeDayGroup) return isRoadTripHotels ? null : selectedHotel ?? loadedTrip?.hotelOptions?.hotel ?? null;
    return getHotelForDay(activeDayGroup);
  }, [hotelsEnabled, activeDayGroup, getHotelForDay, selectedHotel, loadedTrip, isRoadTripHotels]);

  // What the budget counts, shared by the tracker and the header's figure so the two always agree: the chosen flight
  // home (one with a real fare), each side-trip flight, every stay's hotel (or a single destination's one hotel).
  const budgetHotel = isRoadTripHotels ? activeDayHotel : activeDayHotel ?? selectedHotel ?? loadedTrip?.hotelOptions?.hotel;
  const budgetStays = hotelsEnabled && isRoadTripHotels ? trackerStays : null;
  const liveBudgetTotal = React.useMemo(() => {
    if (!planBudget) return null;
    const homeFlight = [selectedFlight, loadedTrip?.flightRoute?.flight].find((f) => fareOf(f) != null) ?? null;
    return liveTripBudget({ summary: planBudget, visits: locations, homeFlight, sideTrips: trackerSideTrips,
                            stays: budgetStays, hotel: budgetHotel }).live.totalUsd;
  }, [planBudget, locations, selectedFlight, loadedTrip?.flightRoute?.flight, trackerSideTrips, budgetStays, budgetHotel]);

  // The picked day's drive on the route (km from the start) and the hotels for the night it ends in.
  const activeDayPlan = React.useMemo(() => {
    if (activeDayFilter === null) return null;
    const date = planDaysState.find((d) => d.dayNumber === activeDayFilter)?.planDate;
    return date ? rawPlanDays.find((d) => d.date === date) ?? null : null;
  }, [activeDayFilter, planDaysState, rawPlanDays]);
  const dayRouteSpan = React.useMemo(() => {
    if (activeDayFilter === null || !activeDayPlan) return null;
    const { routeFromKm: from, routeToKm: to } = activeDayPlan;
    if (from == null || to == null) return null;
    const totalKm = Math.max(0, ...rawPlanDays.map((d) => d.routeToKm ?? 0));
    return totalKm > 0 ? { fromKm: from, toKm: to, totalKm } : null;
  }, [activeDayFilter, activeDayPlan, rawPlanDays]);
  // The hotel the night before the picked day: where the day's route starts from.
  const dayStartHotel = React.useMemo(() => {
    // The way home shows no hotel at all: the day's line starts where the road was left last night instead.
    if (!hotelsEnabled || activeDayFilter === null || homeBoundDay(activeDayFilter)) return null;
    const before = dayGroups
      .filter((g) => g.dayNumber < activeDayFilter)
      .sort((a, b) => b.dayNumber - a.dayNumber)[0];
    return before ? getHotelForDay(before) : null;
  }, [hotelsEnabled, activeDayFilter, dayGroups, getHotelForDay, homeBoundDay]);
  const dayHotelOptions = React.useMemo(() => {
    if (activeDayFilter === null || !activeDayPlan || homeBoundDay(activeDayFilter)) return [];
    const stay = stayHotels.find((s) => s.dates.includes(activeDayPlan.date));
    return stay ? stay.hotels.options.slice(0, 6) : [];
  }, [activeDayFilter, activeDayPlan, stayHotels, homeBoundDay]);
    selectedDayFilter !== null && dayGroups.some((g) => g.dayNumber === selectedDayFilter)
      ? selectedDayFilter
      : null;

  const visibleDayGroups = React.useMemo(() => {
    if (activeDayFilter === null) return dayGroups;
    return dayGroups.filter((g) => g.dayNumber === activeDayFilter);
  }, [dayGroups, activeDayFilter]);

  const visibleLocations = React.useMemo(() => {
    if (activeDayFilter === null) return shownLocations;
    return shownLocations.filter((loc) => loc.dayNumber === activeDayFilter);
  }, [shownLocations, activeDayFilter]);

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

  // Generating the plan failed on the backend (502 plan_generation_failed): nothing was saved, so the plan shown is the
  // one the trip still has. Stays up, with Try again, until a plan is made or the traveler dismisses it.
  const [planFailed, setPlanFailed] = useState(false);
  const [retryingPlan, setRetryingPlan] = useState(false);

  // The saved plan's days don't cover the trip's dates (its first day, last day or number of days differ): the dates
  // changed and the replan that should have followed didn't happen. Only people who can replan are told; a dates
  // change still in flight already shows its own new days.
  const [mismatchDismissed, setMismatchDismissed] = useState(false);
  const planDates = planDaysState.map((d) => d.planDate).filter((d): d is string => Boolean(d));
  const tripDayCount =
    loadedTrip?.startDate && loadedTrip?.endDate ? getTripDayCount(loadedTrip.startDate, loadedTrip.endDate) : null;
  const planDatesMismatch =
    canEditMustVisit &&
    !communityView &&
    !pageLoading &&
    !isUpdatingDates &&
    tripDayCount !== null &&
    planDates.length > 0 &&
    (planDates[0] !== loadedTrip?.startDate ||
      planDates[planDates.length - 1] !== loadedTrip?.endDate ||
      planDates.length !== tripDayCount);

  /** Plan the days again around the trip's flights (the search is reused, so it's quick): nothing before landing. */
  async function replanAroundFlight(landsAt: string | null) {
    if (!tripId) return;
    setReplanningForFlight(true);
    setCurrentSaveStatus("Replanning…");
    try {
      await flushPlanSave();
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      await generateAndGetPlan(tripId, token);
      await refreshWorkspaceRef.current?.({ force: true }); // shows the new plan as the backend stored it
      setEditedByHand(false);
      setPlanFailed(false);
      setCurrentSaveStatus("Saved to cloud");
      flash(landsAt ? `Planned around your flight: it lands ${landingText(landsAt)}.` : "Planned around your flight.", 4500);
    } catch (err) {
      setCurrentSaveStatus("Not saved");
      if (isPlanGenerationFailed(err)) showPlanGenerationFailed();
      else if (!isTripConflict(err)) showEditError(err instanceof ApiError ? err.message : PLAN_GENERATION_FAILED_MESSAGE);
    } finally {
      setReplanningForFlight(false);
      setFlightReplan(null);
    }
  }

  /** A flight was picked and saved: when it lands at another time than the one before, the days are planned again
   * around it, at once, or after asking when the traveler has changed the plan themselves. */
  function afterFlightPicked(before: FlightRouteResult | null | undefined, picked: FlightRouteResult) {
    const landsAt = landingOf(picked);
    if (landsAt === landingOf(before)) return;
    if (editedByHand) setFlightReplan({ landsAt });
    else void replanAroundFlight(landsAt);
  }
  useEffect(() => {
    afterFlightPickedRef.current = afterFlightPicked;
  });

  function showPlanGenerationFailed() {
    setEditError(null);
    setPlanFailed(true);
  }

  async function retryPlanGeneration() {
    if (!tripId || retryingPlan) return;
    setRetryingPlan(true);
    setCurrentSaveStatus("Replanning…");
    try {
      await flushPlanSave();
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      await generateAndGetPlan(tripId, token);
      await refreshWorkspaceRef.current?.({ force: true }); // shows the new plan as the backend stored it
      setPlanFailed(false);
      setEditedByHand(false);
      setCurrentSaveStatus("Saved to cloud");
      flash("Your plan is ready.", 4000);
    } catch (err) {
      setCurrentSaveStatus("Not saved");
      if (isPlanGenerationFailed(err)) return; // still failing: the alert stays, with Try again
      setPlanFailed(false);
      if (!isTripConflict(err)) showEditError(err instanceof ApiError ? err.message : PLAN_GENERATION_FAILED_MESSAGE);
    } finally {
      setRetryingPlan(false);
    }
  }

  // Events near a day, and pinning one to the plan (Story 10). The day whose events dialog is open, if any.
  const [eventsDay, setEventsDay] = useState<{ date: string; label: string } | null>(null);
  // The Ticketmaster events already pinned: the dialog shows them as added rather than offering them again.
  const pinnedEventIds = React.useMemo(
    () =>
      new Set(
        (loadedTrip?.pinnedItems ?? [])
          .filter((item) => item.sourceRef?.provider === "ticketmaster")
          .map((item) => item.sourceRef!.id),
      ),
    [loadedTrip?.pinnedItems],
  );

  /** Pin an event: pending edits save first (each moves the version), then the new plan is shown with what moved. */
  async function addPinned(item: PinnedItemCreate): Promise<PinnedItemAdded> {
    if (!tripId) throw new Error("This trip isn't saved yet.");
    await flushPlanSave();
    const token = (await firebaseUser?.getIdToken()) ?? undefined;
    const added = await addPinnedItem(tripId, item, token);
    setEventsDay(null);
    await refreshWorkspaceRef.current?.({ force: true });
    const changes = summarizeAdded(added);
    flash([`Added ${added.item.title} to the plan.`, ...changes].join(" "), changes.length > 0 ? 9000 : 4000);
    return added;
  }

  // Importing a booking from a confirmation (Sprint 3 Story 8).
  const [isImportBookingOpen, setIsImportBookingOpen] = useState(false);

  /** Save one checked booking: pending edits save first (each moves the version). The dialog lists what moved. */
  async function saveBooking(booking: BookingCreate): Promise<PinnedItemAdded> {
    if (!tripId) throw new Error("This trip isn't saved yet.");
    await flushPlanSave();
    const token = (await firebaseUser?.getIdToken()) ?? undefined;
    const added = await addBooking(tripId, booking, token);
    if (added.replacedFlight) setSelectedFlight(null); // the booked flight is the trip's now, not one picked earlier
    return added;
  }

  // The trip's imported bookings, by pinned id: removing one also puts back what it made way for.
  const bookingIds = React.useMemo(
    () => new Set((loadedTrip?.pinnedItems ?? []).filter((item) => item.kind === "booking").map((item) => item.id)),
    [loadedTrip?.pinnedItems],
  );

  /** Remove a pinned item and its stop. An event changes nothing else in the plan; a booking puts back the stops
   * and meals it made way for where they still fit, and says which. */
  async function removePinned(itemId: string, title: string) {
    if (!tripId) return;
    try {
      await flushPlanSave();
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      if (bookingIds.has(itemId)) {
        const removed = await removeBooking(tripId, itemId, token);
        const restored = summarizeRestored(removed.restored);
        if (removed.flightRestored) {
          setSelectedFlight(null);
          restored.push("The suggested flight is back.");
        }
        await refreshWorkspaceRef.current?.({ force: true });
        flash([`Removed ${title}.`, ...restored].join(" "), restored.length > 0 ? 9000 : 4000);
        return;
      }
      await removePinnedItem(tripId, itemId, token);
      await refreshWorkspaceRef.current?.({ force: true });
      flash(`Removed ${title}.`, 4000);
    } catch (err) {
      if (!isTripConflict(err)) {
        showEditError(err instanceof ApiError ? err.message : "Couldn't remove it. Please try again.");
      }
    }
  }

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
        setExcludedError(null);
        setEditedByHand(false);
        setCurrentSaveStatus("Saved to cloud");
      });
    });
  }, [tripId]);

  // Other members with this trip open, named from the members the trip already carries.
  // Only with someone else on the trip: alone, there's nobody to show (and every heartbeat is a Firestore write).
  // Someone joining bumps the trip, so this page re-fetches it and presence starts then.
  const hasOtherMembers = Object.keys(loadedTrip?.tripMembers ?? {}).length > 1;
  const viewerUids = usePresence(tripId, firebaseUser?.uid, Boolean(tripId && myRole && !accessDenied && hasOtherMembers));
  const viewers = React.useMemo(
    () => viewerUids.map((uid) => ({ uid, username: loadedTrip?.tripMembers?.[uid]?.username ?? null })),
    [viewerUids, loadedTrip?.tripMembers],
  );

  /** Resolves once no plan save is waiting on its timer or running, so a live update never lands over unsaved edits. */
  async function whenPlanSaveIdle(): Promise<void> {
    for (;;) {
      await saveChain.current;
      await exclusionSave.current; // an exclusion saves right after the plan edit that took the place out
      if (saveTimer.current == null && pendingSave.current == null) return;
      await new Promise((resolve) => window.setTimeout(resolve, 100));
    }
  }

  // Edits other members make show up here as they happen (Story 12): trips/{id}/live/state tells this page the trip
  // moved on, then the trip is fetched through the API as usual. Only for people on the trip.
  useLiveTrip(tripId, {
    enabled: Boolean(tripId && myRole && !accessDenied),
    myUid: firebaseUser?.uid ?? null,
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

  // Each member's private plan for a day (Story 14), next to the group plan. Members only.
  const personal = usePersonalPlans(tripId, Boolean(tripId && myRole && !accessDenied), loadedTrip?.version);
  const planDateOf = (dayNumber: number) => planDaysState.find((d) => d.dayNumber === dayNumber)?.planDate ?? null;
  /** The stops a day's header counts: those of the plan it shows. */
  const stopCount = (group: DayGroupedLocations) => {
    const date = planDateOf(group.dayNumber);
    return shownStopCount(group.totalStops, date ? personal.planFor(date) : null, personal.showsMine(date));
  };
  /** The map draws a day's own plan in place of the group's while that day shows My plan. */
  const mapLocations = React.useMemo(
    () => withPersonalStops(shownLocations, planDaysState, personal.mineByDay),
    [shownLocations, planDaysState, personal.mineByDay]
  );
  /** The number on a group stop's card is the number of its pin, which counts the plan each day shows. */
  const pinNumber = (id: string, fallbackIndex: number) => {
    const at = mapLocations.findIndex((l) => l.id === id);
    return (at < 0 ? fallbackIndex : at) + 1;
  };

  /** Vote for a suggested activity (or take the vote back). A vote that gives it a majority of the trip's members
   * puts it on the must-visit list: say so, or why it couldn't be. The trip itself refreshes through useLiveTrip. */
  async function voteOnStop(stop: SwapSuggestion, placeId: string, vote: SuggestionVote | null) {
    const coords = getNormalizedCoords(stop);
    try {
      const saved = await suggestionVotes.cast(
        { placeId, name: stop.name, latitude: coords?.lat ?? null, longitude: coords?.lng ?? null },
        vote,
      );
      // The vote's answer says what it did to the must-visit list: shown now, not once the trip is fetched again
      // (useLiveTrip still does, which brings the rest of the trip at its new version).
      const added = saved?.mustVisitAdded;
      const removed = saved?.mustVisitRemoved;
      if (added || removed) {
        setLoadedTrip((prev) => {
          if (!prev) return prev;
          const list = prev.mustVisit ?? [];
          if (added) {
            return list.some((m) => m.placeId === added.placeId) ? prev : { ...prev, mustVisit: [...list, added] };
          }
          return { ...prev, mustVisit: list.filter((m) => !(m.addedByVote && m.name === removed)) };
        });
      }
      if (saved?.mustVisitRemoved) {
        flash(`${saved.mustVisitRemoved} no longer has a majority vote, so it's off the must-visit list.`, 8000);
      } else if (saved?.mustVisitAdded) {
        flash(`${stop.name} has a majority vote, so it's now a must-visit place. Regenerate to fit it into your plan.`, 8000);
      } else if (saved?.mustVisitError) {
        showEditWarning(saved.mustVisitError);
      }
    } catch {
      showEditError(`Couldn't save your vote on ${stop.name}. Try again.`);
    }
  }

  function flash(message: string, ms = 2800) {
    setEditError(null);
    setTimeEditorError(null);
    setNotice(message);
    window.setTimeout(() => setNotice(""), ms);
  }

  /** Show an earlier version on the planner in place of the trip, its differences marked. Changes nothing. */
  async function handlePreviewVersion(version: TripVersion) {
    if (!tripId) return;
    try {
      const shown = await getTripVersionPreview(tripId, version.version);
      previewComparedAt.current = loadedTrip?.version;
      setPreviewChange(null);
      setVersionPreview(shown);
      setIsVersionHistoryOpen(false);
      scrollSidebarToTop();
    } catch (err) {
      showEditError(err instanceof ApiError ? err.message : "Couldn't open that version. Please try again.");
    }
  }

  /** Change the trip to the previewed version. It's a new version, so restoring the one it replaced undoes it. */
  async function handleRestoreVersion() {
    if (!tripId || !versionPreview || restoringVersion) return;
    const when = formatVersionTime(versionPreview.version.at);
    setRestoringVersion(true);
    try {
      await flushPlanSave(); // an edit still saving moves the trip's version first
      await restoreTripVersion(tripId, versionPreview.version.version);
      setVersionPreview(null);
      await refreshWorkspaceRef.current?.({ force: true });
      flash(`Restored the version from ${when || "earlier"}. To undo it, restore the one before it.`, 6000);
    } catch (err) {
      // A trip changed meanwhile shows the conflict toast and loads it; the preview below is compared again.
      if (!isTripConflict(err)) {
        showEditError(err instanceof ApiError ? err.message : "Couldn't restore that version. Please try again.");
      }
    } finally {
      setRestoringVersion(false);
    }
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
    saveTimer.current = window.setTimeout(() => void flushPlanSave(), 1500);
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
    const refusal = groupAddRefusal(personal, planDateOf(dayNumber), dayNumber);
    if (refusal) return showEditError(refusal);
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

  /** A slot in the day as shown (flights left out) as a position among the day's stops, for insertVisit. */
  function planSlot(dayNumber: number, shownIndex: number): number {
    const firstDay = planDateOf(dayNumber) != null && planDateOf(dayNumber) === tripStartDate;
    return slotAmongAll(visitsOn(locations, dayNumber), onCardBookingIds, shownIndex, firstDay);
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

  /** Take a visit out of the plan; `offer`: list it among the suggestions again (not when it's being excluded). */
  function removeFromPlan(location: TripLocation, offer = true) {
    if (refuseViewOnlyEdit()) return;
    const why = guard(location, `${location.name} is a must-visit place. Remove it from your must-visit places to take it out.`);
    if (why) {
      showEditError(why);
      return;
    }
    if (selectedId === location.id) {
      setSelectedId(null);
      setShowDetails(false);
    }
    if (offer) offerAgain(location);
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
      moveTo(item.id, target.dayNumber, planSlot(target.dayNumber, target.index));
    } else {
      const suggestion = additionalStops.find((s) => s.id === item.id);
      if (suggestion) addAt(target.dayNumber, planSlot(target.dayNumber, target.index), suggestion);
    }
  }

  function endDrag() {
    setDragging(null);
    setDropAt(null);
  }

  const handleEditLocation =
    onEditLocation ??
    ((location: TripLocation) => {
      if (isPinned(location)) return; // a pinned event keeps its time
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
    setPreviewChange(null);
  }, []);

  // Place links in the assistant's answers ([[place:id|Name]]) open the place's card beside the chat, and show it
  // on the map: an itinerary stop is selected, any other place previewed. The backend links only the trip's own
  // places, so every link opens; one the page doesn't show is fetched first.
  const canOpenAssistantPlace = () => true;

  const openAssistantPlace = (placeId: string) => {
    openingLinkRef.current = placeId;
    setAssistantPlaceId(placeId);
    const stop = locations.find((loc) => loc.placeId === placeId);
    if (stop) {
      if (selectedId !== stop.id) void selectLocation(stop);
      return;
    }
    const suggestion =
      additionalStops.find((s) => (s.placeId ?? s.place_id) === placeId) ?? linkedPlaces[placeId];
    if (suggestion) {
      setViewingStopId(suggestion.id);
      return;
    }
    if (!tripId) return;
    getAssistantPlace(tripId, placeId).then(
      (place) => {
        const shown = mapPlanSuggestionToSwap(place, 0);
        setLinkedPlaces((known) => ({ ...known, [placeId]: shown }));
        if (openingLinkRef.current === placeId) setViewingStopId(shown.id);
      },
      () => {
        if (openingLinkRef.current === placeId) setAssistantPlaceId(null);
      },
    );
  };

  /** An assistant change was applied or undone: show the saved plan (itinerary, map and budget) and what changed. */
  const handleAssistantChange = async (change: AssistantChangeSet) => {
    await refreshWorkspaceRef.current?.({ force: true });
    setEditedByHand(false);
    const ids = changedPlaceIds(change);
    setChangedIds(new Set(ids));
    if (changedTimer.current != null) window.clearTimeout(changedTimer.current);
    changedTimer.current = window.setTimeout(() => setChangedIds(new Set()), 4000);
    const first = locationsRef.current.find((loc) => loc.placeId && ids.includes(loc.placeId));
    if (first) document.getElementById(`plan-visit-${first.id}`)?.scrollIntoView?.({ behavior: "smooth", block: "center" });
  };

  const closeAssistantPlace = () => {
    setAssistantPlaceId(null);
    setViewingStopId(null);
  };

  const assistantStop = assistantPlaceId ? locations.find((loc) => loc.placeId === assistantPlaceId) ?? null : null;
  const assistantSuggestion =
    assistantPlaceId && !assistantStop
      ? additionalStops.find((stop) => (stop.placeId ?? stop.place_id) === assistantPlaceId) ??
        linkedPlaces[assistantPlaceId] ??
        null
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

    if (!loadSuggestions || viewOnly) return; // no swaps for someone who can only look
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
    addAt(dayNumber, planSlot(dayNumber, slot), suggestion);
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
    const matching = additionalStops.filter((stop) => {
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
    // The group's most-voted suggestions first (Story 41); ties keep the planner's order.
    return sortByVotes(matching, suggestionVotes.votes, (stop) => stop.placeId ?? stop.place_id);
  }, [
    additionalStops,
    stopQuery,
    selectedStyleFilter,
    selectedLocationFilter,
    matchesActivityStyle,
    getSuggestionLocation,
    suggestionVotes.votes,
  ]);
  const viewingStop =
    additionalStops.find((stop) => stop.id === viewingStopId) ??
    Object.values(linkedPlaces).find((stop) => stop.id === viewingStopId) ??
    null;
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
            onPick={(suggestion) => addAt(day.dayNumber, planSlot(day.dayNumber, slot), suggestion)}
            onClose={() => setInsertAt(null)}
            onAddAsMustVisit={mustVisitContext && canEditMustVisit ? openMustVisits : undefined}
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
              visits.length === 0 && day.kind !== "transit" ? "py-5" : "py-1.5"
            }`}
          >
            {/* A day spent getting there is empty on purpose (it says so above): just the way to add a place. */}
            {visits.length === 0 && day.kind !== "transit" ? `No plans for Day ${day.dayNumber} yet. + Add a place` : `+ Add a place to Day ${day.dayNumber}`}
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

  // Picking the trip's flight (its card above the days): shown at once, and saved for owners and editors.
  const handleFlightSelect = (f: FlightRouteResult) => {
    setSelectedFlight(f);
    if (tripId && canEditPlan) {
      const opts = loadedTrip?.flightRoute?.options || [];
      const fId = (f.id || f.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
      let idx = opts.findIndex((o) => {
        const oId = (o.id || o.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
        return Boolean(oId && fId && oId === fId);
      });
      if (idx < 0) {
        idx = opts.findIndex(
          (o) =>
            o.airline === f.airline &&
            o.priceUsd === f.priceUsd &&
            o.segments?.[0]?.origin?.iata === f.segments?.[0]?.origin?.iata
        );
      }
      if (idx >= 0) {
        const before = selectedFlight ?? loadedTrip?.flightRoute?.flight;
        void selectTripFlightOption(tripId, idx)
          .then(() => afterFlightPicked(before, f))
          .catch(() => {
            // not saved (the trip changed meanwhile, or offline): the pick still shows for this visit
          });
      }
    }
  };

  // "Search flight options" on a trip without a flight: the providers searched again and the answer saved to the
  // trip, so one that found none when it was made (or before an airport was known) can still get its flight.
  const searchTripFlights = async (): Promise<FlightRouteResponse> => {
    if (!tripId) return { hasFlight: false };
    const route = await getTripFlightRoute(tripId, true);
    setLoadedTrip((prev) => (prev ? { ...prev, flightRoute: route } : prev));
    if (route.hasFlight) setSelectedFlight(null);
    return route;
  };

  const showItineraryFlights = !communityView && !accessDenied && !loadFailed;
  const renderFlightLegs = (at: (beforeDayIndex: number) => boolean) => {
    if (!showItineraryFlights) return null;
    return placedFlightLegs
      .map((leg, i) => ({ leg, i }))
      .filter(({ leg }) => leg.kind !== "out" && at(Math.min(leg.beforeDayIndex ?? dayGroups.length, dayGroups.length)))
      .map(({ leg, i }) => {
        const match = sideLegMatches[i];
        return (
          <LegFlightCard
            key={leg.id}
            tripId={tripId}
            leg={leg}
            match={match}
            pick={match ? sideLegPicks[match.leg.index] : undefined}
            onPick={pickSideLeg}
            homeFlight={homeFlightForMap}
            active={activeFlightLeg === i}
            onShowOnMap={() => handleSelectFlightLeg(i)}
          />
        );
      });
  };

  const handleSelectFlightLeg = (index: number) => {
    setPickedFlightLeg(index);
    setSelectedDayFilter(null);
    setSelectedId(null);
    setShowDetails(false);
  };

  // Switching from one day to another waits for the previous switch to finish drawing (its route, hotels and the
  // camera's move): a click that comes sooner is held, and only the latest held click is applied. All Days is immediate.
  const lastDaySwitchAt = useRef(0);
  const heldDaySwitch = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (heldDaySwitch.current) clearTimeout(heldDaySwitch.current);
  }, []);
  const applyDaySelection = (dayNum: number | null) => {
    lastDaySwitchAt.current = Date.now();
    setPickedFlightLeg(null);
    setSelectedDayFilter(dayNum);
    setSelectedId(null);
    setShowDetails(false);
    scrollSidebarToTop();
  };
  const handleSelectDay = (dayNum: number | null) => {
    if (heldDaySwitch.current) {
      clearTimeout(heldDaySwitch.current);
      heldDaySwitch.current = null;
    }
    const wait = DAY_SWITCH_MIN_MS - (Date.now() - lastDaySwitchAt.current);
    if (dayNum === null || wait <= 0 || selectedDayFilter === null) {
      applyDaySelection(dayNum);
      return;
    }
    heldDaySwitch.current = setTimeout(() => {
      heldDaySwitch.current = null;
      applyDaySelection(dayNum);
    }, wait);
  };

  useEffect(() => {
    scrollSidebarToTop();
  }, [selectedId, showDetails, activeDayFilter, scrollSidebarToTop]);

  return (
    <div
      // Fills the window below the site's nav bar (SiteHeader, --nav-height tall).
      className={`relative h-[calc(100dvh-var(--nav-height))] bg-ground font-body text-ink flex flex-col overflow-hidden ${
        isResizingSidebar ? "select-none cursor-col-resize" : ""
      }`}
    >
      {(accessDenied || loadFailed) && (
        <div className="absolute inset-0 z-50 flex items-center justify-center bg-ground p-6">
          <TripUnavailable
            reason={accessDenied ? accessKind : "load-failed"}
            signedIn={Boolean(firebaseUser)}
            loginHref={`${routes.login}?next=${encodeURIComponent(
              typeof window === "undefined" ? routes.myTrips : window.location.pathname + window.location.search,
            )}`}
            onRetry={() => {
              setPageError(null);
              setLoadAttempt((n) => n + 1);
            }}
            onBack={handleBack}
          />
        </div>
      )}

      {/* Top Navigation Header */}
      <PlanningHeader
        tripTitle={currentTripTitle}
        canEditTitle={canEditPlan}
        onRenameTrip={handleRenameTrip}
        tripType={loadedTrip?.tripType ?? tripType}
        stopCount={locations.length}
        saveStatus={viewOnly ? null : currentSaveStatus}
        onFlushSave={flushPlanSave}
        isLoading={activeLoading}
        tempUnit={activeTempUnit}
        onTempUnitChange={handleTempUnitChange}
        onShare={handleShare}
        onCopy={canCopy ? handleCopy : undefined}
        onMembers={myRole ? () => setIsMembersOpen(true) : undefined}
        onPacking={myRole ? handleViewPacking : undefined}
        onBudgetPage={myRole ? handleViewBudget : undefined}
        onTripMenuOpen={warmTripPages}
        // A shared trip has no dates to put on a calendar (only its members see them).
        onCalendar={loadedTrip?.detailsHidden ? undefined : handleViewCalendar}
        onStart={tripId && canEditMustVisit && !loadedTrip?.finishedAt ? () => setIsStartOpen(true) : undefined}
        onVersionHistory={canEditMustVisit ? () => setIsVersionHistoryOpen(true) : undefined}
        onImportBooking={tripId && canEditPlan ? () => setIsImportBookingOpen(true) : undefined}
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
        dayItems={dayNavItems}
        selectedDay={activeDayFilter}
        onSelectDay={handleSelectDay}
        flightLegs={communityView ? [] : placedFlightLegs}
        activeFlightLeg={communityView ? null : activeFlightLeg}
        onSelectFlightLeg={handleSelectFlightLeg}
        hideTravelers={communityView}
        members={loadedTrip?.tripMembers ? Object.values(loadedTrip.tripMembers) : []}
        budgetSummary={planBudget}
        totalUsd={liveBudgetTotal}
        onOpenBudget={toggleBudgetModal}
        budgetOpen={isBudgetOpen}
        onCloseBudget={closeBudget}
        budgetHref={myRole && tripId ? routes.tripBudget(tripId) : null}
        budgetPanel={
          planBudget ? (
            <>
              {/* Header, as the flight card's */}
              <div className="p-3 border-b border-border/60 bg-surface/50 flex items-center justify-between gap-2 shrink-0">
                <div className="flex items-center gap-2 min-w-0">
                  <div className="w-6 h-6 rounded-md bg-amber/10 flex items-center justify-center shrink-0 border border-amber/20">
                    <svg className="w-3.5 h-3.5 text-black" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" />
                      <path d="M3 5v14a2 2 0 0 0 2 2h16v-5" />
                      <path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
                    </svg>
                  </div>
                  <h3 className="font-bold text-xs text-black truncate">Trip budget</h3>
                </div>
                <button
                  type="button"
                  onClick={() => setIsBudgetOpen(false)}
                  className="p-1.5 rounded-lg text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer"
                  aria-label="Close budget breakdown"
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M4 4l8 8M12 4l-8 8" />
                  </svg>
                </button>
              </div>
              <div className="p-3 overflow-y-auto min-h-0">
              <BudgetTracker
                summary={planBudget}
                visits={locations}
                onChangeBudget={canEditMustVisit ? handleBudgetChange : undefined}
                hasEdits={editedByHand}
                tripId={tripId}
                flight={selectedFlight ?? loadedTrip?.flightRoute?.flight}
                flightResponse={loadedTrip?.flightRoute}
                originCity={loadedTrip?.startingCity}
                destinationCity={loadedTrip?.primaryDestination}
                startDate={tripStartDate}
                endDate={tripEndDate}
                preferredAirline={loadedTrip?.preferences?.preferredAirline ?? profile?.preferences?.preferredAirline}
                onFlightSelect={(flight: FlightRouteResult) => setSelectedFlight(flight)}
                stays={budgetStays}
                sideTrips={trackerSideTrips}
                hotel={budgetHotel}
                hotelResponse={
                  isRoadTripHotels
                    ? activeDayFilter !== null
                      ? stayForDayNumber(activeDayFilter)?.hotels
                      : undefined
                    : loadedTrip?.hotelOptions
                }
                onHotelSelect={(hotel: HotelOption) => {
                  if (activeDayFilter != null) {
                    handleHotelSelectForDay(activeDayFilter, hotel);
                  } else if (dayGroups[0]) {
                    handleHotelSelectForDay(dayGroups[0].dayNumber, hotel);
                  } else {
                    setSelectedHotel(hotel);
                  }
                }}
              />
              </div>
            </>
          ) : null
        }
      />

      {/* Main Workspace */}
      {/* Below lg, an Itinerary / Map toggle shows one pane at full height (PlannerPanes). */}
      <PlannerPanes
        itinerary={
        /* Left Stops & Suggestions Sidebar (Resizable on desktop) */
        <aside
          ref={sidebarRef}
          style={{ "--sidebar-width": `${sidebarWidth}px` } as React.CSSProperties}
          className={`relative order-2 lg:order-1 w-full lg:w-[var(--sidebar-width)] h-full shrink-0 bg-panel lg:border-r border-border flex flex-col z-10 min-w-0 ${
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

          {showDetails && (
            <div className="px-3 sm:px-5 py-3 border-b border-border shrink-0">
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

          {!accessDenied && !loadFailed && !communityView && (loadedTrip?.pinnedItems ?? []).some((i) => i.flagged) && (
            <div className="mx-3 sm:mx-5 mt-3">
              <FlaggedPinnedItems
                items={loadedTrip?.pinnedItems ?? []}
                canEdit={canEditMustVisit}
                onRemove={(item) => removePinned(item.id, item.title)}
              />
            </div>
          )}

          {tripId && isImportBookingOpen && (
            <ImportBookingDialog
              open
              onClose={() => setIsImportBookingOpen(false)}
              tripId={tripId}
              tripStart={tripStartDate}
              tripEnd={tripEndDate}
              searchContext={mustVisitContext}
              onSave={saveBooking}
              onSaved={() => void refreshWorkspaceRef.current?.({ force: true })}
            />
          )}

          {tripId && eventsDay && (
            <NearbyEventsDialog
              key={eventsDay.date}
              open
              onClose={() => setEventsDay(null)}
              tripId={tripId}
              date={eventsDay.date}
              dayLabel={eventsDay.label}
              pinnedEventIds={pinnedEventIds}
              onAdd={addPinned}
            />
          )}

          {!accessDenied && !loadFailed && (planFailed || (planDatesMismatch && !mismatchDismissed)) && (
            <div className="mx-3 sm:mx-5 mt-3">
              <PlanRetryAlert
                message={planFailed ? PLAN_GENERATION_FAILED_MESSAGE : PLAN_DATES_MISMATCH_MESSAGE}
                onRetry={() => void retryPlanGeneration()}
                retrying={retryingPlan}
                onDismiss={() => {
                  setPlanFailed(false);
                  setMismatchDismissed(true);
                }}
              />
            </div>
          )}

          {editError && (
            <div
              className="mx-3 sm:mx-5 mt-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2.5 text-xs text-red-700 font-medium flex items-start justify-between gap-2 shadow-2xs"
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
              className="mx-3 sm:mx-5 mt-3 rounded-lg border border-amber/50 bg-amber/10 px-3 py-2.5 text-xs text-amber-800 dark:text-amber font-medium flex items-start justify-between gap-2 shadow-2xs"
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

          <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-3 sm:px-5 py-4">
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

                {regen && !previewChange && (
                  <RegenerateDayBanner tripId={tripId!} preview={regen} onPreview={setRegen} onCancel={() => setRegen(null)}
                    onApplied={(changeId) => { setRegenUndo({ changeId, dayLabel: regen.dayLabel }); setRegen(null); void refreshWorkspaceRef.current?.({ force: true }); }} />
                )}
                {regenUndo && tripId && (
                  <RegenerateUndoToast tripId={tripId} changeId={regenUndo.changeId} dayLabel={regenUndo.dayLabel}
                    onDone={() => setRegenUndo(null)} onUndone={() => void refreshWorkspaceRef.current?.({ force: true })} />
                )}
                {previewChange && (
                  // Above the day cards (z-20): they scroll under it, and a focused day's tall card would hide its buttons
                  <div className="sticky top-0 z-20 rounded-xl border border-ink bg-panel p-3 shadow-md" role="status">
                    <span className="wp-eyebrow">Previewing the assistant&apos;s change</span>
                    <ul className="mt-1.5 space-y-0.5 text-sm leading-snug text-ink">
                      {previewChange.summary.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                    <p className="wp-meta mt-1.5">
                      Nothing has changed yet.{" "}
                      <span className="text-(--color-success) font-semibold">New</span>,{" "}
                      <span className="text-(--color-warning) font-semibold">moved</span> and{" "}
                      <span className="font-semibold line-through">removed</span> stops are marked.
                    </p>
                    <div className="mt-2.5 flex flex-wrap gap-2">
                      <Button size="sm" onClick={() => void assistantRef.current?.decide(previewChange, "apply")}>
                        Apply
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => void assistantRef.current?.decide(previewChange, "discard")}>
                        Discard
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setPreviewChange(null)}>
                        Exit preview
                      </Button>
                    </div>
                  </div>
                )}

                {versionPreview && !previewChange && (
                  <div className="sticky top-0 z-20 rounded-xl border border-ink bg-panel p-3 shadow-md" role="status">
                    <span className="wp-eyebrow">
                      Previewing the version from {formatVersionTime(versionPreview.version.at) || "earlier"}
                    </span>
                    <p className="mt-1 text-sm leading-snug text-ink">
                      {versionPreview.version.byName ? `@${versionPreview.version.byName}` : "Someone"}:{" "}
                      {versionPreview.version.summary.join("; ") || "Edited the trip"}
                    </p>
                    {versionPreview.fields.length > 0 && (
                      <ul className="mt-1.5 space-y-0.5 text-sm leading-snug text-ink">
                        {versionPreview.fields.map((field) => (
                          <li key={field.field}>
                            {field.label}: {field.after} <span className="wp-meta">(now {field.before})</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <p className="wp-meta mt-1.5">
                      The trip hasn&apos;t changed. Stops{" "}
                      <span className="text-(--color-success) font-semibold">removed since</span>,{" "}
                      <span className="text-(--color-warning) font-semibold">moved since</span> and{" "}
                      <span className="font-semibold line-through">added since</span> are marked.
                      {versionPreview.days.length === 0 && versionPreview.fields.length === 0 && " This version's itinerary is the same as now."}
                    </p>
                    {versionPreview.version.partial && (
                      <p className="wp-meta mt-1">Restoring it keeps the trip&apos;s current flights and hotels.</p>
                    )}
                    <div className="mt-2.5 flex flex-wrap gap-2">
                      <Button size="sm" loading={restoringVersion} onClick={() => void handleRestoreVersion()}>
                        Restore
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => setIsVersionHistoryOpen(true)}>
                        Version history
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setVersionPreview(null)}>
                        Back to current
                      </Button>
                    </div>
                  </div>
                )}

                {/* The flight there, above the first day (with the whole trip showing, or Day 1 picked) */}
                {showItineraryFlights && (activeDayFilter === null || dayGroups[0]?.dayNumber === activeDayFilter) && (
                  <MainFlightCard
                    tripId={tripId}
                    tripType={loadedTrip?.tripType ?? tripType}
                    startCityName={loadedTrip?.startingCity}
                    destinationCityName={loadedTrip?.primaryDestination}
                    startDate={tripStartDate}
                    selectedFlight={selectedFlight ?? loadedTrip?.flightRoute?.flight}
                    flightResponse={loadedTrip?.flightRoute}
                    bookedFlightConfirmation={bookedFlightConfirmation}
                    bookedFlights={bookedFlightRows}
                    onRemoveBooking={tripId && canEditPlan ? (itemId, title) => void removePinned(itemId, title) : undefined}
                    onFlightSelect={viewOnly ? undefined : handleFlightSelect}
                    onSearchFlights={tripId && canEditPlan && !viewOnly ? searchTripFlights : undefined}
                    sideTripFlights={sideTripFlights}
                    sideLegs={unplacedSideLegs}
                    sideLegPicks={sideLegPicks}
                    onSideLegPick={pickSideLeg}
                  />
                )}

                {visibleDayGroups.length === 0 ? (
                  <div className="wp-trip-card wp-trip-card--dashed my-4">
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
                    // Where the day sits in the whole trip, for the flights that come just before it (or after the last).
                    const dayIndex = dayGroups.findIndex((g) => g.dayNumber === dayGroup.dayNumber);
                    return (
                      <React.Fragment key={`day-${dayGroup.dayNumber}`}>
                      {renderFlightLegs((before) => before === dayIndex)}
                      <section
                        id={`plan-day-${dayGroup.dayNumber}`}
                        className="space-y-3 scroll-mt-4 min-w-0"
                      >
                        {/* A thin sticky strip marks each day while scrolling (click it to focus the day, or back to
                            all days); the day's weather, events and hotel sit in a card under it that scrolls away. */}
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
                          className={`sticky top-0 z-10 bg-surface/95 backdrop-blur-sm rounded-(--radius-md) px-3 py-1.5 border flex items-center gap-2 transition-colors cursor-pointer hover:border-amber w-full min-w-0 overflow-hidden ${
                            dragging && dropAt?.dayNumber === dayGroup.dayNumber && dropAt.index === 0
                              ? "border-amber"
                              : isFiltered
                                ? "border-amber ring-1 ring-amber/30"
                                : "border-(--color-border-strong)"
                          }`}
                        >
                          <h2 className="font-display text-sm font-semibold tracking-tight text-ink leading-tight truncate min-w-0">
                            {dayGroup.dayTitle}
                          </h2>
                          {/* The day's date and how many stops it has, beside its name */}
                          <p className="text-[11px] text-muted truncate font-medium flex-1 min-w-0">
                            {[dayGroup.dayDate, `${stopCount(dayGroup)} ${stopCount(dayGroup) === 1 ? "stop" : "stops"}`]
                              .filter(Boolean).join(" · ")}
                          </p>
                          {!communityView && dayGroup.dayWeather?.maxTemperature != null && (
                            <span
                              className="flex items-center gap-1 text-xs font-semibold text-ink shrink-0"
                              title={dayGroup.dayWeather.condition ?? undefined}
                            >
                              <WeatherConditionIcon condition={dayGroup.dayWeather.condition || "Clear"} size={14} className="text-amber" />
                              {formatTemp(dayGroup.dayWeather.maxTemperature, activeTempUnit)}
                            </span>
                          )}
                        </header>

                        {/* The day's details: its weather, events nearby and the night's hotel. Not sticky. */}
                        {!communityView && (
                          <div className="rounded-(--radius-md) border border-border bg-surface p-3 flex flex-col gap-2 min-w-0 overflow-hidden">
                            {/* The day's weather on its own line, then its buttons side by side, each an equal share of
                                the card's width. */}
                            <div className={isFiltered ? "w-full min-w-0 overflow-hidden" : "flex items-center gap-x-2 gap-y-1 flex-wrap min-w-0"}>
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
                            {((canEditMustVisit && dayGroup.planDate) ||
                              (canEditPlan && tripId && dayGroup.kind === "explore" && loadedTrip?.tripType !== "road_trip")) && (
                              <div className="flex gap-2 min-w-0 [&>button]:flex-1 [&>button]:whitespace-nowrap">
                                {canEditMustVisit && dayGroup.planDate && (
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    aria-label={`Events near ${dayGroup.dayTitle}`}
                                    onClick={() =>
                                      setEventsDay({
                                        date: dayGroup.planDate!,
                                        label: [dayGroup.dayTitle, dayGroup.dayDate].filter(Boolean).join(" · "),
                                      })
                                    }
                                  >
                                    Events
                                  </Button>
                                )}
                                {canEditPlan && tripId && !communityView && dayGroup.kind === "explore" && loadedTrip?.tripType !== "road_trip" && (
                                  <RegenerateDayControl tripId={tripId} day={dayGroup} onPreview={setRegen} />
                                )}
                              </div>
                            )}
                            <DayReasons reasons={dayGroup.dayReasons} planDate={dayGroup.planDate} />
                            <DayAccommodationBar
                              dayNumber={dayGroup.dayNumber}
                              totalDays={dayGroups.length}
                              dayTitle={dayGroup.dayTitle}
                              dayDate={dayGroup.dayDate}
                              hotel={getHotelForDay(dayGroup)}
                              unavailable={hotelsUnavailableForDay(dayGroup.dayNumber)}
                              hotelResponse={isRoadTripHotels ? stayForDayNumber(dayGroup.dayNumber)?.hotels : loadedTrip?.hotelOptions}
                              destinationCity={stayForDayNumber(dayGroup.dayNumber)?.name ?? (getDayCity(dayGroup, loadedTrip) || loadedTrip?.primaryDestination)}
                              onHotelSelect={(hotel) => handleHotelSelectForDay(dayGroup.dayNumber, hotel)}
                              readOnly={viewOnly}
                              booked={dayGroup.planDate ? bookedHotels.get(dayGroup.planDate) ?? null : null}
                              onRemoveBooking={
                                tripId && canEditPlan && dayGroup.planDate && bookedHotels.get(dayGroup.planDate)
                                  ? () => {
                                      const stay = bookedHotels.get(dayGroup.planDate!)!;
                                      void removePinned(stay.id, stay.name);
                                    }
                                  : undefined
                              }
                            />
                          </div>
                        )}

                        {dayGroup.kind === "departure" && (
                          <div className="px-1 space-y-2" data-testid="day-home">
                            <p className="text-xs text-muted">
                              The way home: nothing else is planned for this day.
                            </p>
                            <div className="relative space-y-2">
                              <LogisticsTimeline items={logisticsByDate.get(dayGroup.planDate ?? "") ?? []} />
                            </div>
                          </div>
                        )}

                        {/* The day's flights, as the trip's own page shows them: those that leave before the day's
                            plans above them (on the day the traveler lands, the flight comes first), the evening's
                            below. A day spent in the air says so. */}
                        {dayGroup.kind !== "departure" && (() => {
                          const flights = placeAroundVisits(logisticsByDate.get(dayGroup.planDate ?? "") ?? [],
                                            dayGroup.locations.map((l) => l.startTime)).filter((i) => i.kind === "flight");
                          const early = flights.filter((i) => i.when === "start");
                          const inTheAir = dayGroup.kind === "transit" && dayGroup.locations.length === 0
                            && !(rawPlanDays.find((d) => d.date === dayGroup.planDate)?.driveMinutes);
                          if (early.length === 0 && !inTheAir) return null;
                          return (
                            <div className="px-1 space-y-2" data-testid="day-flights-before">
                              {inTheAir && (
                                <p className="text-xs text-muted">Getting there: nothing is planned until you land.</p>
                              )}
                              <div className="relative space-y-2"><LogisticsTimeline items={early} /></div>
                            </div>
                          );
                        })()}

                        {/* Activity tiles for this day, with a slot before, between and after them to add a place,
                            and drag and drop to rearrange them (also across days). */}
                        <PersonalPlanDay day={planDateOf(dayGroup.dayNumber)} personal={personal} groupVisits={candidatesFromLocations(dayGroup.locations)} firstNumber={firstPinNumber(mapLocations, planDateOf(dayGroup.dayNumber))}>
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
                            const isDragged = dragging?.kind === "visit" && dragging.id === location.id;
                            const pinned = isPinned(location);
                            const booking = bookingOf(loadedTrip?.pinnedItems, location.pinnedId);
                            const isSelected = selectedLocation?.id === location.id || selectedId === location.id;
                            const displayCategory =
                              (booking && BOOKING_LABELS[booking.type].type) ||
                              location.category ||
                              location.type ||
                              (location.types && location.types[0] ? location.types[0].replace(/_/g, " ") : null) ||
                              "Landmark";

                            return (
                              <React.Fragment key={location.id}>
                                {renderSlot(dayGroup, position)}
                                <article
                                  id={`plan-visit-${location.id}`}
                                  onClick={() => selectLocation(location)}
                                  draggable={canEditPlan && editingTimeId !== location.id && !pinned}
                                  data-pinned={pinned || undefined}
                                  onDragStart={(event) => {
                                    event.dataTransfer.setData("text/plain", location.id);
                                    event.dataTransfer.effectAllowed = "move";
                                    setDragging({ kind: "visit", id: location.id });
                                  }}
                                  onDragEnd={endDrag}
                                  onDragOver={(event) => {
                                    const box = event.currentTarget.getBoundingClientRect();
                                    const after = event.clientY > box.top + box.height / 2;
                                    dragOverSlot(
                                      event,
                                      dayGroup.dayNumber,
                                      landingIndex(dayGroup.locations, position + (after ? 1 : 0))
                                    );
                                  }}
                                  onDrop={dropOnSlot}
                                  className={`group rounded-(--radius-md) border bg-surface hover:border-amber hover:-translate-y-0.5 hover:shadow-[0_8px_20px_rgb(22_41_31/8%)] motion-reduce:hover:translate-y-0 cursor-pointer transition-all p-3.5 sm:p-4 flex flex-col gap-2.5 overflow-hidden ${
                                    isDragged ? "opacity-40" : ""
                                  } ${
                                    isSelected
                                      ? "border-ink border-2 shadow-sm"
                                      : nearRank(location.id) === 0
                                      ? "border-amber ring-2 ring-amber/40"
                                      : nearRank(location.id) > 0
                                      ? "border-amber/60"
                                      : preview?.diffs[location.id]
                                        ? PREVIEW_CARD[preview.diffs[location.id]]
                                        : location.placeId && changedIds.has(location.placeId)
                                          ? "border-(--color-success) ring-2 ring-(--color-success)/40"
                                          : "border-(--color-border-strong)"
                                  }`}
                                >
                                  {regen?.dayNumber === location.dayNumber && !preview?.diffs[location.id] && (location.source === "user" || location.source === "pinned") && (
                                    <p className="-mt-1 text-[11px] font-semibold text-ink">Kept</p>
                                  )}
                                  {preview?.diffs[location.id] && (
                                    <p className={`-mt-1 text-[11px] font-semibold ${previewTags[preview.diffs[location.id]].className}`}>
                                      {previewTags[preview.diffs[location.id]].label}
                                    </p>
                                  )}
                                  {placing && nearRank(location.id) >= 0 && (
                                    <p className="-mt-1 text-[11px] font-semibold text-amber">
                                      {nearRank(location.id) === 0 ? "Closest" : "Also nearby"} ·{" "}
                                      {milesLabel(placingNear[nearRank(location.id)].distanceKm)} from {placing.name}
                                    </p>
                                  )}

                                  {/* Top Row: Number Circle Badge + Stop Name spanning full width */}
                                  <div className="flex items-center gap-2.5 min-w-0 w-full">
                                    {/* Circle badge with stop number matching Image 1 */}
                                    <span className="w-6 h-6 rounded-full bg-[#d4a853] text-stone-900 border border-stone-800 flex items-center justify-center font-bold text-xs shrink-0 shadow-2xs select-none">
                                      {pinNumber(location.id, stopIndex)}
                                    </span>
                                    <h3 className="font-display font-bold text-sm sm:text-base text-ink leading-tight truncate w-full group-hover:text-amber transition-colors">
                                      {location.name}
                                    </h3>
                                  </div>

                                  {/* Body Row: Photo Thumbnail on left, Time + Pills on right (Matching Image 1) */}
                                  <div className="flex items-start gap-3 min-w-0">
                                    <PlaceImage
                                      name={location.name}
                                      lat={getNormalizedCoords(location)?.lat}
                                      lng={getNormalizedCoords(location)?.lng}
                                      imageUrl={location.imageUrl}
                                      stored={location}
                                      priority={stopIndex < 6}
                                      className="w-20 h-16 sm:w-22 sm:h-18 rounded-lg border border-border/60 shrink-0 overflow-hidden bg-stone-100 shadow-2xs"
                                      imgClassName="transition-transform duration-300 group-hover:scale-105"
                                    />

                                    <div className="flex-1 min-w-0 flex flex-col gap-2 justify-center py-0.5">
                                      {/* Time Badge - Soft Sage Green Pill */}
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
                                      ) : displayTimeWindow && (!canEditPlan || pinned) ? (
                                        // Nothing to change for someone looking at the trip, or for a pinned event (its
                                        // time is fixed): the time as it is.
                                        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-[#E2EBDC] text-[#2D4A22] border border-[#D0DFC6] w-fit">
                                          <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                                            <circle cx="8" cy="8" r="7" />
                                            <path d="M8 4v4l2.5 2.5" />
                                          </svg>
                                          <span>{displayTimeWindow}</span>
                                        </span>
                                      ) : displayTimeWindow ? (
                                        <button
                                          type="button"
                                          disabled={!canEditPlan}
                                          onClick={(event) => {
                                            event.stopPropagation();
                                            setTimeEditorError(null);
                                            setEditingFocusField("time");
                                            setEditingTimeId(location.id);
                                          }}
                                          title={canEditPlan ? "Click to change time" : undefined}
                                          className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-[#E2EBDC] text-[#2D4A22] border border-[#D0DFC6] w-fit shadow-2xs cursor-pointer enabled:hover:bg-[#d8e3d0] disabled:cursor-default transition-colors"
                                        >
                                          <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
                                            <circle cx="8" cy="8" r="7" />
                                            <path d="M8 4v4l2.5 2.5" />
                                          </svg>
                                          <span>{displayTimeWindow}</span>
                                        </button>
                                      ) : null}

                                      {/* Pills Row: Weather & Category / Tags + Bottom-right Edit Controls */}
                                      {/* One wrapping row: the pills, then the edit and remove buttons pushed right (ml-auto). They sit
                                          beside the last pill (Log expense) when they fit, else on their own line, still at the right. */}
                                      <div className="flex items-center gap-1.5 flex-wrap w-full">
                                        <div className="contents">
                                          {/* Weather pill: its icon and temperature */}
                                          {!communityView && (
                                            <ActivityWeatherTile
                                              weather={location.weather}
                                              dayWeather={dayGroup.dayWeather}
                                              startTime={location.startTime}
                                              endTime={location.endTime}
                                              variant="pill"
                                              unit={activeTempUnit}
                                            />
                                          )}

                                          {/* Category Pill matching Monument / Café / Landmark */}
                                          {displayCategory && (
                                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs text-muted border border-border/80 bg-surface/40 capitalize">
                                              {displayCategory}
                                            </span>
                                          )}

                                          {/* What it costs, for someone looking at the trip (planners see it in the budget) */}
                                          {viewOnly && location.estimatedCostUsd != null && <CostBadge visit={location} />}

                                          {/* Log what was spent here (members), and what the group has, like its photos and notes */}
                                          {isTripMember && groupBudget.budget && location.placeId && !communityView && (
                                            <span onClick={(event) => event.stopPropagation()} className="inline-flex">
                                              <LogExpenseButton place={location}
                                                onLog={(place) => setExpenseEditor({ key: Date.now(), expense: null, preset: presetFromPlace(place) })} />
                                            </span>
                                          )}
                                          {isTripMember && (() => {
                                            const spent = expensesAt(groupBudget.budget?.expenses, location);
                                            if (spent.length === 0) return null;
                                            const total = spent.reduce((sum, e) => sum + e.amountCents, 0);
                                            return (
                                              <button type="button" className="wp-tag cursor-pointer"
                                                title={spent.map((e) => `${e.title}: ${formatCents(e.amountCents)}`).join("\n")}
                                                aria-label={`${formatCents(total)} spent here, ${spent.length} expense${spent.length === 1 ? "" : "s"}`}
                                                onClick={(event) => {
                                                  event.stopPropagation();
                                                  if (spent.length === 1) setExpenseEditor({ key: Date.now(), expense: spent[0], preset: null });
                                                  else if (handleViewBudget) handleViewBudget();
                                                }}>
                                                {formatCents(total)} spent
                                              </button>
                                            );
                                          })()}

                                          {booking ? (
                                            <span className="wp-tag wp-tag--solid" title="A booking you imported: it keeps its day and time">
                                              Booked
                                            </span>
                                          ) : pinned && (
                                            <span className="wp-tag" title="An event at a fixed time: it keeps its day and time">
                                              Pinned
                                            </span>
                                          )}

                                          {/* Must-visit badge: the planners' list, not something a viewer acts on */}
                                          {!viewOnly && isGuarded(location) && (
                                            <span className="wp-tag" title="On the trip's must-visit list">
                                              Must-visit
                                            </span>
                                          )}
                                        </div>

                                        {/* A pinned event or booking is only removed (with its pinned item), never retimed or moved */}
                                        {canEditPlan && pinned && location.pinnedId && (
                                          <div
                                            className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100 transition-opacity flex items-center gap-1 shrink-0 ml-auto"
                                            onClick={(event) => event.stopPropagation()}
                                          >
                                            <button
                                              type="button"
                                              onClick={() => void removePinned(location.pinnedId!, location.name)}
                                              className="text-muted hover:text-red-600 bg-surface/90 border border-border/70 p-1.5 cursor-pointer rounded-md hover:bg-surface transition-colors shadow-2xs [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center [@media(pointer:coarse)]:justify-center [@media(pointer:coarse)]:size-11"
                                              aria-label={`Remove ${bookingIds.has(location.pinnedId) ? "booking" : "pinned event"} ${location.name}`}
                                              title={bookingIds.has(location.pinnedId) ? "Remove this booking" : "Remove this pinned event"}
                                            >
                                              <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                                                <path d="M4 4l8 8M12 4l-8 8" />
                                              </svg>
                                            </button>
                                          </div>
                                        )}

                                        {/* Bottom-right Corner Edit & Remove Buttons */}
                                        {canEditPlan && !pinned && (
                                          <div
                                            className="opacity-0 group-hover:opacity-100 [@media(hover:none)]:opacity-100 transition-opacity flex items-center gap-1 shrink-0 ml-auto"
                                            onClick={(event) => event.stopPropagation()}
                                          >
                                            <button
                                              type="button"
                                              onClick={() => handleEditLocation(location)}
                                              className="text-muted hover:text-ink bg-surface/90 border border-border/70 p-1.5 cursor-pointer rounded-md hover:bg-surface transition-colors shadow-2xs [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center [@media(pointer:coarse)]:justify-center [@media(pointer:coarse)]:size-11"
                                              aria-label={`Change time of ${location.name}`}
                                              title="Change time"
                                            >
                                              <svg width="12" height="12" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
                                                <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                                              </svg>
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() => void excludeFromTrip(location)}
                                              className="text-muted hover:text-red-600 bg-surface/90 border border-border/70 p-1.5 cursor-pointer rounded-md hover:bg-surface transition-colors shadow-2xs [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center [@media(pointer:coarse)]:justify-center [@media(pointer:coarse)]:size-11"
                                              aria-label={`Remove ${location.name}`}
                                              title={isGuarded(location) ? "Must-visit places stay in the plan" : "Remove from the plan"}
                                            >
                                              <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                                                <path d="M4 4l8 8M12 4l-8 8" />
                                              </svg>
                                            </button>
                                          </div>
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
                        </PersonalPlanDay>
                        {dayGroup.kind !== "departure" && (() => {
                          const late = placeAroundVisits(logisticsByDate.get(dayGroup.planDate ?? "") ?? [],
                                                     dayGroup.locations.map((l) => l.startTime))
                            .filter((i) => i.kind === "flight" && i.when === "end");
                          return late.length > 0 ? (
                            <div className="px-1 mt-2 relative space-y-2" data-testid="day-flights-after">
                              <LogisticsTimeline items={late} />
                            </div>
                          ) : null;
                        })()}
                      </section>
                      {dayIndex === dayGroups.length - 1 && renderFlightLegs((before) => before >= dayGroups.length)}
                      </React.Fragment>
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
                            title={isGuarded(selectedLocation) ? "Must-visit places stay in the plan" : "Remove from the plan"}
                          >
                            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                              <path d="M4 4l8 8M12 4l-8 8" />
                            </svg>
                            <span>Remove</span>
                          </button>
                        )}
                        <button
                          onClick={() => handleEditLocation(selectedLocation)}
                          hidden={!canEditPlan || isPinned(selectedLocation)}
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

                    {selectedLocation.description && (
                      <p className="text-xs text-muted mt-1.5 leading-relaxed">
                        {selectedLocation.description}
                      </p>
                    )}
                    {selectedLocation.estimatedCostUsd != null && (
                      <p className="text-xs text-muted mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                        <CostBadge visit={selectedLocation} />
                        <span>{selectedLocation.costNote ?? "Estimated cost for one traveler"}</span>
                      </p>
                    )}

                    {(selectedLocation.nights != null ||
                      selectedLocation.type ||
                      selectedLocation.status ||
                      selectedLocation.timeWindow ||
                      selectedLocation.startTime ||
                      selectedLocation.dayNumber != null) && (
                      <div className="mt-4 pt-3 border-t border-border">
                      {/* Each fact keeps its own width and wraps to the next line only when it doesn't fit: all in a
                          row when there's room, else the day and time side by side and the rest below, else stacked. */}
                      <div className="wp-stop-facts">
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
                            {canEditPlan && !isPinned(selectedLocation) && editingTimeId !== selectedLocation.id && (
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
                            {canEditPlan && !isPinned(selectedLocation) && editingTimeId !== selectedLocation.id && (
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
                    {!communityView && (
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
                    )}

                    {(() => {
                      const booking = bookingOf(loadedTrip?.pinnedItems, selectedLocation.pinnedId);
                      return booking ? (
                        <div className="mt-4 pt-3 border-t border-border">
                          <BookingDetails booking={booking} />
                        </div>
                      ) : null;
                    })()}

                    <div className="mt-4 pt-3 border-t border-border">
                      <PlaceFacts
                        // Why the planner picked it and its score are for planning; a viewer gets the place itself.
                        reasons={viewOnly ? null : selectedLocation.reasons}
                        score={viewOnly ? null : selectedLocation.score}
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

                {!viewOnly && selectedLocation && isGuarded(selectedLocation) && (
                  <div
                    className="wp-helper"
                    style={{ border: "var(--border-hairline) solid var(--color-border)", borderRadius: "var(--radius-sm)", background: "var(--color-warning-subtle)", color: "var(--color-warning)", padding: "var(--space-3)" }}
                  >
                    {guard(selectedLocation, "This is one of your must-visit places, so it stays in your plan. Remove it from your must-visit places to swap it out.")}
                  </div>
                )}

                {/* Suggestions List: swapping is planning, so only for those who can change the plan */}
                {!viewOnly && (<>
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
                              disabled={swappingId != null || Boolean(selectedLocation && isGuarded(selectedLocation))}
                              title={
                                (selectedLocation && guard(selectedLocation, "This is a must-visit. Remove it from your must-visit places to swap it.")) ||
                                `Replace ${selectedLocation?.name ?? "this stop"} with ${suggestion.name}`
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
                </>)}
              </div>
            ) : null}
          </div>

          {/* A slim strip under the itinerary, where its buttons used to be (they're in the Trip menu now): the list
              ends at a line above the window's edge instead of running off it. */}
          <div className="hidden lg:block shrink-0 h-5 border-t border-border bg-panel" aria-hidden="true" />
        </aside>
        }
        map={
        /* Right Map Canvas Area with Overlays */
        <PlanningMapArea
          locations={mapLocations}
          diffs={preview?.diffs}
          selectedLocation={selectedLocation}
          previewLocation={viewingStop}
          onDismissPreview={() => setViewingStopId(null)}
          onSelectLocation={(loc) => (loc.id.startsWith("personal-") ? undefined : selectLocation(loc))}
          selectedDay={activeDayFilter}
          tripId={tripId}
          routeData={routePending ? null : routeData}
          routePending={routePending}
          focusPlace={focusPlace}
          tripType={loadedTrip?.tripType ?? tripType}
          startCityName={loadedTrip?.startingCity}
          destinationCityName={loadedTrip?.primaryDestination}
          preferredAirline={loadedTrip?.preferences?.preferredAirline ?? profile?.preferences?.preferredAirline}
          startDate={tripStartDate}
          endDate={tripEndDate}
          sideTripFlights={sideTripFlights}
          dayDataReady={dayRouteDataReady}
          flightLegs={flightLegs}
          activeFlightLeg={activeFlightLeg}
          isLoading={activeLoading}
          selfPosition={locationSharing.position}
          memberLocations={otherMemberLocations}
          renderMap={renderMap}
          dayRouteSpan={dayRouteSpan}
          dayHotelOptions={hotelsEnabled && !communityView ? dayHotelOptions : []}
          dayStartHotel={communityView ? null : dayStartHotel}
          hotel={hotelsEnabled && !communityView ? activeDayHotel : null}
          onSelectHotel={(h) => {
            if (activeDayFilter != null) {
              handleHotelSelectForDay(activeDayFilter, h);
            } else if (dayGroups[0]) {
              handleHotelSelectForDay(dayGroups[0].dayNumber, h);
            } else {
              setSelectedHotel(h);
            }
          }}
        >
          {/* Top right of the map: the trip assistant (Story 8) and Additional Activities as pills side by side.
              Opening one shows its card under the pills and collapses the other. Someone who can only look at the
              trip gets no Additional Activities (it's for planning: places to add, must-visits, exclusions, styles). */}
          {((tripId && myRole) || (!viewOnly && (additionalStops.length > 0 || mustVisitContext))) && (
            <div
              data-assistant-area
              className="absolute top-4 @max-[44rem]:top-16 right-14 bottom-36 z-20 flex flex-col items-end gap-2 pointer-events-none [&>*]:pointer-events-auto"
            >
              <div className="flex flex-wrap items-center justify-end gap-2">
                {tripId && myRole && (
                  <button
                    type="button"
                    onClick={toggleAssistantModal}
                    aria-pressed={assistantOpen}
                    className={`flex items-center gap-2 rounded-full border px-4 py-2 text-xs font-semibold shadow-md backdrop-blur transition-all cursor-pointer group ${
                      assistantOpen
                        ? "border-amber bg-amber text-white"
                        : "border-(--color-border-strong) bg-surface/95 text-ink hover:bg-surface"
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
                {!viewOnly && (
                <button
                  type="button"
                  onClick={toggleAddStopsModal}
                  aria-pressed={isAddStopsOpen}
                  className={`flex items-center gap-2 rounded-full border px-4 py-2 text-xs font-semibold shadow-md backdrop-blur transition-all cursor-pointer group ${
                    isAddStopsOpen
                      ? "border-amber bg-amber text-white"
                      : "border-(--color-border-strong) bg-surface/95 text-ink hover:bg-surface"
                  }`}
                  aria-label={isAddStopsOpen ? "Close additional activities" : "Open additional activities"}
                >
                  <span className={`w-2 h-2 rounded-full transition-transform ${isAddStopsOpen ? "bg-white scale-110" : "bg-amber group-hover:scale-125"}`} />
                  <span>Additional Activities</span>
                  {(additionalStops.length > 0 || savedMustVisit.length > 0) && (
                    <span className={`rounded-full px-1.5 py-0.2 text-[10px] font-bold ${
                      isAddStopsOpen ? "bg-white/20 text-white" : "bg-amber/15 text-amber"
                    }`}>
                      {additionalStops.length + savedMustVisit.length}
                    </span>
                  )}
                  <svg
                    width="14"
                    height="14"
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    className={`transition-transform duration-150 ${isAddStopsOpen ? "rotate-90" : ""}`}
                  >
                    <path d="M6 4l4 4-4 4" />
                  </svg>
                </button>
                )}
              </div>
              {isAddStopsOpen && !viewOnly ? (
                <PhoneSheet
                  label="Additional activities"
                  onClose={() => {
                    setIsAddStopsOpen(false);
                    setViewingStopId(null);
                  }}
                >
                <div className="w-[420px] sm:w-[480px] max-w-[calc(100vw-4.5rem)] rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col min-h-0 max-h-full transition-all animate-in fade-in zoom-in-95 duration-150">
                  {/* Tile Header */}
                  <div className="p-3.5 border-b border-border bg-surface/50">
                    <div className="flex items-center justify-between">
                      <div className="min-w-0 pr-2">
                        <div className="flex items-center gap-1.5">
                          <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                          <h3 className="font-display text-sm font-bold text-ink truncate">
                            Additional Activities & Preferences
                          </h3>
                        </div>
                        <p className="text-[11px] text-muted truncate mt-0.5">
                          Extra suggestions, must-visits, and excluded locations
                        </p>
                      </div>

                      <button
                        onClick={() => {
                          setIsAddStopsOpen(false);
                          setViewingStopId(null);
                        }}
                        className="text-muted hover:text-ink p-1.5 rounded-lg hover:bg-surface transition-colors cursor-pointer shrink-0 [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center [@media(pointer:coarse)]:justify-center [@media(pointer:coarse)]:size-11"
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

                    {/* Navigation Tabs */}
                    <div className="flex items-center gap-1 mt-2.5 pt-2 border-t border-border/60 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                      <button
                        type="button"
                        onClick={() => {
                          setAdditionalMenuTab("suggestions");
                          setViewingStopId(null);
                        }}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shrink-0 whitespace-nowrap ${
                          additionalMenuTab === "suggestions"
                            ? "bg-amber text-white shadow-xs"
                            : "text-muted hover:text-ink hover:bg-surface"
                        }`}
                      >
                        <span>Suggestions</span>
                        {additionalStops.length > 0 && (
                          <span className={`text-[10px] px-1.5 py-0.2 rounded-full ${
                            additionalMenuTab === "suggestions" ? "bg-white/20 text-white" : "bg-border text-muted"
                          }`}>
                            {additionalStops.length}
                          </span>
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setAdditionalMenuTab("places");
                          setViewingStopId(null);
                        }}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shrink-0 whitespace-nowrap ${
                          additionalMenuTab === "places"
                            ? "bg-amber text-white shadow-xs"
                            : "text-muted hover:text-ink hover:bg-surface"
                        }`}
                      >
                        <span>Locations</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setAdditionalMenuTab("must-visit");
                          setViewingStopId(null);
                        }}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shrink-0 whitespace-nowrap ${
                          additionalMenuTab === "must-visit"
                            ? "bg-amber text-white shadow-xs"
                            : "text-muted hover:text-ink hover:bg-surface"
                        }`}
                      >
                        <span>★ Must-Visit</span>
                        {savedMustVisit.length > 0 && (
                          <span className={`text-[10px] px-1.5 py-0.2 rounded-full ${
                            additionalMenuTab === "must-visit" ? "bg-white/20 text-white" : "bg-border text-muted"
                          }`}>
                            {savedMustVisit.length}
                          </span>
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setAdditionalMenuTab("exclude");
                          setViewingStopId(null);
                        }}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shrink-0 whitespace-nowrap ${
                          additionalMenuTab === "exclude"
                            ? "bg-amber text-white shadow-xs"
                            : "text-muted hover:text-ink hover:bg-surface"
                        }`}
                      >
                        <span>Exclude</span>
                        {shownExcludedLocations.length + shownExcludedActivities.length > 0 && (
                          <span className={`text-[10px] px-1.5 py-0.2 rounded-full ${
                            additionalMenuTab === "exclude" ? "bg-white/20 text-white" : "bg-border text-muted"
                          }`}>
                            {shownExcludedLocations.length + shownExcludedActivities.length}
                          </span>
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setAdditionalMenuTab("styles");
                          setViewingStopId(null);
                        }}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shrink-0 whitespace-nowrap ${
                          additionalMenuTab === "styles"
                            ? "bg-amber text-white shadow-xs"
                            : "text-muted hover:text-ink hover:bg-surface"
                        }`}
                      >
                        <span>Styles</span>
                        {(shownTripStyles.length > 0 || shownExcludedStyles.length > 0) && (
                          <span className={`text-[10px] px-1.5 py-0.2 rounded-full ${
                            additionalMenuTab === "styles" ? "bg-white/20 text-white" : "bg-border text-muted"
                          }`}>
                            {shownTripStyles.length + shownExcludedStyles.length}
                          </span>
                        )}
                      </button>
                    </div>
                  </div>

                  {additionalMenuTab === "must-visit" ? (
                    <div className="p-4 overflow-y-auto min-h-0">
                      {tripId ? (
                        <MustVisitSection
                          tripId={tripId}
                          trip={shownTrip}
                          currentUserId={firebaseUser?.uid}
                          isOwner={myRole === "owner"}
                          context={mustVisitContext}
                          canEdit={canEditMustVisit && !versionPreview}
                          results={mustVisitResults}
                          initialQuery={mustVisitQuery ?? undefined}
                          onTripChange={setLoadedTrip}
                        />
                      ) : (
                        <p className="wp-helper">Must-visit places are available once the trip is saved.</p>
                      )}
                    </div>
                  ) : additionalMenuTab === "exclude" ? (
                    <div className="p-4 overflow-y-auto min-h-0 space-y-3">
                      <div>
                        <h4 className="font-display text-sm font-bold text-ink flex items-center gap-1.5">
                          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-muted shrink-0">
                            <path d="M4 4l8 8M12 4l-8 8" />
                          </svg>
                          <span>Locations to Not Suggest</span>
                        </h4>
                        <p className="text-xs text-muted mt-0.5">Cities, regions or places to avoid on this trip: nothing in or right around them is suggested.</p>
                        {!versionPreview &&
                          (!loadedTrip?.preferences?.excludedLocations || loadedTrip.preferences.excludedLocations.length === 0) &&
                          profile?.preferences?.excludedLocations &&
                          profile.preferences.excludedLocations.length > 0 &&
                          excludedLocations.length > 0 && (
                            <p className="text-[10px] text-[#8a5b12] font-medium mt-1">
                              <Icon name="sparkles" size={13} className="mr-1" />Auto-filled from your profile preferences
                            </p>
                        )}
                      </div>
                      <LocationMultiPicker
                        label="Add location to not suggest"
                        placeholder="Search places or cities to avoid..."
                        places={shownExcludedLocations}
                        onAddPlace={handleAddExcludedLocation}
                        onRemovePlace={handleRemoveExcludedLocation}
                        disabled={!canEditMustVisit || excludedSaving || versionPreview !== null}
                        hideAddButton={true}
                      />
                      <div className="pt-3 border-t border-border/70">
                        <h4 className="font-display text-sm font-bold text-ink">Activities Taken Out</h4>
                        <p className="text-xs text-muted mt-0.5">
                          Single places you excluded from the plan or suggestions. Only the place itself is left out, and
                          excluding one doesn&apos;t replan the trip: the next replan leaves it out too.
                        </p>
                        {shownExcludedActivities.length === 0 ? (
                          <p className="text-[11px] text-muted mt-2">
                            None yet. Use Exclude on an activity or suggestion to take it out.
                          </p>
                        ) : (
                          <ul className="mt-2 flex flex-wrap gap-1.5">
                            {shownExcludedActivities.map((place) => (
                              <li
                                key={place.placeId}
                                className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-700"
                              >
                                <span className="truncate max-w-48">{place.name}</span>
                                <button
                                  type="button"
                                  disabled={!canEditMustVisit || excludedSaving || versionPreview !== null}
                                  onClick={() =>
                                    void handleExcludedActivitiesChange(
                                      excludedActivities.filter((p) => p.placeId !== place.placeId),
                                      `${place.name} can be suggested again.`,
                                    )
                                  }
                                  aria-label={`Allow ${place.name} again`}
                                  title={`Allow ${place.name} again`}
                                  className="cursor-pointer rounded-full px-0.5 hover:text-rose-900 disabled:cursor-not-allowed disabled:opacity-50"
                                >
                                  ✕
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      {excludedSaving && (
                        <p className="text-[11px] text-muted mt-2">Saving and updating suggestions…</p>
                      )}
                      {!canEditMustVisit && (
                        <p className="text-[11px] text-muted mt-2">Only the trip&apos;s owner and editors can change these.</p>
                      )}
                      {canEditMustVisit && versionPreview && (
                        <p className="text-[11px] text-muted mt-2">These are the earlier version&apos;s. Go back to the current trip to change them.</p>
                      )}
                      {excludedError && <p className="text-xs text-red-600 mt-2">{excludedError}</p>}
                    </div>
                  ) : additionalMenuTab === "places" ? (
                    <SuggestedPlacesPanel
                      tripId={tripId}
                      tripType={loadedTrip?.tripType ?? tripType}
                      selectedId={pickedSuggestedPlace?.placeId ?? null}
                      onSelect={setPickedSuggestedPlace}
                      onAdd={tripId && canEditMustVisit ? (place) => void addSuggestedPlace(place) : undefined}
                      adding={addingPlace}
                    />
                  ) : additionalMenuTab === "styles" ? (
                    <div className="p-4 overflow-y-auto min-h-0 space-y-3">
                      <div>
                        <h4 className="font-display text-sm font-bold text-ink flex items-center justify-between">
                          <span>Trip Style Preferences</span>
                          <span className="text-[11px] font-normal text-muted">
                            {shownTripStyles.length} included • {shownExcludedStyles.length} excluded
                          </span>
                        </h4>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {AVAILABLE_STYLES.map((opt) => {
                          const isSelected = shownTripStyles.includes(opt.value);
                          const isExcluded = shownExcludedStyles.includes(opt.value);
                          return (
                            <div
                              key={opt.value}
                              onClick={() => void handleCycleTripStyle(opt.value)}
                              aria-pressed={isSelected || isExcluded}
                              className={`wp-option select-none transition-all cursor-pointer p-3 ${
                                isExcluded
                                  ? "wp-option--exclude border-rose-300 dark:border-rose-900/60 bg-rose-50/20 dark:bg-rose-950/10"
                                  : isSelected
                                  ? "border-amber ring-1 ring-amber/30 bg-amber/5"
                                  : ""
                              }`}
                            >
                              <div className="flex items-start justify-between gap-1 mb-1">
                                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                                  {opt.category}
                                </span>
                                <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
                                  <button
                                    type="button"
                                    disabled={!canEditMustVisit || stylesSaving || versionPreview !== null}
                                    onClick={() => void handleToggleTripStyle(opt.value)}
                                    aria-label={`Include ${opt.label}`}
                                    title={isSelected ? `Remove ${opt.label} from included` : `Include ${opt.label}`}
                                    className={`w-5 h-5 rounded flex items-center justify-center transition-colors cursor-pointer text-[10px] font-bold ${
                                      isSelected
                                        ? "bg-amber text-white shadow-xs"
                                        : "border border-border bg-surface text-muted hover:text-amber hover:border-amber/70"
                                    }`}
                                  >
                                    <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                                      <path d="M20 6L9 17l-5-5" />
                                    </svg>
                                  </button>
                                  <button
                                    type="button"
                                    disabled={!canEditMustVisit || stylesSaving || versionPreview !== null}
                                    onClick={() => void handleToggleTripExcludedStyle(opt.value)}
                                    aria-label={`Exclude ${opt.label}`}
                                    title={isExcluded ? `Remove ${opt.label} from excluded` : `Exclude ${opt.label}`}
                                    className={`w-5 h-5 rounded flex items-center justify-center transition-colors cursor-pointer text-[10px] font-bold ${
                                      isExcluded
                                        ? "bg-rose-500 text-white shadow-xs"
                                        : "border border-border bg-surface text-muted hover:text-rose-500 hover:border-rose-400"
                                    }`}
                                  >
                                    ✕
                                  </button>
                                </div>
                              </div>
                              <div>
                                <div className={`text-xs font-semibold ${isExcluded ? "text-rose-600 dark:text-rose-400" : isSelected ? "text-amber" : "text-ink"}`}>
                                  {opt.label}
                                </div>
                                <div className="text-[10px] text-muted line-clamp-2 mt-0.5 leading-snug">
                                  {opt.description}
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      {stylesSaving && (
                        <p className="text-[11px] text-muted mt-2">Saving style preferences…</p>
                      )}
                      {!canEditMustVisit && (
                        <p className="text-[11px] text-muted mt-2">Only the trip&apos;s owner and editors can change these.</p>
                      )}
                      {stylesError && <p className="text-xs text-red-600 mt-2">{stylesError}</p>}
                    </div>
                  ) : viewingStop ? (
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
                      <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0 max-sm:max-h-none max-sm:flex-1">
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
                                  setAdditionalMenuTab("must-visit");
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
                          const suggestionPlaceId = suggestion.placeId ?? suggestion.place_id ?? null;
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

                                <div className="flex items-end gap-1.5 mt-1">
                                  <p className="min-w-0 flex-1 text-[10px] text-muted leading-tight line-clamp-2">
                                    {suggestion.description}
                                  </p>
                                  {myRole && suggestionPlaceId && suggestionVotes.vetoed.has(suggestionPlaceId) && (
                                    <span
                                      className="wp-tag shrink-0"
                                      title="The trip's owner took this off the must-visit list, so votes won't add it again"
                                    >
                                      Vetoed
                                    </span>
                                  )}
                                  {myRole && suggestionPlaceId && mustVisitPlaceIds.has(suggestionVotes.picked[suggestionPlaceId]) && (
                                    <span
                                      className="wp-tag shrink-0"
                                      title="A majority of the group voted for it, so it's on the trip's must-visit list"
                                    >
                                      Must-visit
                                    </span>
                                  )}
                                  {myRole && suggestionPlaceId && (
                                    <SuggestionVoteButtons
                                      placeName={suggestion.name}
                                      votes={suggestionVotes.votes[suggestionPlaceId]}
                                      myUid={firebaseUser?.uid ?? null}
                                      usernames={memberUsernames}
                                      onVote={(vote) => void voteOnStop(suggestion, suggestionPlaceId, vote)}
                                    />
                                  )}
                                </div>
                              </div>
                            </article>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
                </PhoneSheet>
              ) : tripId && myRole && assistantOpen ? (
                /* The chat, and a place it linked to beside it (on narrower screens, in its place until closed).
                   On phones it's a full-screen sheet, the place filling it in the chat's place until closed. */
                <PhoneSheet label="Trip assistant" onClose={closeAssistant}>
                <div
                  className={`flex min-h-0 flex-1 items-start justify-end gap-2 ${assistantExpanded ? "" : "max-h-[42rem]"}`}
                >
                  {(assistantStop ?? assistantSuggestion) && (
                    <div
                      key={assistantPlaceId}
                      data-sheet-fill
                      className="flex max-h-full w-80 max-w-[calc(100vw-4.5rem)] flex-col overflow-hidden rounded-2xl border border-border bg-panel/95 shadow-xl backdrop-blur-md animate-in fade-in zoom-in-95 duration-150 origin-top-right sm:w-96 xl:w-80"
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
                          actions={
                            // A place a nearby answer found that the trip doesn't have (TomTom's): shown, not
                            // addable here, since the itinerary holds only the trip's places. The chat can book it.
                            (assistantSuggestion.placeId ?? "").startsWith("tomtom:")
                              ? null
                              : renderStopAddButton(assistantSuggestion, true)
                          }
                          onClose={closeAssistantPlace}
                        />
                      ) : null}
                    </div>
                  )}
                  <div
                    ref={assistantBoxRef}
                    data-sheet-fill
                    style={assistantSize ? {
                      width: assistantSize.width,
                      maxWidth: "calc(100vw - 5rem)",
                      height: assistantSize.height ?? undefined,
                      // Within the map if the window gets smaller: its column stops 9rem above the map's bottom.
                      maxHeight: "calc(100% + 8rem)",
                    } : undefined}
                    className={`relative min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-panel/95 shadow-xl backdrop-blur-md origin-top-right animate-in fade-in zoom-in-95 duration-150 ${
                      // Its opening animation stays on in every size, so it plays once, when the chat opens.
                      assistantSize ? (assistantSize.height === null ? "h-full" : "") : "h-full w-80 sm:w-96"
                    } ${
                      // A linked place opens beside the chat where there's room, else in its place until closed.
                      assistantStop ?? assistantSuggestion ? (assistantExpanded ? "hidden 2xl:flex" : "hidden xl:flex") : "flex"
                    }`}
                  >
                    <AssistantPanel
                      ref={assistantRef}
                      tripId={tripId}
                      onClose={closeAssistant}
                      canOpenPlace={canOpenAssistantPlace}
                      onOpenPlace={openAssistantPlace}
                      canEdit={canEditMustVisit}
                      beforeApply={flushPlanSave}
                      onTripChanged={(change) => void handleAssistantChange(change)}
                      previewingId={previewChange?.id ?? null}
                      onPreviewChange={(change) => {
                        if (change) setVersionPreview(null);
                        setPreviewChange(change);
                      }}
                      expanded={assistantExpanded}
                      onToggleExpanded={toggleAssistantExpanded}
                    />
                    <ResizeHandles
                      box={assistantBoxRef}
                      min={ASSISTANT_MIN_SIZE}
                      limits={assistantLimits}
                      onResize={dragAssistantTo}
                      onResizeEnd={endAssistantDrag}
                    />
                  </div>
                </div>
                </PhoneSheet>
              ) : null}
            </div>
          )}

          {/* Bottom Floating Route Breadcrumb - hidden per user request */}
          {/*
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
          */}
        </PlanningMapArea>
        }
      />


      {isStartOpen && (
        <Modal
          open
          onClose={() => !starting && setIsStartOpen(false)}
          busy={starting}
          title="Start the trip?"
          description="The trip opens on Day 1, as a checklist of each day's plans."
          footer={
            <>
              <Button variant="secondary" onClick={() => setIsStartOpen(false)} disabled={starting}>Keep planning</Button>
              <Button onClick={() => void startTripNow()} loading={starting}>Start trip</Button>
            </>
          }
        >
          <p className="wp-body-sm">
            Everyone on the trip checks off activities as they go and finishes each day, which locks it. Finishing the
            last day completes the trip. The owner can take it back to planning until then.
          </p>
          {startError && <p className="wp-helper wp-helper--error" role="alert">{startError}</p>}
        </Modal>
      )}

      {flightReplan && (
        <Modal
          open
          onClose={() => !replanningForFlight && setFlightReplan(null)}
          busy={replanningForFlight}
          title="Plan around your new flight?"
          description={flightReplan.landsAt ? `It lands ${landingText(flightReplan.landsAt)}.` : undefined}
          footer={
            <>
              <Button variant="secondary" onClick={() => setFlightReplan(null)} disabled={replanningForFlight}>Keep my plan</Button>
              <Button onClick={() => void replanAroundFlight(flightReplan.landsAt)} loading={replanningForFlight}>Plan around it</Button>
            </>
          }
        >
          <p className="wp-body-sm">
            Nothing is planned before you land, and the day you land is lighter. Planning the days again replaces the
            changes you made to the plan.
          </p>
        </Modal>
      )}

      {loadedTrip && showCopyDialog && (
        <CopyTripDialog open trip={loadedTrip} onClose={closeCopy} />
      )}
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
        tripIsPublished={Boolean(loadedTrip?.publishedAs)}
        linkOnly={viewOnly}
        tripDescription={loadedTrip?.description ?? null}
        onDescriptionUpdated={(description) => {
          if (loadedTrip) setLoadedTrip({ ...loadedTrip, description });
        }}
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
                    estimatedCostUsd: liveBudgetTotal,
                    name: currentTripTitle,
                    tempUnit: activeTempUnit,
                  })
                )
            : undefined
        }
      />

      <Toast message={conflictToast} onClose={() => setConflictToast(null)} />

      {expenseEditor && groupBudget.budget && firebaseUser && tripId && (
        <AddExpenseModal key={expenseEditor.key} open onClose={() => setExpenseEditor(null)} tripId={tripId}
          budget={groupBudget.budget} myUid={firebaseUser.uid} places={placesToLog} tripDays={tripDayCount ?? planDaysState.length}
          expense={expenseEditor.expense} preset={expenseEditor.preset}
          onSaved={(message) => { setExpenseNotice(message); groupBudget.reload(); }} />
      )}
      <Toast message={expenseNotice} onClose={() => setExpenseNotice(null)} />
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

      <Modal open={isVersionHistoryOpen} onClose={() => setIsVersionHistoryOpen(false)} title="Version history" size="wide">
        <VersionHistoryPanel
          tripId={tripId || ""}
          tripVersion={loadedTrip?.version}
          previewingVersion={versionPreview?.version.version ?? null}
          onPreview={(version) => void handlePreviewVersion(version)}
        />
      </Modal>
    </div>
  );
}

const STAYS_MEMORY_KEY = (tripId: string) => `waypoint:stay-hotels:${tripId}`;

/** The stays remembered for this trip, if they were looked up for this same plan (`planKey`). */
function readRememberedStays(tripId: string | null | undefined, planKey: string): StayHotels[] {
  if (!tripId || !planKey || typeof window === "undefined") return [];
  try {
    const raw = window.sessionStorage.getItem(STAYS_MEMORY_KEY(tripId));
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return [];
    const kept = parsed as { planKey?: unknown; stays?: unknown };
    return kept.planKey === planKey && Array.isArray(kept.stays) ? (kept.stays as StayHotels[]) : [];
  } catch {
    return [];
  }
}

function rememberStays(tripId: string, planKey: string, stays: StayHotels[]): void {
  try {
    if (stays.length > 0) window.sessionStorage.setItem(STAYS_MEMORY_KEY(tripId), JSON.stringify({ planKey, stays }));
  } catch {
    // storage full or unavailable: the pins just wait for the request
  }
}

/** The least time between one day's view being picked and the next one being applied. */
const DAY_SWITCH_MIN_MS = 700;

/** The longest a road trip's map waits for its route from the server before drawing without it. */
const ROUTE_WAIT_MS = 8000;

export default function TripPlanningPage() {
  return (
    <Suspense
      fallback={
        <div className="h-dvh w-full flex flex-col items-center justify-center bg-ground text-ink">
          <div className="w-8 h-8 border-4 border-amber border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-sm font-semibold text-muted">Loading your itinerary workspace...</p>
        </div>
      }
    >
      <TripPlanningContent />
    </Suspense>
  );
}
