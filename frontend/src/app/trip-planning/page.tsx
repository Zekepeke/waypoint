"use client";

import React, { useState, useEffect, useRef, Suspense, type DragEvent, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import TripMap from "@/components/TripMap";
import {
  ApiError,
  getTrip,
  getTripPlan,
  generateTripPlan,
  getTripRoute,
  cancelPlacePhotoLookups,
  prefetchPlacePhotos,
  setPhotoTrip,
  savePlanDays,
  toStoredMustVisit,
  updateTripBudget,
  updateTripMustVisit,
  type MustVisitPlace,
  type MustVisitTripContext,
  type BudgetSummary,
  type PlanDayEdit,
  type TripRouteResult,
  type TripResponse,
  type TripType,
  type PlanDayWeather,
  type PlanActivityWeather,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import {
  adaptPlanToTripLocations,
  buildRecommenderStops,
  convertDetourToKm,
  rankSwapSuggestions,
  type PlanDaySummary,
} from "@/lib/tripAdapter";
import {
  insertVisit,
  isPlanned,
  milesLabel,
  nearestDay,
  nearestVisits,
  planDays,
  removeVisit,
  replaceVisit,
  retimeVisit,
  suggestionFromVisit,
  suggestionsForSlot,
  toMinutes,
  toPlanEdit,
  visitFromSuggestion,
  visitsOn,
} from "@/lib/itineraryEdits";
import InsertStopPicker from "@/components/itinerary/InsertStopPicker";
import TimeRangeEditor from "@/components/itinerary/TimeRangeEditor";
import { MustVisitPicker } from "@/components/MustVisitPicker";
import { useAuth } from "@/context/AuthContext";
import { DayWeatherTile, ActivityWeatherTile } from "@/components/WeatherTile";
import PlaceImage from "@/components/PlaceImage";
import PlaceFacts from "@/components/PlaceFacts";
import BudgetTracker, { CostBadge } from "@/components/itinerary/BudgetTracker";
import { getNormalizedCoords } from "@/lib/mapCache";
import UserMenu from "@/components/auth/UserMenu";

export type PlaceGeometry = {
  location: {
    lat: number;
    lng: number;
  };
};

/** What a place is and how to reach it, shown so travelers needn't look it up elsewhere. */
export type PlaceInfo = {
  /** Recommendation category ("museum", "restaurant"). */
  category?: string | null;
  isMeal?: boolean;
  score?: number | null;
  /** Why the planner picked it ("One of the area's top sights"). */
  reasons?: string[] | null;
  /** One line on what it is. */
  summary?: string | null;
  /** A paragraph on what it is. */
  about?: string | null;
  /** Street address from OpenStreetMap, when known. */
  address?: string | null;
  website?: string | null;
  phone?: string | null;
  openingHours?: string | null;
  wikipediaUrl?: string | null;
  /** One traveler's estimated cost in USD (0 = free), and how it was estimated. */
  estimatedCostUsd?: number | null;
  costNote?: string | null;
  /** A photo found for the card earlier, stored with the trip, and whether one was looked for (none: show a map). */
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
};

export type SwapSuggestion = PlaceInfo & {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: PlaceGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  travelTime?: string | null;
  matchLabel?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  types?: string[] | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
};

export type TripLocation = PlaceInfo & {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: PlaceGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  nights?: number | null;
  type?: string | null;
  types?: string[] | null;
  status?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  suggestions?: SwapSuggestion[] | null;
  dayNumber?: number | null;
  dayTitle?: string | null;
  dayDate?: string | null;
  /** The plan day it's on (YYYY-MM-DD), for saving edits. */
  planDate?: string | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
  /** On the trip's must-visit list: always kept by the planner. */
  mustVisit?: boolean;
};

export type DayGroupedLocations = {
  dayNumber: number;
  dayTitle: string;
  dayDate?: string | null;
  dayWeather?: PlanDayWeather | null;
  locations: TripLocation[];
  totalStops: number;
};

function formatDisplayTime(t?: string | null): string {
  if (!t) return "";
  const parts = t.split(":");
  if (parts.length < 2) return t;
  const h = parseInt(parts[0], 10);
  const m = parts[1].slice(0, 2);
  if (isNaN(h)) return t;
  const ampm = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12}:${m} ${ampm}`;
}

function formatTimeWindow(
  startTime?: string | null,
  endTime?: string | null,
  timeWindow?: string | null
): string | null {
  if (timeWindow) return timeWindow;
  if (!startTime) return null;
  const s = formatDisplayTime(startTime);
  if (!endTime) return s;
  const e = formatDisplayTime(endTime);
  return `${s} – ${e}`;
}

const US_STATE_CODES = new Set([
  "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
  "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
  "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
  "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
  "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
  "DC", "PR", "VI", "GU", "AS", "MP",
]);

const CANADIAN_PROVINCES = new Set([
  "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
]);

const AUSTRALIAN_STATES = new Set([
  "NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT",
]);

const US_STATE_NAMES: Record<string, string> = {
  alabama: "AL", alaska: "AK", arizona: "AZ", arkansas: "AR", california: "CA",
  colorado: "CO", connecticut: "CT", delaware: "DE", florida: "FL", georgia: "GA",
  hawaii: "HI", idaho: "ID", illinois: "IL", indiana: "IN", iowa: "IA",
  kansas: "KS", kentucky: "KY", louisiana: "LA", maine: "ME", maryland: "MD",
  massachusetts: "MA", michigan: "MI", minnesota: "MN", mississippi: "MS", missouri: "MO",
  montana: "MT", nebraska: "NE", nevada: "NV", "new hampshire": "NH", "new jersey": "NJ",
  "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", ohio: "OH",
  oklahoma: "OK", oregon: "OR", pennsylvania: "PA", "rhode island": "RI", "south carolina": "SC",
  "south dakota": "SD", tennessee: "TN", texas: "TX", utah: "UT", vermont: "VT",
  virginia: "VA", washington: "WA", "west virginia": "WV", wisconsin: "WI", wyoming: "WY",
  "district of columbia": "DC", "puerto rico": "PR",
};

function extractUSState(str: string): { state: string; remainingText: string } | null {
  if (!str) return null;
  const codeMatch = str.match(/\b([A-Z]{2})\b(?:\s+\d{5}(?:-\d{4})?)?/);
  if (codeMatch && US_STATE_CODES.has(codeMatch[1])) {
    const state = codeMatch[1];
    const remainingText = str.slice(0, codeMatch.index).trim();
    return { state, remainingText };
  }

  const lower = str.toLowerCase();
  for (const [name, code] of Object.entries(US_STATE_NAMES)) {
    const idx = lower.indexOf(name);
    if (idx !== -1) {
      const remainingText = str.slice(0, idx).trim();
      return { state: code, remainingText };
    }
  }

  return null;
}

function isProvinceOrPostalOnly(str: string): boolean {
  const trimmed = str.trim();
  const caMatch = trimmed.match(/^([A-Z]{2})\b(?:\s+[A-Z\d]{3}\s*[A-Z\d]{3})?$/i);
  if (caMatch && CANADIAN_PROVINCES.has(caMatch[1].toUpperCase())) {
    return true;
  }
  const auMatch = trimmed.match(/^([A-Z]{2,3})\s+\d{4}$/i);
  if (auMatch && AUSTRALIAN_STATES.has(auMatch[1].toUpperCase())) {
    return true;
  }
  if (/^[A-Z0-9\s-]{3,10}$/i.test(trimmed) && /\d/.test(trimmed) && trimmed.length <= 10) {
    return true;
  }
  return false;
}

function cleanInternationalCity(raw: string): string {
  let cleaned = raw.trim();
  cleaned = cleaned.replace(/^[A-Z]{1,2}-?\d{4,6}\s+/i, "");
  cleaned = cleaned.replace(/^\d{4,6}\s+/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$/i, "");
  for (const auState of AUSTRALIAN_STATES) {
    const reg = new RegExp(`\\s+${auState}\\s+\\d{4}$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  for (const caProv of CANADIAN_PROVINCES) {
    const reg = new RegExp(`\\s+${caProv}\\b.*$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  cleaned = cleaned.replace(/\s+[\d-]{4,10}$/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{2}$/, "");
  return cleaned.trim();
}

/**
 * Shortens formatted addresses to:
 * - Inside the US: "City, State" (e.g. "Chicago, IL", "Porter, IN")
 * - Outside the US: "City, Country" (e.g. "Paris, France", "London, United Kingdom", "Tokyo, Japan")
 */
/** "Day 2 · Barcelona" -> "Barcelona": the header already says which day it is. */
function dayPlaceName(title: string, dayNumber: number): string {
  const name = title.replace(new RegExp(`^Day\\s*${dayNumber}\\s*[·:-]\\s*`, "i"), "").trim();
  return name || `Day ${dayNumber}`;
}

function formatShortAddress(address?: string | null, placeName?: string | null): string {
  if (!address) return "";
  const trimmed = address.trim();
  if (!trimmed) return "";

  const parts = trimmed.split(",").map((p) => p.trim()).filter(Boolean);
  if (parts.length === 0) return "";

  // If first part is the place name itself, omit it to avoid mistaking it for city/country
  if (placeName && parts.length > 1 && parts[0].toLowerCase() === placeName.toLowerCase()) {
    parts.shift();
  }

  if (parts.length === 1) return parts[0];

  const lastPart = parts[parts.length - 1];
  const upperLast = lastPart.toUpperCase();
  const isExplicitUS =
    upperLast === "USA" ||
    upperLast === "US" ||
    upperLast === "UNITED STATES" ||
    upperLast === "UNITED STATES OF AMERICA";

  const secondToLast = parts.length >= 2 ? parts[parts.length - 2] : "";
  const stateFromSecondToLast = extractUSState(secondToLast);
  const stateFromLast = !isExplicitUS ? extractUSState(lastPart) : null;

  if (isExplicitUS && stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    let city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    if (!city && stateFromSecondToLast.remainingText) {
      city = stateFromSecondToLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromLast) {
    const state = stateFromLast.state;
    let city = parts.length >= 2 ? parts[parts.length - 2] : stateFromLast.remainingText;
    if (!city && stateFromLast.remainingText) {
      city = stateFromLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    const city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    return city ? `${city}, ${state}` : state;
  }

  if (isExplicitUS) {
    const city = parts.length >= 2 ? parts[parts.length - 2] : parts[0];
    return `${city}, USA`;
  }

  // Outside the United States: City, Country
  const country = lastPart;
  let rawCity = parts.length >= 2 ? parts[parts.length - 2] : "";

  if (isProvinceOrPostalOnly(rawCity) && parts.length >= 3) {
    rawCity = parts[parts.length - 3];
  }

  let city = cleanInternationalCity(rawCity);
  if (!city) {
    city = rawCity;
  }

  return city ? `${city}, ${country}` : country;
}

function groupLocationsByDay(locations: TripLocation[]): DayGroupedLocations[] {
  if (!locations.length) return [];

  const dayBuckets = new Map<
    number,
    {
      dayTitle?: string | null;
      dayDate?: string | null;
      dayWeather?: PlanDayWeather | null;
      items: TripLocation[];
    }
  >();
  let currentDay = 1;

  locations.forEach((loc) => {
    let day = loc.dayNumber ?? null;
    if (day == null) {
      day = currentDay;
    } else {
      currentDay = day;
    }

    if (!dayBuckets.has(day)) {
      dayBuckets.set(day, {
        dayTitle: loc.dayTitle || `Day ${day}`,
        dayDate: loc.dayDate,
        dayWeather: loc.dayWeather,
        items: [],
      });
    }

    const bucket = dayBuckets.get(day)!;
    if (!bucket.dayTitle && loc.dayTitle) bucket.dayTitle = loc.dayTitle;
    if (!bucket.dayDate && loc.dayDate) bucket.dayDate = loc.dayDate;
    if (!bucket.dayWeather && loc.dayWeather) bucket.dayWeather = loc.dayWeather;
    bucket.items.push(loc);

    if (loc.nights && loc.nights > 0 && loc.dayNumber == null) {
      currentDay += loc.nights;
    }
  });

  const result: DayGroupedLocations[] = [];
  const sortedDayKeys = Array.from(dayBuckets.keys()).sort((a, b) => a - b);

  for (const dayNum of sortedDayKeys) {
    const bucket = dayBuckets.get(dayNum)!;
    result.push({
      dayNumber: dayNum,
      dayTitle: bucket.dayTitle || `Day ${dayNum}`,
      dayDate: bucket.dayDate,
      dayWeather: bucket.dayWeather,
      locations: bucket.items,
      totalStops: bucket.items.length,
    });
  }

  return result;
}

const groupLocationsByDayAndTime = groupLocationsByDay;

export type TripMapRenderProps = {
  locations: TripLocation[];
  selectedLocation: TripLocation | null;
  onSelectLocation: (location: TripLocation) => void;
};

export type TripPlanningPageProps = {
  locations?: TripLocation[] | null;
  isLoading?: boolean;
  error?: string | null;
  tripTitle?: string | null;
  saveStatus?: string | null;
  onBack?: () => void;
  onRetryLocations?: () => void;
  onAddStop?: () => void;
  onEditLocation?: (location: TripLocation) => void;
  onShare?: () => void;
  onViewCalendar?: () => void;
  onLocationsChange?: (locations: TripLocation[]) => void;
  loadSuggestions?: (location: TripLocation) => Promise<SwapSuggestion[] | null | undefined>;
  onSwapLocation?: (
    location: TripLocation,
    suggestion: SwapSuggestion
  ) => Promise<TripLocation | null | undefined> | TripLocation | null | undefined;
  additionalSuggestions?: SwapSuggestion[] | null;
  onAddSuggestedStop?: (stop: SwapSuggestion) => void;
  renderMap?: (props: TripMapRenderProps) => ReactNode;
  tripType?: "destination" | "road_trip" | string | null;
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

function TripPlanningContent({
  locations: incomingLocations,
  isLoading = false,
  error = null,
  tripTitle = "Trip Itinerary",
  saveStatus = "Saved to cloud",
  onBack,
  onRetryLocations,
  onAddStop,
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

  // Real itinerary locations and suggested stops; default empty until loaded from backend API
  const [locations, setLocations] = useState<TripLocation[]>(
    incomingLocations ?? []
  );
  const [additionalStops, setAdditionalStops] = useState<SwapSuggestion[]>(
    incomingAdditionalSuggestions ?? []
  );
  const [currentTripTitle, setCurrentTripTitle] = useState<string>(
    tripTitle ?? "Trip Itinerary"
  );
  const [tripType, setTripType] = useState<string>(incomingTripType ?? "road_trip");
  const [currentSaveStatus, setCurrentSaveStatus] = useState<string>(
    saveStatus ?? "Saved to cloud"
  );
  // Do not complete mapping API calls until data is returned from backend API
  const [pageLoading, setPageLoading] = useState<boolean>(Boolean(tripId));
  const [pageError, setPageError] = useState<string | null>(null);

  const [isAddStopsOpen, setIsAddStopsOpen] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetails, setShowDetails] = useState(false);
  const [suggestions, setSuggestions] = useState<SwapSuggestion[]>([]);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null);
  const [swappingId, setSwappingId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  // The plan's days, kept even when every visit is removed from one, so it can be filled again.
  const [planDaysState, setPlanDays] = useState<PlanDaySummary[]>([]);
  // Editing the itinerary: where a place is being added, whose times are being changed, and what's being dragged.
  const [insertAt, setInsertAt] = useState<{ dayNumber: number; index: number } | null>(null);
  const [editingTimeId, setEditingTimeId] = useState<string | null>(null);
  const [dragging, setDragging] = useState<{ kind: "visit" | "suggestion"; id: string } | null>(null);
  const [dropAt, setDropAt] = useState<{ dayNumber: number; index: number } | null>(null);
  // A suggested stop waiting for the traveler to pick where it goes (from the suggested stops panel).
  const [placing, setPlacing] = useState<SwapSuggestion | null>(null);
  // The suggested stops panel: what's typed in its search, and the stop open in it for a closer look.
  const [stopQuery, setStopQuery] = useState("");
  const [viewingStopId, setViewingStopId] = useState<string | null>(null);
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
  // faster the closer it gets, so a stop can be carried to any day, not just the ones on screen. Browsers don't
  // do this for a scrolling panel inside the page. Listens on the window in the capture phase, since the cards
  // and slots stop drag events from bubbling.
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
  const [routeData, setRouteData] = useState<TripRouteResult | null>(null);
  // What the generated plan costs against the trip's budget; the tracker adds up edits on top of it.
  const [planBudget, setPlanBudget] = useState<BudgetSummary | null>(null);
  const [loadedTrip, setLoadedTrip] = useState<TripResponse | null>(() => {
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
              preferredAirline: found.preferredAirline,
              dailyDrivingDistance: found.dailyDrivingDistance != null ? Number(found.dailyDrivingDistance) : undefined,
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
  const { firebaseUser } = useAuth();
  const [isMustVisitOpen, setIsMustVisitOpen] = useState(false);
  // A search handed over from the suggestions panel when it had no match (story 15).
  const [mustVisitQuery, setMustVisitQuery] = useState<string | null>(null);
  const [mustVisitSaving, setMustVisitSaving] = useState(false);
  const [mustVisitError, setMustVisitError] = useState<string | null>(null);
  const savedMustVisit = loadedTrip?.mustVisit ?? [];
  const myRole = firebaseUser ? loadedTrip?.tripMembers?.[firebaseUser.uid]?.role : undefined;
  const canEditMustVisit = Boolean(tripId && (myRole === "owner" || myRole === "editor"));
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
      const generated = await generateTripPlan(tripId, undefined, token);
      const plan = await getTripPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
      setPlanDays(adapted.days);
      setEditedByHand(false);
      setSelectedId(null);
      setShowDetails(false);
      const unfit = (generated.warnings ?? []).filter((w) => w.toLowerCase().includes("must-visit") || w.startsWith("Couldn't fit"));
      setNotice(unfit.length > 0 ? unfit.join(" ") : "Itinerary updated around your must-visit places.");
      window.setTimeout(() => setNotice(""), 4500);
      setCurrentSaveStatus("Saved to cloud");
    } catch (err) {
      setMustVisitError(err instanceof ApiError ? err.message : "Couldn't update your must-visit places. Please try again.");
      setCurrentSaveStatus("Not saved");
    } finally {
      setMustVisitSaving(false);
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
      await generateTripPlan(tripId, undefined, token);
      const plan = await getTripPlan(tripId, token);
      const adapted = adaptPlanToTripLocations(plan, updated);
      setPlanBudget(plan.budget ?? null);
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
      setPlanDays(adapted.days);
      setEditedByHand(false);
      setCurrentSaveStatus("Saved to cloud");
      flash(plan.budget?.message ?? "Itinerary replanned for your new budget.", 4500);
    } catch (err) {
      setCurrentSaveStatus("Not saved");
      throw err instanceof ApiError ? new Error(err.message) : err;
    }
  }

  // Load real trip and recommendation plan dynamically if ?id=tripId is in URL
  useEffect(() => {
    if (!tripId) return;

    let isMounted = true;
    async function loadTripAndPlan() {
      setPageLoading(true);
      setPageError(null);

      try {
        let token: string | undefined = undefined;
        try {
          if (auth.currentUser) {
            token = await auth.currentUser.getIdToken();
          }
        } catch {
          // guest or unauthenticated
        }

        const trip = await getTrip(tripId!, token);
        if (!isMounted) return;

        setLoadedTrip(trip);
        if (trip?.name) {
          setCurrentTripTitle(trip.name);
        }
        if (trip?.tripType) {
          setTripType(trip.tripType);
        }

        let plan = await getTripPlan(tripId!, token);
        if (!isMounted) return;

        // If not generated or empty, trigger on-demand generation
        if (
          plan.status === "not_generated" ||
          !plan.days ||
          plan.days.length === 0
        ) {
          try {
            await generateTripPlan(tripId!, undefined, token);
            plan = await getTripPlan(tripId!, token);
          } catch (genErr) {
            console.warn("Could not generate on-demand recommendations:", genErr);
          }
        }

        if (!isMounted) return;

        const adapted = adaptPlanToTripLocations(plan, trip);
        setPlanBudget(plan.budget ?? null);
        setPlanDays(adapted.days);
        if (adapted.locations.length > 0) {
          setLocations(adapted.locations);
          onLocationsChange?.(adapted.locations);
        }
        if (adapted.additionalStops.length > 0) {
          setAdditionalStops(adapted.additionalStops);
        }

        // Only fetch driving route from the backend router for road trips with multiple stops
        if (trip?.tripType !== "destination" && adapted.locations.length >= 2) {
          try {
            const route = await getTripRoute(tripId!, token);
            if (isMounted && route) {
              setRouteData(route);
            }
          } catch (routeErr) {
            console.warn("Could not fetch route from backend for trip:", routeErr);
          }
        }

        setCurrentSaveStatus("Saved to cloud");
      } catch (err: unknown) {
        if (!isMounted) return;
        console.error("Error loading trip data:", err);
        setPageError(
          err instanceof Error
            ? err.message
            : "Failed to load itinerary. Showing baseline preview."
        );
      } finally {
        if (isMounted) {
          setPageLoading(false);
        }
      }
    }

    loadTripAndPlan();

    return () => {
      isMounted = false;
    };
  }, [tripId, onLocationsChange]);

  const selectedLocation =
    locations.find((location) => location.id === selectedId) ?? null;

  // Keep the route strip's ends in step with its size, and the selected stop scrolled into view on it.
  useEffect(() => {
    updateCrumbEdges();
    window.addEventListener("resize", updateCrumbEdges);
    return () => window.removeEventListener("resize", updateCrumbEdges);
  }, [locations, updateCrumbEdges]);
  useEffect(() => {
    if (!selectedId) return;
    const stop = crumbRef.current?.querySelector<HTMLElement>(`[data-crumb-id="${CSS.escape(selectedId)}"]`);
    stop?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
  }, [selectedId]);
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
  const handleBack = onBack ?? (() => router.push("/"));

  const handleShare =
    onShare ??
    (() => {
      if (typeof window !== "undefined" && navigator.clipboard) {
        navigator.clipboard.writeText(window.location.href);
        setNotice("Trip link copied to clipboard!");
        window.setTimeout(() => setNotice(""), 2800);
      }
    });

  const handleViewCalendar =
    onViewCalendar ??
    (() => {
      // The calendar reads the saved plan: store the latest edit first so it shows there.
      void flushPlanSave().finally(() => {
        router.push(tripId ? `/calendar?id=${encodeURIComponent(tripId)}` : "/calendar");
      });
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

  function flash(message: string, ms = 2800) {
    setNotice(message);
    window.setTimeout(() => setNotice(""), ms);
  }

  /** Save one version of the plan, one save at a time so they land in order. */
  function runPlanSave(days: PlanDayEdit[]): Promise<void> {
    if (!tripId) return saveChain.current;
    saveChain.current = saveChain.current.then(async () => {
      setCurrentSaveStatus("Saving…");
      try {
        const token = (await firebaseUser?.getIdToken()) ?? undefined;
        const saved = await savePlanDays(tripId, days, token);
        // A meal moved to another time of day costs what that meal costs: take the server's new estimate.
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
        flash(
          err instanceof ApiError ? err.message : "Couldn't save your changes. Check your connection and try again.",
          5000
        );
      }
    });
    return saveChain.current;
  }

  /** Save the edited plan a moment after the last change (the change shows at once; it's stored well within half
   * a second of the last edit), so a quick run of edits is one save. */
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
  function commitEdit(next: TripLocation[], message: string, overran = false) {
    setLocations(next);
    onLocationsChange?.(next);
    flash(overran ? `${message} The day now runs until midnight, so check its later times.` : message, overran ? 5000 : 2800);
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
    if (isPlanned(locations, suggestion)) {
      flash(`${suggestion.name} is already in your itinerary.`);
      return;
    }
    const result = insertVisit(locations, editDays, dayNumber, index, visitFromSuggestion(suggestion));
    setInsertAt(null);
    setSuggestions((current) => current.filter((s) => s.id !== suggestion.id));
    commitEdit(result.locations, `Added ${suggestion.name} to Day ${dayNumber}.`, result.overran);
    onAddSuggestedStop?.(suggestion);
  }

  function moveTo(id: string, dayNumber: number, index: number) {
    const visit = locations.find((loc) => loc.id === id);
    if (!visit) return;
    const result = insertVisit(locations, editDays, dayNumber, index, visit);
    commitEdit(result.locations, `Moved ${visit.name} to Day ${dayNumber}.`, result.overran);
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
    if (location.mustVisit) {
      flash(`${location.name} is a must-visit place. Remove it from your must-visit places to take it out.`, 4000);
      return;
    }
    if (selectedId === location.id) {
      setSelectedId(null);
      setShowDetails(false);
    }
    offerAgain(location);
    commitEdit(removeVisit(locations, location.id), `Removed ${location.name} from Day ${location.dayNumber ?? 1}.`);
  }

  function saveTimes(id: string, start: string, end: string) {
    const visit = locations.find((loc) => loc.id === id);
    setEditingTimeId(null);
    if (!visit) return;
    const result = retimeVisit(locations, editDays, id, start, end);
    commitEdit(result.locations, `Updated the time for ${visit.name}.`, result.overran);
  }

  /** Where a dragged visit would land: its position among the day's other visits. */
  function landingIndex(dayVisits: TripLocation[], slot: number): number {
    const draggedId = dragging?.kind === "visit" ? dragging.id : null;
    return dayVisits.slice(0, slot).filter((loc) => loc.id !== draggedId).length;
  }

  function dragOverSlot(event: DragEvent, dayNumber: number, index: number) {
    if (!dragging || !canEditPlan) return;
    event.preventDefault();
    event.stopPropagation(); // the innermost slot or card decides where it lands
    event.dataTransfer.dropEffect = dragging.kind === "visit" ? "move" : "copy";
    if (dropAt?.dayNumber !== dayNumber || dropAt.index !== index) setDropAt({ dayNumber, index });
  }

  function dropOnSlot(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation(); // once, not again for each element it bubbles through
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

  const handleAddStop =
    onAddStop ??
    (() => {
      const last = editDays[editDays.length - 1];
      if (!last) {
        flash("Generate a plan first, then add places to it.");
        return;
      }
      setShowDetails(false);
      setSelectedId(null);
      setInsertAt({ dayNumber: last.dayNumber, index: visitsOn(locations, last.dayNumber).length });
    });

  const handleEditLocation = onEditLocation ?? ((location: TripLocation) => setEditingTimeId(location.id));

  async function selectLocation(location: TripLocation) {
    setSelectedId(location.id);
    setShowDetails(true);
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
    setSwappingId(suggestion.id);
    try {
      const apiLocation = await onSwapLocation?.(selectedLocation, suggestion);
      const nextLocations = replaceVisit(locations, selectedLocation.id, apiLocation ?? visitFromSuggestion(suggestion));
      offerAgain(selectedLocation);
      setSelectedId(null);
      setShowDetails(false);
      commitEdit(nextLocations, `${suggestion.name} replaced ${selectedLocation.name}.`);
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

  // Suggested stops matching the panel's search, by name, kind, area or description; accents don't matter.
  const foldText = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const shownStops = React.useMemo(() => {
    const words = foldText(stopQuery).split(/\s+/).filter(Boolean);
    if (words.length === 0) return additionalStops;
    return additionalStops.filter((stop) => {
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
  }, [additionalStops, stopQuery]);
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

  return (
    <div className="h-screen min-h-screen bg-ground font-body text-ink flex flex-col overflow-hidden">
      {/* Top Navigation Header */}
      <header className="h-16 shrink-0 border-b border-border bg-panel flex items-center px-4 md:px-6 gap-4 z-20">
        <button
          onClick={handleBack}
          className="flex items-center gap-2 text-sm text-muted hover:text-ink transition-colors cursor-pointer bg-transparent border-0 p-0"
          aria-label="Back to home"
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <path d="M13 8H3M7 4 3 8l4 4" />
          </svg>
          <span className="hidden sm:inline">Back</span>
        </button>

        <div className="h-5 w-px bg-border" />

        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded bg-amber flex items-center justify-center shrink-0 text-white">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="6" r="3" fill="currentColor" />
              <path d="M8 9C5 12 3 14 3 14l5-3 5 3s-2-2-5-5Z" fill="currentColor" />
            </svg>
          </div>
          <div className="min-w-0">
            <p className="font-display font-semibold leading-none truncate">
              {currentTripTitle || "Waypoint"}
            </p>
            <p className="text-xs text-muted mt-1 truncate">Trip planning workspace</p>
          </div>
        </div>

        <div className="ml-auto hidden md:flex items-center gap-2 text-xs text-muted">
          {!activeLoading && (
            <span className="rounded-full bg-surface px-3 py-1.5 font-medium">
              {locations.length} {locations.length === 1 ? "stop" : "stops"}
            </span>
          )}
          {currentSaveStatus && (
            <span className="rounded-full bg-amber/10 text-amber font-medium px-3 py-1.5">
              {currentSaveStatus}
            </span>
          )}
        </div>

        <button
          onClick={handleShare}
          className="ml-auto md:ml-2 rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
        >
          Share
        </button>
        <UserMenu usernameClassName="hidden sm:inline text-xs text-muted" buttonClassName="rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer" />
      </header>

      {/* Main Workspace */}
      <main className="flex-1 min-h-0 flex flex-col lg:flex-row">
        {/* Left Stops & Suggestions Sidebar */}
        <aside className="order-2 lg:order-1 w-full lg:w-96 h-1/2 lg:h-full shrink-0 bg-panel border-t lg:border-t-0 lg:border-r border-border flex flex-col z-10">
          <div className="px-5 pt-5 border-b border-border shrink-0">
            <div className="flex items-start justify-between gap-4 mb-4">
              <div className="min-w-0">
                <p className="text-xs uppercase tracking-widest text-amber font-semibold mb-1">
                  Planning Workspace
                </p>
                <h1 className="font-display text-2xl font-bold leading-tight truncate">
                  {showDetails && selectedLocation
                    ? selectedLocation.name
                    : "Shape your route"}
                </h1>
                <p className="text-sm text-muted mt-1">
                  {showDetails
                    ? "Stop details and alternative swap recommendations."
                    : "Select a stop to view details or swap alternatives."}
                </p>
              </div>
            </div>

            {showDetails && (
              <button
                onClick={() => setShowDetails(false)}
                className="mb-4 flex items-center gap-2 text-xs font-semibold text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer transition-colors"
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
            )}
          </div>

          {notice && (
            <div
              className="mx-5 mt-4 rounded border border-amber/30 bg-amber/10 px-3 py-2 text-sm text-amber font-medium"
              role="status"
            >
              {notice}
            </div>
          )}

          <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto px-5 py-4">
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

                {planBudget && (
                  <BudgetTracker
                    summary={planBudget}
                    visits={locations}
                    onChangeBudget={canEditMustVisit ? handleBudgetChange : undefined}
                    hasEdits={editedByHand}
                  />
                )}

                <div className="flex items-center justify-between mb-1">
                  <p className="text-xs text-muted">
                    {locations.length
                      ? canEditPlan
                        ? "Select a stop for details and swaps. Drag stops to reorder them, or hover between two to add one."
                        : "Select a stop tile to view details and alternatives."
                      : "No stops have been added yet."}
                  </p>
                  {canEditPlan && (
                    <button
                      onClick={handleAddStop}
                      className="text-xs font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline shrink-0"
                    >
                      + Add a place
                    </button>
                  )}
                </div>

                {locations.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border p-8 text-center bg-surface/30 my-4">
                    <p className="text-sm font-semibold text-ink">No itinerary stops yet</p>
                    <p className="text-xs text-muted mt-1 max-w-xs mx-auto">
                      Use &quot;+ Add stop&quot; above to create custom stops, or build a trip from the create page.
                    </p>
                  </div>
                ) : (
                  dayGroups.map((dayGroup) => (
                    <section
                      key={`day-${dayGroup.dayNumber}`}
                      id={`plan-day-${dayGroup.dayNumber}`}
                      className="space-y-3 scroll-mt-4"
                    >
                    {/* Day header: solid and full-width, so stops scroll cleanly under it instead of showing
                        through; the place name gets its own line so it's never cut off. */}
                    <header
                      // Dropping on a day's header puts the stop first in that day.
                      onDragOver={(event) => dragOverSlot(event, dayGroup.dayNumber, 0)}
                      onDrop={dropOnSlot}
                      className={`sticky -top-4 z-10 -mx-5 px-5 pt-3 pb-2.5 bg-panel border-b transition-colors ${
                        dragging && dropAt?.dayNumber === dayGroup.dayNumber && dropAt.index === 0
                          ? "border-amber"
                          : "border-border"
                      }`}
                    >
                      <div className="flex items-baseline justify-between gap-3">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-amber">
                          Day {dayGroup.dayNumber}
                          {dayGroup.dayDate && (
                            <span className="ml-1.5 normal-case tracking-normal font-medium text-muted">
                              {dayGroup.dayDate}
                            </span>
                          )}
                        </p>
                        <span className="text-[11px] text-muted shrink-0">
                          {dayGroup.totalStops} {dayGroup.totalStops === 1 ? "stop" : "stops"}
                        </span>
                      </div>
                      <h2 className="font-display text-base font-bold text-ink leading-snug mt-0.5">
                        {dayPlaceName(dayGroup.dayTitle, dayGroup.dayNumber)}
                      </h2>
                      {dayGroup.dayWeather && (
                        <DayWeatherTile weather={dayGroup.dayWeather} variant="inline" className="mt-1" />
                      )}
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
                              dragOverSlot(event, dayGroup.dayNumber, landingIndex(dayGroup.locations, position + (after ? 1 : 0)));
                            }}
                            onDrop={dropOnSlot}
                            className={`group rounded-xl border bg-panel hover:border-amber/60 overflow-hidden cursor-pointer transition-all shadow-sm p-3.5 flex flex-col gap-2.5 ${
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
                                    onClick={() => removeFromPlan(location)}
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
                              {/* Bottom-left picture: a photo of this place, or a map of the spot */}
                              <PlaceImage
                                name={location.name}
                                lat={getNormalizedCoords(location)?.lat}
                                lng={getNormalizedCoords(location)?.lng}
                                imageUrl={location.imageUrl}
                                stored={location}
                                className="w-28 h-24 shrink-0 rounded-lg border border-border/50"
                                imgClassName="transition-transform duration-300 group-hover:scale-105"
                              />

                              {/* Right of picture: metadata and badges */}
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

                                {/* Prominently show Time Window and Type Badges */}
                                <div className="mt-auto pt-2 flex items-center gap-2 flex-wrap">
                                  {editingTimeId === location.id ? (
                                    <TimeRangeEditor
                                      start={location.startTime?.slice(0, 5) || "09:00"}
                                      end={
                                        location.endTime?.slice(0, 5) ||
                                        `${String(Math.min(23, Math.floor((toMinutes(location.startTime) ?? 540) / 60) + 1)).padStart(2, "0")}:00`
                                      }
                                      onSave={(start, end) => saveTimes(location.id, start, end)}
                                      onCancel={() => setEditingTimeId(null)}
                                    />
                                  ) : displayTimeWindow && (
                                    <button
                                      type="button"
                                      disabled={!canEditPlan}
                                      onClick={(event) => {
                                        event.stopPropagation();
                                        setEditingTimeId(location.id);
                                      }}
                                      title={canEditPlan ? "Change the time" : undefined}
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
                                  {location.type && (
                                    <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-muted font-medium border border-border/40">
                                      {location.type}
                                    </span>
                                  )}
                                  <CostBadge visit={location} />
                                  {location.weather && (
                                    <ActivityWeatherTile weather={location.weather} variant="pill" />
                                  )}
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
                )))}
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

                      <button
                        onClick={() => handleEditLocation(selectedLocation)}
                        hidden={!canEditPlan}
                        className="text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer shrink-0"
                        aria-label={`Change the time of ${selectedLocation.name}`}
                        title="Change the time"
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

                    {(selectedLocation.nights != null ||
                      selectedLocation.type ||
                      selectedLocation.status ||
                      selectedLocation.timeWindow ||
                      selectedLocation.startTime ||
                      selectedLocation.dayNumber != null) && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4 pt-3 border-t border-border">
                        {selectedLocation.dayNumber != null && (
                          <div>
                            <p className="text-xs text-muted">Day</p>
                            <p className="text-xs font-semibold mt-0.5">
                              Day {selectedLocation.dayNumber}
                            </p>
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
                                onClick={() => setEditingTimeId(selectedLocation.id)}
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
                          onSave={(start, end) => saveTimes(selectedLocation.id, start, end)}
                          onCancel={() => setEditingTimeId(null)}
                        />
                      </div>
                    )}

                    <div className="mt-4 pt-3 border-t border-border">
                      <PlaceFacts
                        reasons={selectedLocation.reasons}
                        about={selectedLocation.about}
                        address={selectedLocation.address}
                        openingHours={selectedLocation.openingHours}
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
                          <div className="flex items-center gap-1.5 mt-2" role="group" aria-label={`Add ${suggestion.name} as well`}>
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

        {/* Right Map Canvas Area */}
        <section
          className="order-1 lg:order-2 flex-1 min-h-0 relative bg-surface overflow-hidden"
          aria-label="Trip route map"
        >
          {renderMap ? (
            renderMap({ locations, selectedLocation, onSelectLocation: selectLocation })
          ) : activeLoading ? (
            <div className="w-full h-full flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none">
              <div className="w-8 h-8 rounded-full border-2 border-amber border-t-transparent animate-spin mb-3 shadow-xs" />
              <p className="text-sm font-semibold text-ink">Loading trip itinerary & route...</p>
              <p className="text-xs text-muted mt-1 max-w-xs">
                Preparing locations and calculating routes before initializing the map.
              </p>
            </div>
          ) : locations.length === 0 && !loadedTrip?.startingCity && !loadedTrip?.primaryDestination ? (
            <div className="w-full h-full flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none">
              <div className="w-12 h-12 rounded-full bg-border/40 flex items-center justify-center mb-3 text-muted">
                <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" />
                </svg>
              </div>
              <p className="text-sm font-semibold text-ink">No map data available</p>
              <p className="text-xs text-muted mt-1 max-w-xs">
                Add stops to your itinerary to view route points and attractions on the map.
              </p>
            </div>
          ) : (
            <TripMap
              locations={locations}
              selectedLocation={selectedLocation}
              onSelectLocation={selectLocation}
              tripId={tripId ?? undefined}
              routePoints={routeData?.points}
              routeDistance={routeData?.distanceText}
              routeDuration={routeData?.durationText}
              tripType={tripType}
              startCityName={loadedTrip?.startingCity}
              destinationCityName={loadedTrip?.primaryDestination}
              preferredAirline={loadedTrip?.preferences?.preferredAirline}
            />
          )}

          {/* Right-Side Collapsible Additional Suggested Stops Tile */}
          {additionalStops.length > 0 && (
            // Left of the map's control column (fullscreen, zoom) on the right edge, and above the route strip:
            // the open panel can grow down to it, never over it. Clicks on the empty space reach the map.
            <div className="absolute top-4 right-14 bottom-36 z-20 flex flex-col items-end pointer-events-none [&>*]:pointer-events-auto">
            {isAddStopsOpen ? (
              <div className="w-80 sm:w-96 rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col max-h-full transition-all animate-in fade-in zoom-in-95 duration-150">
                {/* Tile Header */}
                <div className="p-3.5 border-b border-border flex items-center justify-between bg-surface/50">
                  <div className="min-w-0 pr-2">
                    <div className="flex items-center gap-1.5">
                      <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                      <h3 className="font-display text-sm font-bold text-ink truncate">
                        Suggested Stops
                      </h3>
                      <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                        {additionalStops.length}
                      </span>
                    </div>
                    <p className="text-[11px] text-muted truncate mt-0.5">
                      Extra locations to add to your route
                    </p>
                  </div>

                  <button
                    onClick={() => setIsAddStopsOpen(false)}
                    className="text-muted hover:text-ink p-1.5 rounded-lg hover:bg-surface transition-colors cursor-pointer shrink-0"
                    aria-label="Collapse suggested stops menu"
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
                          {viewingStop.travelTime && <span className="text-muted">{viewingStop.travelTime}</span>}
                          <CostBadge visit={viewingStop} />
                          {viewingStop.rating != null && (
                            <span className="text-amber font-semibold">★ {viewingStop.rating.toFixed(1)}</span>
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
                          about={viewingStop.about}
                          address={viewingStop.address || viewingStop.formattedAddress}
                          openingHours={viewingStop.openingHours}
                          phone={viewingStop.phone}
                          website={viewingStop.website}
                          wikipediaUrl={viewingStop.wikipediaUrl}
                        />
                      </div>
                    </div>
                  </div>
                ) : (
                  <>
                    {/* Search the suggestions */}
                    <div className="px-3 pt-3">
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
                          placeholder="Search suggestions (museum, tapas, Gothic…)"
                          aria-label="Search suggested stops"
                          className="w-full rounded-lg border border-border bg-surface pl-8 pr-2.5 py-1.5 text-xs text-ink focus:outline-none focus:border-amber"
                        />
                      </div>
                      {stopQuery.trim() && (
                        <p className="text-[11px] text-muted mt-1.5">
                          {shownStops.length} of {additionalStops.length} match
                        </p>
                      )}
                    </div>

                    {/* Suggested Stops List (scrollable) */}
                    <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0">
                      {shownStops.length === 0 && (
                        <div className="text-xs text-muted text-center py-6 space-y-2">
                          <p>No suggestions match &quot;{stopQuery.trim()}&quot;.</p>
                          {mustVisitContext && canEditMustVisit && (
                            <button
                              type="button"
                              onClick={() => {
                                setMustVisitQuery(stopQuery.trim());
                                setIsMustVisitOpen(true);
                                setShowDetails(false);
                                listRef.current?.scrollTo({ top: 0, behavior: "smooth" });
                              }}
                              className="font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline"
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
                            // Drag one into the itinerary on the left to drop it exactly where it should go.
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

                                  {renderStopAddButton(suggestion)}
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
            ) : (
              /* Collapsed Pill Button */
              <button
                onClick={() => setIsAddStopsOpen(true)}
                className="flex items-center gap-2 rounded-xl border border-border bg-panel/95 backdrop-blur px-3.5 py-2 text-xs font-semibold text-ink shadow-md hover:border-amber/70 hover:bg-panel transition-all cursor-pointer group"
                aria-label="Expand suggested stops menu"
              >
                <span className="w-2 h-2 rounded-full bg-amber group-hover:scale-125 transition-transform" />
                <span>Suggested Stops</span>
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
          )}

          {/* Bottom Floating Route Breadcrumb */}
          {!!locations.length && (
            // Above the map's logo, attribution and scale bar along the bottom edge.
            <div className="absolute bottom-16 left-4 right-4 z-20 flex justify-center pointer-events-none">
              <div className="max-w-full rounded-xl border border-border bg-panel/95 shadow-md backdrop-blur py-1.5 pointer-events-auto">
                {/* Scrolls sideways without a scrollbar over the stops: by trackpad, touch or the mouse wheel, with
                    the edges fading out while there's more that way. */}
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
                  {locations.map((location, index) => (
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
                          {index + 1}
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
                  ))}
                </div>
                </div>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

export default function TripPlanningPage() {
  return (
    <Suspense
      fallback={
        <div className="h-screen w-screen flex flex-col items-center justify-center bg-ground text-ink">
          <div className="w-8 h-8 border-4 border-amber border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-sm font-semibold text-muted">Loading your itinerary workspace...</p>
        </div>
      }
    >
      <TripPlanningContent />
    </Suspense>
  );
}
