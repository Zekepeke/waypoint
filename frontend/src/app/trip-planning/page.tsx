"use client";

import React, { useState, useEffect, Suspense, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import TripMap from "@/components/TripMap";
import {
  ApiError,
  getTrip,
  getTripPlan,
  generateTripPlan,
  getTripRoute,
  toStoredMustVisit,
  updateTripMustVisit,
  type MustVisitPlace,
  type MustVisitTripContext,
  type TripRouteResult,
  type TripResponse,
  type TripType,
  type PlanDayWeather,
  type PlanActivityWeather,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import { adaptPlanToTripLocations, buildRecommenderStops, rankSwapSuggestions } from "@/lib/tripAdapter";
import { MustVisitPicker } from "@/components/MustVisitPicker";
import { useAuth } from "@/context/AuthContext";
import { DayWeatherTile, ActivityWeatherTile } from "@/components/WeatherTile";
import PlaceImage from "@/components/PlaceImage";
import PlaceFacts from "@/components/PlaceFacts";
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
  const [routeData, setRouteData] = useState<TripRouteResult | null>(null);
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
      detourKm: loadedTrip.tripType === "road_trip" ? loadedTrip.preferences?.detourKm : undefined,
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
      setLocations(adapted.locations);
      onLocationsChange?.(adapted.locations);
      setAdditionalStops(adapted.additionalStops);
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
      if (tripId) {
        router.push(`/calendar?id=${encodeURIComponent(tripId)}`);
      } else {
        router.push("/calendar");
      }
    });

  const dayGroups = React.useMemo(() => groupLocationsByDayAndTime(locations), [locations]);

  const handleAddStop =
    onAddStop ??
    (() => {
      const newStopNumber = locations.length + 1;
      const lastStop = locations[locations.length - 1];
      const nextDay = lastStop?.dayNumber ? lastStop.dayNumber + 1 : 1;
      const newStop: TripLocation = {
        id: `stop-${Date.now()}`,
        name: `Stop ${newStopNumber}`,
        description: "New stop added. Search for a verified attraction or city to select it.",
        nights: 1,
        type: "Stopover",
        status: "Planning",
        dayNumber: nextDay,
        dayTitle: `Day ${nextDay} · New Stop`,
        timeWindow: "09:00 AM – 12:00 PM",
        timeSlot: "Morning Stop",
        suggestions: [],
      };
      const next = [...locations, newStop];
      setLocations(next);
      onLocationsChange?.(next);
      selectLocation(newStop);
      setNotice(`Added Stop ${newStopNumber} to your route.`);
      window.setTimeout(() => setNotice(""), 2800);
    });

  const handleEditLocation =
    onEditLocation ??
    ((location: TripLocation) => {
      setNotice(`Editing details for ${location.name} (API modal coming soon)`);
      window.setTimeout(() => setNotice(""), 2800);
    });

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
      const replacement: TripLocation = apiLocation ?? {
        id: suggestion.id,
        placeId: suggestion.placeId || suggestion.place_id,
        place_id: suggestion.place_id || suggestion.placeId,
        name: suggestion.name,
        formattedAddress: suggestion.formattedAddress || suggestion.formatted_address,
        formatted_address: suggestion.formatted_address || suggestion.formattedAddress,
        latitude: suggestion.latitude,
        longitude: suggestion.longitude,
        geometry:
          suggestion.geometry ??
          (suggestion.latitude != null && suggestion.longitude != null
            ? { location: { lat: suggestion.latitude, lng: suggestion.longitude } }
            : null),
        imageUrl: suggestion.imageUrl,
        description: suggestion.description,
        nights: selectedLocation.nights,
        type: suggestion.category
          ? suggestion.category.charAt(0).toUpperCase() + suggestion.category.slice(1).replace(/_/g, " ")
          : selectedLocation.type,
        types: suggestion.types ?? selectedLocation.types,
        status: selectedLocation.status,
        rating: suggestion.rating,
        userRatingsTotal: suggestion.userRatingsTotal,
        dayNumber: selectedLocation.dayNumber,
        dayTitle: selectedLocation.dayTitle,
        dayDate: selectedLocation.dayDate,
        startTime: suggestion.startTime ?? selectedLocation.startTime,
        endTime: suggestion.endTime ?? selectedLocation.endTime,
        timeWindow: suggestion.timeWindow ?? selectedLocation.timeWindow,
        timeSlot: suggestion.timeSlot ?? selectedLocation.timeSlot,
        suggestions: [],
        category: suggestion.category,
        isMeal: suggestion.isMeal,
        score: suggestion.score,
        reasons: suggestion.reasons,
        summary: suggestion.summary,
        about: suggestion.about,
        address: suggestion.address,
        website: suggestion.website,
        phone: suggestion.phone,
        openingHours: suggestion.openingHours,
        wikipediaUrl: suggestion.wikipediaUrl,
      };
      const nextLocations = locations.map((location) =>
        location.id === selectedLocation.id ? replacement : location
      );
      setLocations(nextLocations);
      onLocationsChange?.(nextLocations);
      setSelectedId(null);
      setShowDetails(false);
      setNotice(`${replacement.name} replaced your selected stop.`);
      window.setTimeout(() => setNotice(""), 2800);
    } catch {
      setSuggestionsError("This stop could not be replaced. Please try again.");
    } finally {
      setSwappingId(null);
    }
  }

  function handleAddSuggestedStop(suggestion: SwapSuggestion) {
    // Prevent duplicate stops
    const alreadyAdded = locations.some(
      (loc) =>
        (loc.placeId && loc.placeId === suggestion.placeId) ||
        loc.name.toLowerCase() === suggestion.name.toLowerCase()
    );
    if (alreadyAdded) {
      setNotice(`${suggestion.name} is already in your itinerary.`);
      window.setTimeout(() => setNotice(""), 2800);
      return;
    }

    const lastStop = locations[locations.length - 1];
    const newDay = lastStop?.dayNumber ? lastStop.dayNumber : 1;
    const newStop: TripLocation = {
      id: `stop-add-${Date.now()}`,
      placeId: suggestion.placeId || suggestion.place_id,
      place_id: suggestion.place_id || suggestion.placeId,
      name: suggestion.name,
      formattedAddress: suggestion.formattedAddress || suggestion.formatted_address,
      formatted_address: suggestion.formatted_address || suggestion.formattedAddress,
      latitude: suggestion.latitude,
      longitude: suggestion.longitude,
      geometry:
        suggestion.geometry ??
        (suggestion.latitude != null && suggestion.longitude != null
          ? { location: { lat: suggestion.latitude, lng: suggestion.longitude } }
          : null),
      imageUrl: suggestion.imageUrl,
      description: suggestion.description,
      nights: 1,
      type: suggestion.matchLabel || "Attraction",
      types: suggestion.types,
      status: "Planning",
      rating: suggestion.rating,
      userRatingsTotal: suggestion.userRatingsTotal,
      dayNumber: newDay,
      dayTitle: lastStop?.dayTitle || `Day ${newDay}`,
      dayDate: lastStop?.dayDate,
      timeWindow: suggestion.timeWindow || "+1h 30m visit",
      timeSlot: suggestion.timeSlot || suggestion.matchLabel || "Suggested Detour",
      suggestions: [],
      category: suggestion.category,
      isMeal: suggestion.isMeal,
      score: suggestion.score,
      reasons: suggestion.reasons,
      summary: suggestion.summary,
      about: suggestion.about,
      address: suggestion.address,
      website: suggestion.website,
      phone: suggestion.phone,
      openingHours: suggestion.openingHours,
      wikipediaUrl: suggestion.wikipediaUrl,
    };

    const nextLocations = [...locations, newStop];
    setLocations(nextLocations);
    onLocationsChange?.(nextLocations);
    onAddSuggestedStop?.(suggestion);
    setNotice(`Added ${suggestion.name} as Stop ${nextLocations.length}.`);
    window.setTimeout(() => setNotice(""), 2800);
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

          <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4">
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

                <div className="flex items-center justify-between mb-1">
                  <p className="text-xs text-muted">
                    {locations.length
                      ? "Select a stop tile to view details and alternatives."
                      : "No stops have been added yet."}
                  </p>
                  <button
                    onClick={handleAddStop}
                    className="text-xs font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline"
                  >
                    + Add stop
                  </button>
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
                    <section key={`day-${dayGroup.dayNumber}`} className="space-y-3">
                    {/* Day header: solid and full-width, so stops scroll cleanly under it instead of showing
                        through; the place name gets its own line so it's never cut off. */}
                    <header className="sticky -top-4 z-10 -mx-5 px-5 pt-3 pb-2.5 bg-panel border-b border-border">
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

                    {/* Activity tiles for this day (no time headers, title across top, picture bottom-left) */}
                    <div className="space-y-3">
                      {dayGroup.locations.map((location) => {
                        const stopIndex = locations.findIndex((loc) => loc.id === location.id);
                        const displayTimeWindow =
                          location.timeWindow ||
                          formatTimeWindow(location.startTime, location.endTime) ||
                          (location.status && location.status.includes(":") ? location.status : null);
                        const displayAddress = formatShortAddress(
                          location.formattedAddress || location.formatted_address,
                          location.name
                        );

                        return (
                          <article
                            key={location.id}
                            onClick={() => selectLocation(location)}
                            className="group rounded-xl border border-border bg-panel hover:border-amber/60 overflow-hidden cursor-pointer transition-all shadow-sm p-3.5 flex flex-col gap-2.5"
                          >
                            {/* Header: stop number, the full name (up to two lines), and edit */}
                            <div className="flex items-start justify-between gap-2.5">
                              <div className="flex items-start gap-2 min-w-0 flex-1">
                                <span className="w-6 h-6 rounded-full bg-surface text-ink flex items-center justify-center text-xs font-bold shrink-0 border border-border/80">
                                  {stopIndex + 1}
                                </span>
                                <h3 className="font-display font-semibold text-sm text-ink leading-snug line-clamp-2 pt-0.5 group-hover:text-amber transition-colors">
                                  {location.name}
                                </h3>
                              </div>

                              <button
                                onClick={(event) => {
                                  event.stopPropagation();
                                  handleEditLocation(location);
                                }}
                                className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer shrink-0 rounded hover:bg-surface transition-colors"
                                aria-label={`Edit ${location.name}`}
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

                            {/* Below header: Picture on the bottom left, details on the right */}
                            <div className="flex items-stretch gap-3 min-h-[92px]">
                              {/* Bottom-left picture: a photo of this place, or a map of the spot */}
                              <PlaceImage
                                name={location.name}
                                lat={getNormalizedCoords(location)?.lat}
                                lng={getNormalizedCoords(location)?.lng}
                                imageUrl={location.imageUrl}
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
                                  {displayTimeWindow && (
                                    <span className="inline-flex items-center gap-1 rounded-md bg-amber/10 px-2 py-0.5 text-[11px] font-semibold text-amber border border-amber/20">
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
                                    </span>
                                  )}
                                  {location.type && (
                                    <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-muted font-medium border border-border/40">
                                      {location.type}
                                    </span>
                                  )}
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
                        );
                      })}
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
                      </div>

                      <button
                        onClick={() => handleEditLocation(selectedLocation)}
                        className="text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer shrink-0"
                        aria-label={`Edit ${selectedLocation.name}`}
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

                          <button
                            disabled={swappingId != null || Boolean(selectedLocation?.mustVisit)}
                            title={
                              selectedLocation?.mustVisit
                                ? "This is a must-visit. Remove it from your must-visit places to swap it."
                                : undefined
                            }
                            onClick={() => replaceLocation(suggestion)}
                            className="rounded-lg bg-amber/10 px-2.5 py-1 text-xs font-semibold text-amber border-0 cursor-pointer hover:bg-amber hover:text-white transition-colors shrink-0 disabled:opacity-50"
                          >
                            {swappingId === suggestion.id ? "Swapping…" : "Swap"}
                          </button>
                        </div>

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
              <p className="text-xs text-muted mt-0.5">{saveStatus}</p>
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
            <div className="absolute top-4 right-4 z-20 flex flex-col items-end">
            {isAddStopsOpen ? (
              <div className="w-80 sm:w-96 rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col max-h-[calc(100vh-170px)] transition-all animate-in fade-in zoom-in-95 duration-150">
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

                {/* Suggested Stops List (max 4 showing, scrollable for extra) */}
                <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0">
                  {additionalStops.map((suggestion) => {
                    const isAdded = locations.some(
                      (loc) =>
                        (loc.placeId && loc.placeId === suggestion.placeId) ||
                        loc.name.toLowerCase() === suggestion.name.toLowerCase()
                    );

                    return (
                      <article
                        key={suggestion.id}
                        className="group flex h-[108px] shrink-0 rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
                      >
                        <PlaceImage
                          name={suggestion.name}
                          lat={getNormalizedCoords(suggestion)?.lat}
                          lng={getNormalizedCoords(suggestion)?.lng}
                          imageUrl={suggestion.imageUrl}
                          className="w-24 h-full shrink-0"
                          imgClassName="transition-transform duration-300 group-hover:scale-105"
                          showCredit={false}
                        />

                        <div className="min-w-0 flex-1 p-2.5 flex flex-col justify-between overflow-hidden">
                          <div>
                            <div className="flex items-center justify-between gap-1.5">
                              <h4 className="font-display text-xs font-semibold leading-tight truncate">
                                {suggestion.name}
                              </h4>

                              <button
                                disabled={isAdded}
                                onClick={() => handleAddSuggestedStop(suggestion)}
                                className={`rounded-lg px-2.5 py-0.5 text-[11px] font-semibold transition-colors shrink-0 ${
                                  isAdded
                                    ? "bg-emerald-500/10 text-emerald-600 border border-emerald-500/30 cursor-default"
                                    : "bg-amber/10 text-amber hover:bg-amber hover:text-white border-0 cursor-pointer"
                                }`}
                              >
                                {isAdded ? "✓ Added" : "+ Add"}
                              </button>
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
                              {suggestion.rating != null && (
                                <span className="text-amber font-semibold flex items-center gap-0.5 shrink-0 ml-auto">
                                  ★ {suggestion.rating.toFixed(1)}
                                </span>
                              )}
                            </div>

                            {suggestion.formattedAddress && (
                              <p className="text-[10px] text-muted truncate mt-0.5">
                                {suggestion.formattedAddress}
                              </p>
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
            <div className="absolute bottom-4 left-4 right-4 flex justify-center pointer-events-none">
              <div className="max-w-full overflow-x-auto rounded-xl border border-border bg-panel/95 shadow-md backdrop-blur px-3 py-1.5 pointer-events-auto">
                <div className="flex items-center min-w-max gap-1">
                  {locations.map((location, index) => (
                    <React.Fragment key={location.id}>
                      {index > 0 && <div className="w-4 md:w-6 h-px bg-amber/50" />}
                      <button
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
