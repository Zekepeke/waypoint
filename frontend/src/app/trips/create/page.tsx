"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import {
  ApiError,
  createTrip,
  deleteTrip,
  generateAndGetPlan,
  getTrip,
  getTripRoute,
  toStoredMustVisit,
  updateTripBudget,
  updateTripDates,
  updateTripMustVisit,
  updateTripName,
  updateTripPreferences,
  validateMustVisitPlaces,
  validateRoadTripRoute,
  type LocationOptionItem,
  type MustVisitPlace,
  type MustVisitTripContext,
  type TripCreatePayload,
  type TripResponse,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import {
  LocationPicker,
  LocationMultiPicker,
  type VerifiedPlace,
} from "@/components/LocationPicker";
import { MustVisitPicker } from "@/components/MustVisitPicker";
import { saveSharedTripWorkspace, workspaceFromPlan } from "@/lib/tripPlanCache";
import TripCreationProgress, { type CreationStage } from "@/components/TripCreationProgress";
import { OFF_PATH_LIMITS, buildRecommenderStops, clampOffPathKm, convertDetourToKm } from "@/lib/tripAdapter";
import OffPathDistanceField from "@/components/OffPathDistanceField";
import {
  persistTripDatesToStorage,
  readPersistedTripDates,
} from "@/components/planning/TripDateRangePicker";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

interface FieldErrors {
  name?: string;
  primaryDestination?: string;
  startingCity?: string;
  endingCity?: string;
  stopsAlongWay?: string;
  departureDate?: string;
  returnDate?: string;
  budget?: string;
  detourKm?: string;
  maxOffPathMiles?: string;
  mustVisit?: string;
  general?: string;
}

type TripType = "destination" | "road_trip";
type Pacing = "relaxed" | "moderate" | "packed";

const ACCOMMODATION_OPTIONS = [
  "Hotel",
  "Boutique Inn",
  "Hostel",
  "Vacation Rental",
  "Camping",
  "Glamping",
  "Resort",
  "Bed & Breakfast",
];

/** An excluded location as saved in a profile, which older saves keyed as `place_id` or `id`. */
type SavedExcludedLocation = Partial<LocationOptionItem> & { place_id?: string; id?: string; lat?: number; lon?: number };

function normalizeExcludedLocations(raw: readonly SavedExcludedLocation[]): VerifiedPlace[] {
  return raw
    .map((loc) => ({
      placeId: loc.placeId || loc.place_id || loc.id || "",
      name: loc.name || "",
      description: loc.description || loc.name || "",
      types: loc.types || [],
      lat: loc.lat,
      lon: loc.lon,
    }))
    .filter((loc) => loc.placeId && loc.name);
}

export interface StyleOptionItem {
  value: string;
  label: string;
  description: string;
  category: string;
}

export const AVAILABLE_STYLES: StyleOptionItem[] = [
  {
    value: "sightseeing",
    label: "Sightseeing",
    description: "Historic landmarks, scenic viewpoints, iconic architecture",
    category: "Classic",
  },
  {
    value: "museums",
    label: "Culture & Museums",
    description: "Art galleries, historical archives, museums, exhibitions",
    category: "Cultural",
  },
  {
    value: "food",
    label: "Food & Dining",
    description: "Local cuisines, street food markets, regional restaurants",
    category: "Culinary",
  },
  {
    value: "nature",
    label: "Nature & Outdoors",
    description: "National parks, mountain trails, botanical gardens",
    category: "Outdoors",
  },
  {
    value: "beaches",
    label: "Beaches & Coast",
    description: "Coastal drives, ocean beaches, seaside promenades",
    category: "Outdoors",
  },
  {
    value: "relaxation",
    label: "Relaxation & Wellness",
    description: "Thermal spas, tranquil gardens, wellness centers",
    category: "Leisure",
  },
  {
    value: "nightlife",
    label: "Nightlife & Social",
    description: "Evening entertainment, live music bars, night markets",
    category: "Entertainment",
  },
  {
    value: "adventure",
    label: "Adventure & Sports",
    description: "Outdoor expeditions, cycling, water sports, active thrills",
    category: "Active",
  },
  {
    value: "shopping",
    label: "Shopping & Markets",
    description: "Artisan boutiques, vintage flea markets, craft bazaars",
    category: "Leisure",
  },
  {
    value: "roadside",
    label: "Roadside Stops",
    description: "Quirky highway attractions, scenic overlooks, unique pitstops",
    category: "Classic",
  },
  {
    value: "art",
    label: "Art & Architecture",
    description: "Public art installations, sculptures, iconic design landmarks",
    category: "Cultural",
  },
  {
    value: "history",
    label: "History & Heritage",
    description: "Ancient ruins, castles, heritage trails, UNESCO World Heritage sites",
    category: "Cultural",
  },
];

const STYLE_OPTIONS = [
  { label: "Choose vibe", value: "" },
  ...AVAILABLE_STYLES.map((s) => ({ label: s.label, value: s.value })),
];

const AIRLINE_OPTIONS = [
  { label: "No Preference / Any Airline", value: "" },
  { label: "Delta Air Lines", value: "Delta Air Lines" },
  { label: "United Airlines", value: "United Airlines" },
  { label: "American Airlines", value: "American Airlines" },
  { label: "Southwest Airlines", value: "Southwest Airlines" },
  { label: "Alaska Airlines", value: "Alaska Airlines" },
  { label: "JetBlue Airways", value: "JetBlue Airways" },
  { label: "Spirit Airlines", value: "Spirit Airlines" },
  { label: "British Airways", value: "British Airways" },
  { label: "Air France", value: "Air France" },
  { label: "Lufthansa", value: "Lufthansa" },
  { label: "Emirates", value: "Emirates" },
  { label: "Qatar Airways", value: "Qatar Airways" },
  { label: "Air Canada", value: "Air Canada" },
  { label: "ANA (All Nippon Airways)", value: "ANA" },
  { label: "Singapore Airlines", value: "Singapore Airlines" },
  { label: "Qantas", value: "Qantas" },
];

// OpenStreetMap element ids (the same ids the location search returns), resolved by the backend.
const POPULAR_DESTINATIONS: Record<string, VerifiedPlace> = {
  europe: {
    placeId: "osm_R71525",
    name: "Paris",
    description: "Paris, France",
  },
  paris: {
    placeId: "osm_R71525",
    name: "Paris",
    description: "Paris, France",
  },
  london: {
    placeId: "osm_R175342",
    name: "London",
    description: "London, UK",
  },
  barcelona: {
    placeId: "osm_R347950",
    name: "Barcelona",
    description: "Barcelona, Spain",
  },
  rome: {
    placeId: "osm_R41485",
    name: "Rome",
    description: "Rome, Italy",
  },
  asia: {
    placeId: "osm_R1543125",
    name: "Tokyo",
    description: "Tokyo, Japan",
  },
  tokyo: {
    placeId: "osm_R1543125",
    name: "Tokyo",
    description: "Tokyo, Japan",
  },
  "north-america": {
    placeId: "osm_R175905",
    name: "New York",
    description: "New York, NY, USA",
  },
  newyork: {
    placeId: "osm_R175905",
    name: "New York",
    description: "New York, NY, USA",
  },
  chicago: {
    placeId: "osm_R122604",
    name: "Chicago",
    description: "Chicago, IL, USA",
  },
  "san-francisco": {
    placeId: "osm_R111968",
    name: "San Francisco",
    description: "San Francisco, CA, USA",
  },
  "los-angeles": {
    placeId: "osm_R207359",
    name: "Los Angeles",
    description: "Los Angeles, CA, USA",
  },
};

/** Least a budget can be per day of the trip (backend: budget.min_per_day_usd), so it's one a trip can be planned around. */
const MIN_BUDGET_PER_DAY_USD = 25;

/** Days in the trip, both ends included; null until both dates are set and in order. */
function tripDayCount(start: string, end: string): number | null {
  if (!start || !end) return null;
  const days = Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86_400_000) + 1;
  return Number.isFinite(days) && days >= 1 ? days : null;
}

/** Today's date in local YYYY-MM-DD format, used as the minimum selectable date on trip calendars. */
function getTodayDateString(): string {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function computeDefaultDates(
  durationParam?: string | null,
  startDateParam?: string | null,
  endDateParam?: string | null
): { start: string; end: string } {
  if (startDateParam && endDateParam) {
    return { start: startDateParam, end: endDateParam };
  }

  const start = new Date();
  start.setDate(start.getDate() + 14);
  const end = new Date(start);

  let days = 7;
  if (durationParam === "weekend") days = 3;
  else if (durationParam === "short") days = 5;
  else if (durationParam === "week") days = 7;
  else if (durationParam === "extended") days = 10;
  else if (durationParam && !isNaN(Number(durationParam))) days = Number(durationParam);

  end.setDate(start.getDate() + days);

  return {
    start: startDateParam || (durationParam ? start.toISOString().split("T")[0] : ""),
    end: endDateParam || (durationParam ? end.toISOString().split("T")[0] : ""),
  };
}

const STYLE_TO_ACTIVITIES: Record<string, string[]> = {
  sightseeing: ["Photography", "Museums"],
  museums: ["Museums"],
  art: ["Museums", "Photography"],
  history: ["Museums"],
  food: ["Food Tours", "Cooking Classes"],
  nature: ["Hiking", "Wildlife"],
  beaches: ["Beaches", "Water Sports"],
  relaxation: ["Spa & Wellness"],
  nightlife: ["Nightlife"],
  adventure: ["Hiking", "Cycling", "Water Sports"],
  shopping: ["Shopping"],
  roadside: ["Photography"],
};

/** The form as this browser saved it when it made the trip (waypoint_trips in localStorage), if it did. */
function readSavedDraft(tripId: string): {
  activities?: string[];
  activityRequests?: string;
  accommodationRequests?: string;
  dailyDrivingDistance?: string;
} | null {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
    if (!Array.isArray(saved)) return null;
    return saved.find((t) => t && typeof t === "object" && (t as { id?: unknown }).id === tripId) ?? null;
  } catch {
    return null;
  }
}

function matchStyleOption(style: string): string | null {
  const norm = style.toLowerCase().trim();
  const direct = AVAILABLE_STYLES.find((opt) => opt.value === norm);
  if (direct) return direct.value;
  if (norm === "culture & museums") return "museums";
  if (norm === "food & dining") return "food";
  if (norm === "nature & outdoors") return "nature";
  if (norm === "beaches & coast") return "beaches";
  if (norm === "relaxation & wellness") return "relaxation";
  if (norm === "nightlife & social") return "nightlife";
  if (norm === "adventure & sports") return "adventure";
  if (norm === "shopping & markets") return "shopping";
  if (norm === "roadside attractions" || norm === "roadside stops") return "roadside";
  if (norm === "art & architecture") return "art";
  if (norm === "history & heritage") return "history";
  return null;
}

function isLocationExcluded(
  place: VerifiedPlace | null | undefined,
  excludedList: VerifiedPlace[]
): boolean {
  if (!place || !excludedList || excludedList.length === 0) return false;
  const pId = place.placeId?.trim();
  const pName = place.name?.trim().toLowerCase();
  const pDesc = (place.description || "").trim().toLowerCase();

  return excludedList.some((e) => {
    const eId = e.placeId?.trim();
    if (pId && eId && pId === eId) return true;
    const eName = e.name?.trim().toLowerCase();
    const eDesc = (e.description || "").trim().toLowerCase();
    if (pName && eName && pName === eName) return true;
    if (pName && eDesc && (eDesc === pName || eDesc.startsWith(pName + ",") || eDesc.startsWith(pName + " "))) return true;
    if (eName && pDesc && (pDesc === eName || pDesc.startsWith(eName + ",") || pDesc.startsWith(eName + " "))) return true;
    return false;
  });
}


function computeDefaultStyle(styleParam?: string | null): string {
  if (!styleParam || styleParam === "all") return "";
  const normalized = styleParam.toLowerCase();
  const mapping: Record<string, string> = {
    city: "sightseeing",
    road: "roadside",
    outdoors: "nature",
    food: "food",
    sightseeing: "sightseeing",
    museums: "museums",
    nature: "nature",
    beaches: "beaches",
    relaxation: "relaxation",
    nightlife: "nightlife",
    adventure: "adventure",
    shopping: "shopping",
  };
  return mapping[normalized] || "";
}


function computeDefaultTripName(
  nameParam?: string | null,
  destParam?: string | null,
  regionParam?: string | null,
  isRoadTrip?: boolean
): string {
  if (nameParam) return nameParam;
  const target = destParam && destParam !== "all" ? destParam : (regionParam && regionParam !== "all" ? regionParam : null);
  if (!target) return "";
  const cleanTarget = target === "europe" ? "Europe" : target === "asia" ? "Asia" : target === "north-america" ? "North America" : target;
  return isRoadTrip ? `Road Trip to ${cleanTarget}` : `Trip to ${cleanTarget}`;
}

function CreateTripForm() {
  const router = useRouter();
  const searchParams = useSearchParams();

  // Authentication state
  const { firebaseUser: currentUser, profile, loading: authLoading } = useAuth();

  const paramRegion = searchParams.get("region") || "";
  const paramDestination = searchParams.get("destination") || "";
  const paramStyle = searchParams.get("style") || "";
  const paramDuration = searchParams.get("duration") || "";
  const paramTripType = searchParams.get("tripType") || "";
  const paramStartDate = searchParams.get("startDate") || "";
  const paramEndDate = searchParams.get("endDate") || "";
  const paramName = searchParams.get("name") || "";
  const paramBudget = searchParams.get("budget") || "";
  // Editing a saved trip (the itinerary's Regenerate button): the form opens filled in with it, and saving updates that
  // trip and generates its plan again instead of creating a new one. Where it goes (type and places) stays fixed.
  const editTripId = searchParams.get("edit");
  const isEditing = Boolean(editTripId);

  const isRoad = paramTripType === "road_trip" || paramTripType === "road" || paramStyle === "road";
  const initialDates = computeDefaultDates(paramDuration, paramStartDate, paramEndDate);

  // Wizard step: 1, 2, 3, or 4
  const [currentStep, setCurrentStep] = useState<number>(1);

  // Step 1: Trip Basics
  const [tripType, setTripType] = useState<TripType>(isRoad ? "road_trip" : "destination");
  const [tripName, setTripName] = useState<string>(() =>
    computeDefaultTripName(paramName, paramDestination, paramRegion, isRoad)
  );

function isVerifiedPlace(place: VerifiedPlace | null | undefined): boolean {
  if (!place || !place.placeId || !place.name?.trim()) return false;
  const pid = place.placeId.trim();
  if (
    pid.startsWith("custom_") ||
    pid.startsWith("invalid_") ||
    pid.startsWith("waypoint_") ||
    pid === "dest_place_id" ||
    pid === "start_city_id" ||
    pid === "end_city_id"
  ) {
    return false;
  }
  return true;
}

const US_STATE_CODES = [
  "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
  "id", "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma",
  "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm",
  "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd",
  "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
];

const US_STATE_NAMES = [
  "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
  "connecticut", "delaware", "florida", "georgia", "idaho", "illinois",
  "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
  "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
  "missouri", "montana", "nebraska", "nevada", "new hampshire",
  "new jersey", "new mexico", "new york", "north carolina", "north dakota",
  "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
  "south carolina", "south dakota", "tennessee", "texas", "utah",
  "vermont", "virginia", "washington", "west virginia", "wisconsin",
  "wyoming", "district of columbia",
];

const NORTH_AMERICA_CITIES = [
  "washington", "philadelphia", "new york", "chicago", "los angeles",
  "san francisco", "san diego", "san jose", "seattle", "boston", "miami",
  "austin", "dallas", "houston", "nashville", "new orleans", "denver",
  "las vegas", "atlanta", "portland", "detroit", "phoenix", "baltimore",
  "pittsburgh", "toronto", "vancouver", "montreal", "ottawa", "calgary",
  "mexico city", "guadalajara", "monterrey", "cancun", "west lafayette",
  "indianapolis",
];

function getRegionBucket(text: string): string | null {
  const lower = text.toLowerCase().trim();
  if (!lower) return null;
  if (["honolulu", "hawaii", "maui", "kauai", "oahu", ", hi", " hi"].some((k) => lower.includes(k))) {
    return "hawaii";
  }
  if (["puerto rico", "san juan", ", pr", " pr"].some((k) => lower.includes(k))) {
    return "puerto_rico";
  }
  if (["japan", "tokyo", "kyoto", "osaka", "hokkaido", "hiroshima", "fukuoka", "sapporo"].some((k) => lower.includes(k))) {
    return "japan";
  }
  if (
    [
      "australia", "sydney", "melbourne", "brisbane", "perth", "adelaide",
      "new zealand", "auckland", "wellington", "christchurch", "canberra",
      "gold coast", "hobart", "tasmania",
    ].some((k) => lower.includes(k))
  ) {
    return "oceania";
  }
  if (["iceland", "reykjavik"].some((k) => lower.includes(k))) {
    return "iceland";
  }
  if (["usa", "united states", "canada", "mexico"].some((k) => lower.includes(k))) {
    return "north_america";
  }
  if (US_STATE_CODES.some((st) => lower.includes(`, ${st}`) || lower.endsWith(` ${st}`) || lower.endsWith(`,${st}`))) {
    return "north_america";
  }
  if (US_STATE_NAMES.some((st) => lower.includes(st))) {
    return "north_america";
  }
  if (NORTH_AMERICA_CITIES.some((c) => lower.includes(c))) {
    return "north_america";
  }
  if (
    [
      "uk", "united kingdom", "england", "spain", "france", "germany", "italy",
      "portugal", "netherlands", "switzerland", "austria", "greece", "china",
      "india", "thailand", "korea", "paris", "london", "barcelona", "rome",
      "berlin", "madrid", "amsterdam",
    ].some((k) => lower.includes(k))
  ) {
    return "eurasia";
  }
  return null;
}

  // Destination Trip fields (verified OpenStreetMap locations) - default to null (empty) unless a verified query is provided
  const [primaryDestination, setPrimaryDestination] = useState<VerifiedPlace | null>(() => {
    if (isRoad) return null;
    const destQuery = (paramDestination || paramRegion || "").trim();
    if (!destQuery || destQuery.toLowerCase() === "all" || destQuery.toLowerCase() === "everywhere") {
      return null;
    }
    const key = destQuery.toLowerCase().replace(/[^a-z0-9]/g, "-");
    for (const [k, place] of Object.entries(POPULAR_DESTINATIONS)) {
      if (key.includes(k) || k.includes(key)) return place;
    }
    const paramPlaceId = searchParams.get("placeId")?.trim();
    if (paramPlaceId && !paramPlaceId.startsWith("custom_") && !paramPlaceId.startsWith("invalid_")) {
      return {
        placeId: paramPlaceId,
        name: destQuery,
        description: destQuery,
      };
    }
    return null;
  });
  const [additionalStops, setAdditionalStops] = useState<VerifiedPlace[]>([]);
  const [preferredAirline, setPreferredAirline] = useState<string>(
    () => profile?.preferences?.preferredAirline || ""
  );

  // Road Trip fields (verified OpenStreetMap locations) - default to null (empty)
  const [startingCity, setStartingCity] = useState<VerifiedPlace | null>(null);
  const [endingCity, setEndingCity] = useState<VerifiedPlace | null>(null);
  const [stopsAlongWay, setStopsAlongWay] = useState<VerifiedPlace[]>([]);

  // Track raw unverified text typed into location inputs before a suggestion is selected
  const [startingCityQuery, setStartingCityQuery] = useState<string>("");
  const [primaryDestinationQuery, setPrimaryDestinationQuery] = useState<string>("");
  const [endingCityQuery, setEndingCityQuery] = useState<string>("");
  // How far off the trip the traveler will go, km (preferences.detourKm): off the route on a road trip, outside
  // the destination on a destination trip. Each trip type has its own range and default (OFF_PATH_LIMITS).
  const [detourKm, setDetourKm] = useState<string>(() =>
    String(OFF_PATH_LIMITS[isRoad ? "road_trip" : "destination"].default)
  );
  const [dailyDrivingDistance, setDailyDrivingDistance] = useState<string>("300");

  const paramTripId = searchParams.get("id");
  const [departureDate, setDepartureDate] = useState<string>(() => {
    if (initialDates.start) return initialDates.start;
    return readPersistedTripDates(paramTripId)?.startDate || "";
  });
  const [returnDate, setReturnDate] = useState<string>(() => {
    if (initialDates.end) return initialDates.end;
    return readPersistedTripDates(paramTripId)?.endDate || "";
  });

  // Sync updated dates when returning from the Trip Planning or Calendar page
  useEffect(() => {
    if (isEditing || (paramStartDate && paramEndDate)) return;
    const syncDates = () => {
      const persisted = readPersistedTripDates(paramTripId);
      if (persisted?.startDate && persisted?.endDate) {
        setDepartureDate(persisted.startDate);
        setReturnDate(persisted.endDate);
      }
    };
    syncDates();
    window.addEventListener("focus", syncDates);
    window.addEventListener("storage", syncDates);
    return () => {
      window.removeEventListener("focus", syncDates);
      window.removeEventListener("storage", syncDates);
    };
  }, [isEditing, paramTripId, paramStartDate, paramEndDate]);

  const [isRoundTrip, setIsRoundTrip] = useState<boolean>(false);
  const [selectedStyles, setSelectedStyles] = useState<string[]>(() => {
    if (paramStyle) {
      const match = matchStyleOption(paramStyle);
      return match ? [match] : [];
    }
    const userStyles = profile?.preferences?.styles;
    const userExcluded = profile?.preferences?.excludedStyles ?? [];
    if (userStyles && userStyles.length > 0) {
      return Array.from(
        new Set(
          userStyles
            .map(matchStyleOption)
            .filter((s): s is string => !!s && !userExcluded.includes(s))
        )
      );
    }
    return [];
  });
  const [tripStyle, setTripStyle] = useState<string>(() => {
    if (paramStyle) return computeDefaultStyle(paramStyle);
    const userStyles = profile?.preferences?.styles;
    const userExcluded = profile?.preferences?.excludedStyles ?? [];
    if (userStyles && userStyles.length > 0) {
      for (const s of userStyles) {
        const match = matchStyleOption(s);
        if (match && !userExcluded.includes(match)) return match;
      }
    }
    return "";
  });
  const [excludedStyles, setExcludedStyles] = useState<string[]>(() => {
    return profile?.preferences?.excludedStyles ?? [];
  });
  const [budget, setBudget] = useState<string>(paramBudget || "");
  const [pacing, setPacing] = useState<Pacing>(() => profile?.preferences?.pacing ?? "moderate");

  // Auto-fill tracking to show subtle badges and prevent overwriting manual user choices
  const [tripStyleAutoFilled, setTripStyleAutoFilled] = useState<boolean>(
    () => !paramStyle && !!profile?.preferences?.styles?.some((s) => !!matchStyleOption(s))
  );
  const [excludedStylesAutoFilled, setExcludedStylesAutoFilled] = useState<boolean>(
    () => (profile?.preferences?.excludedStyles?.length ?? 0) > 0
  );
  const [pacingAutoFilled, setPacingAutoFilled] = useState<boolean>(
    () => !!profile?.preferences?.pacing
  );
  const [, setActivitiesAutoFilled] = useState<boolean>(false);
  const [accommodationsAutoFilled, setAccommodationsAutoFilled] = useState<boolean>(
    () => (profile?.preferences?.accommodations?.length ?? 0) > 0
  );
  const [airlineAutoFilled, setAirlineAutoFilled] = useState<boolean>(
    () => !!profile?.preferences?.preferredAirline
  );
  const [excludedLocations, setExcludedLocations] = useState<VerifiedPlace[]>(() => {
    return normalizeExcludedLocations(profile?.preferences?.excludedLocations ?? []);
  });
  const [excludedLocationsAutoFilled, setExcludedLocationsAutoFilled] = useState<boolean>(() => {
    const raw = profile?.preferences?.excludedLocations ?? [];
    return raw.length > 0;
  });
  const [suggestTransport, setSuggestTransport] = useState<boolean>(
    () => profile?.preferences?.suggestTransport ?? true
  );
  const [suggestHotels, setSuggestHotels] = useState<boolean>(
    () => profile?.preferences?.suggestHotels ?? true
  );
  const [suggestTransportAutoFilled, setSuggestTransportAutoFilled] = useState<boolean>(
    () => profile?.preferences?.suggestTransport !== undefined
  );
  const [suggestHotelsAutoFilled, setSuggestHotelsAutoFilled] = useState<boolean>(
    () => profile?.preferences?.suggestHotels !== undefined
  );

  const userEditedStyle = useRef<boolean>(false);
  const userEditedExcludedStyles = useRef<boolean>(false);
  const userEditedPacing = useRef<boolean>(false);
  const userEditedActivities = useRef<boolean>(false);
  const userEditedAccommodations = useRef<boolean>(false);
  const userEditedAirline = useRef<boolean>(false);
  const userEditedExcludedLocations = useRef<boolean>(false);
  const userEditedTransport = useRef<boolean>(false);
  const userEditedHotels = useRef<boolean>(false);
  // A trip being edited keeps its own preferences, not the profile's.
  const autoFilledProfileRef = useRef<boolean>(isEditing);

  function toggleSelectedStyle(styleValue: string) {
    if (excludedStyles.includes(styleValue)) return;
    userEditedStyle.current = true;
    setTripStyleAutoFilled(false);
    setSelectedStyles((prev) => {
      const next = prev.includes(styleValue)
        ? prev.filter((s) => s !== styleValue)
        : [...prev, styleValue];
      setTripStyle(next[0] || "");
      return next;
    });
  }

  function toggleExcludedStyle(styleValue: string) {
    if (selectedStyles.includes(styleValue)) return;
    userEditedExcludedStyles.current = true;
    setExcludedStylesAutoFilled(false);
    setExcludedStyles((prev) =>
      prev.includes(styleValue)
        ? prev.filter((s) => s !== styleValue)
        : [...prev, styleValue]
    );
  }

  const [isValidatingRoute, setIsValidatingRoute] = useState(false);
  const [routeError, setRouteError] = useState<string | null>(null);
  const [stopCandidateError, setStopCandidateError] = useState<string | null>(null);

  async function checkRoadTripRoute(
    start: VerifiedPlace | null,
    end: VerifiedPlace | null,
    stops: VerifiedPlace[],
    roundTrip: boolean,
  ): Promise<{ valid: boolean; error?: string }> {
    if (tripType !== "road_trip") return { valid: true };
    const effectiveEnd = roundTrip ? start : end;
    const allStops = [
      ...(start ? [start] : []),
      ...stops,
      ...(effectiveEnd && (!roundTrip || stops.length > 0) ? [effectiveEnd] : []),
    ];
    if (allStops.length < 2) {
      setRouteError(null);
      return { valid: true };
    }

    // Fast client-side region compatibility check
    const names = allStops.map((s) => s.description || s.name);
    const buckets = names.map(getRegionBucket).filter((b): b is string => b !== null);
    if (buckets.length >= 2 && new Set(buckets).size > 1) {
      const msg = "This trip has no available routes between the selected destinations.";
      setRouteError(msg);
      return { valid: false, error: msg };
    }

    setIsValidatingRoute(true);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await validateRoadTripRoute(
        {
          tripType: "road_trip",
          startingCity: start?.description || start?.name,
          startingCityPlaceId: start?.placeId,
          endingCity: effectiveEnd?.description || effectiveEnd?.name,
          endingCityPlaceId: effectiveEnd?.placeId,
          stopsAlongWay: stops.map((s) => s.description || s.name),
          stopsAlongWayPlaceIds: stops.map((s) => s.placeId),
          isRoundTrip: roundTrip,
          stops: allStops.map((s) => ({
            placeId: s.placeId,
            name: s.name,
            description: s.description || s.name,
          })),
        },
        token || undefined,
      );

      if (!res.valid) {
        const msg = res.error || "This trip has no available routes between the selected destinations.";
        setRouteError(msg);
        return { valid: false, error: msg };
      } else {
        setRouteError(null);
        return { valid: true };
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === "ROUTE_NOT_DRIVABLE") {
        const msg = err.message || "This trip has no available routes between the selected destinations.";
        setRouteError(msg);
        return { valid: false, error: msg };
      }
      const msg = "This trip has no available routes between the selected destinations.";
      setRouteError(msg);
      return { valid: false, error: msg };
    } finally {
      setIsValidatingRoute(false);
    }
  }

  async function checkStopAvailability(
    stop: VerifiedPlace,
    start: VerifiedPlace | null,
    end: VerifiedPlace | null,
    roundTrip: boolean,
  ): Promise<{ valid: boolean; error?: string }> {
    if (tripType !== "road_trip") return { valid: true };
    const effectiveEnd = roundTrip ? start : end;
    const hasStart = !!start;
    const hasEnd = !!effectiveEnd;

    if (!hasStart && !hasEnd) return { valid: true };

    const stopName = stop.description || stop.name;
    const startName = start ? start.description || start.name : "";
    const endName = effectiveEnd ? effectiveEnd.description || effectiveEnd.name : "";

    // 1. Fast regional check
    const stopRegion = getRegionBucket(stopName);
    if (stopRegion) {
      if (hasStart) {
        const startRegion = getRegionBucket(startName);
        if (startRegion && startRegion !== stopRegion) {
          return {
            valid: false,
            error: "This trip has no available routes between the selected destinations.",
          };
        }
      }
      if (hasEnd) {
        const endRegion = getRegionBucket(endName);
        if (endRegion && endRegion !== stopRegion) {
          return {
            valid: false,
            error: "This trip has no available routes between the selected destinations.",
          };
        }
      }
    }

    // 2. Route check: If start and destination is available, additional stops only need to be checked
    // against one of either start or end destination. If the start can reach the destination and any additional
    // stop, then all of them can be reached.
    if (hasStart && hasEnd) {
      const resStart = await checkRoadTripRoute(start, stop, [], false);
      if (resStart.valid) {
        return { valid: true };
      }
      const resEnd = await checkRoadTripRoute(stop, effectiveEnd, [], false);
      if (resEnd.valid) {
        return { valid: true };
      }
      return {
        valid: false,
        error: resStart.error || "This trip has no available routes between the selected destinations.",
      };
    } else if (hasStart) {
      return checkRoadTripRoute(start, stop, [], false);
    } else {
      return checkRoadTripRoute(stop, effectiveEnd, [], false);
    }
  }

  // Auto-fill preferences from user profile when profile is loaded
  useEffect(() => {
    if (!profile || !profile.preferences || autoFilledProfileRef.current) return;
    autoFilledProfileRef.current = true;

    const userPrefs = profile.preferences;

    // 1. Auto-fill excluded styles
    const userExcludedStyles = userPrefs.excludedStyles ?? [];
    if (userExcludedStyles.length > 0 && !userEditedExcludedStyles.current) {
      setExcludedStyles(userExcludedStyles);
      setExcludedStylesAutoFilled(true);
    }

    // 2. Auto-fill trip styles from user's preferred styles, excluding any do not suggest styles
    const userStyles = userPrefs.styles;
    if (userStyles && userStyles.length > 0) {
      if (!paramStyle && !userEditedStyle.current) {
        const matched = userStyles
          .map(matchStyleOption)
          .filter((s): s is string => !!s && !userExcludedStyles.includes(s));
        if (matched.length > 0) {
          setSelectedStyles(Array.from(new Set(matched)));
          setTripStyle(matched[0]);
          setTripStyleAutoFilled(true);
        }
      }

      // 3. Auto-fill activities matching the user's preferred styles (skipping excluded styles)
      if (!userEditedActivities.current) {
        setSelectedActivities((prev) => {
          if (prev.length > 0) return prev;
          const matched: string[] = [];
          for (const s of userStyles) {
            if (userExcludedStyles.includes(s)) continue;
            const acts = STYLE_TO_ACTIVITIES[s];
            if (acts) matched.push(...acts);
          }
          if (matched.length > 0) {
            setActivitiesAutoFilled(true);
            return Array.from(new Set(matched));
          }
          return prev;
        });
      }
    }

    // 3. Auto-fill trip pacing
    if (userPrefs.pacing && !userEditedPacing.current) {
      setPacing(userPrefs.pacing);
      setPacingAutoFilled(true);
    }

    // 4. Auto-fill preferred airline
    if (userPrefs.preferredAirline && !userEditedAirline.current) {
      setPreferredAirline(userPrefs.preferredAirline);
      setAirlineAutoFilled(true);
    }

    // 5. Auto-fill accommodations
    const userAccommodations = userPrefs.accommodations;
    if (userAccommodations && userAccommodations.length > 0 && !userEditedAccommodations.current) {
      setSelectedAccommodations((prev) => (prev.length > 0 ? prev : userAccommodations));
      setAccommodationsAutoFilled(true);
    }

    // 6. Auto-fill excluded locations
    const userExcludedLocations = userPrefs.excludedLocations;
    if (userExcludedLocations && userExcludedLocations.length > 0 && !userEditedExcludedLocations.current) {
      const normalized = normalizeExcludedLocations(userExcludedLocations);
      if (normalized.length > 0) {
        setExcludedLocations(normalized);
        setExcludedLocationsAutoFilled(true);
      }
    }

    // 7. Auto-fill suggestion toggles
    if (userPrefs.suggestTransport !== undefined && !userEditedTransport.current) {
      setSuggestTransport(userPrefs.suggestTransport);
      setSuggestTransportAutoFilled(true);
    }
    if (userPrefs.suggestHotels !== undefined && !userEditedHotels.current) {
      setSuggestHotels(userPrefs.suggestHotels);
      setSuggestHotelsAutoFilled(true);
    }
  }, [profile, paramStyle]);

  // Step 2: Accommodation
  const [selectedAccommodations, setSelectedAccommodations] = useState<string[]>(
    () => profile?.preferences?.accommodations ?? []
  );
  const [accommodationRequests, setAccommodationRequests] = useState<string>("");

  // Step 3: Activities
  const [selectedActivities, setSelectedActivities] = useState<string[]>([]);
  const [activityRequests, setActivityRequests] = useState<string>("");
  const [mustVisit, setMustVisit] = useState<MustVisitPlace[]>([]);
  const [mustVisitNotice, setMustVisitNotice] = useState<string | null>(null);

  // The trip must-visits are picked for: the same stops the plan will be generated from.
  const mustVisitContext = useMemo<MustVisitTripContext | null>(() => {
    if (tripType === "destination") {
      if (!primaryDestination?.placeId) return null;
    } else if (!startingCity?.placeId || (!isRoundTrip && !endingCity?.placeId)) {
      return null;
    }
    const finalEnd = tripType === "road_trip" && isRoundTrip ? startingCity : endingCity;
    return {
      tripType,
      roundTrip: tripType === "road_trip" ? isRoundTrip : false,
      detourKm: clampOffPathKm(tripType, detourKm),
      stops: buildRecommenderStops({
        tripType,
        roundTrip: isRoundTrip,
        primaryDestination: primaryDestination?.name,
        primaryDestinationPlaceId: primaryDestination?.placeId,
        startingCity: startingCity?.name,
        startingCityPlaceId: startingCity?.placeId,
        endingCity: finalEnd?.name,
        endingCityPlaceId: finalEnd?.placeId,
        stopsAlongWay: stopsAlongWay.map((s) => s.name),
        stopsAlongWayPlaceIds: stopsAlongWay.map((s) => s.placeId),
      }),
    };
  }, [tripType, primaryDestination, startingCity, endingCity, stopsAlongWay, isRoundTrip, detourKm]);

  // When the destination or route changes, drop must-visits that are no longer on the trip.
  const mustVisitContextKey = mustVisitContext ? JSON.stringify(mustVisitContext) : null;
  const checkedContextKey = useRef<string | null>(mustVisitContextKey);
  const latestCheck = useRef<number>(0);
  useEffect(() => {
    if (checkedContextKey.current === mustVisitContextKey) return;
    checkedContextKey.current = mustVisitContextKey;
    // A saved trip's must-visits stay on it when its off-path distance shrinks (the backend keeps their range).
    if (isEditing) return;
    if (!mustVisitContext || mustVisit.length === 0) return;
    const check = ++latestCheck.current;
    validateMustVisitPlaces(mustVisitContext, mustVisit)
      .then((results) => {
        if (check !== latestCheck.current) return; // the trip changed again since
        const byId = new Map(results.map((r) => [r.placeId, r]));
        const removed = mustVisit.filter((p) => byId.get(p.placeId)?.ok === false);
        setMustVisit((prev) =>
          prev
            .filter((p) => byId.get(p.placeId)?.ok !== false)
            .map((p) => ({ ...p, hint: byId.get(p.placeId)?.hint ?? p.hint })),
        );
        setMustVisitNotice(
          removed.length > 0
            ? `Removed ${removed.map((p) => p.name).join(", ")}: no longer on your trip after the change.`
            : null,
        );
      })
      .catch(() => {
        // Generation re-checks every must-visit, so a failed check here only delays the feedback.
      });
  }, [isEditing, mustVisitContextKey, mustVisitContext, mustVisit]);

  // Editing a saved trip: load it once and fill the form in with it.
  const [editingTrip, setEditingTrip] = useState<TripResponse | null>(null);
  const [editLoadError, setEditLoadError] = useState<string | null>(null);
  // The style the form's "vibe" was filled in with; saving swaps only it for the new choice (the trip's other styles stay).
  const editedStyleRef = useRef<string | null>(null);

  useEffect(() => {
    if (!editTripId || !currentUser) return;
    let cancelled = false;
    (async () => {
      try {
        const token = await currentUser.getIdToken();
        const trip = await getTrip(editTripId, token);
        if (cancelled) return;
        const role = trip.tripMembers?.[currentUser.uid]?.role;
        if (role !== "owner" && role !== "editor") {
          setEditLoadError("Only the trip's owner and editors can change it.");
          return;
        }
        const place = (placeId?: string | null, name?: string | null): VerifiedPlace | null =>
          placeId && name ? { placeId, name, description: name } : null;
        const places = (names?: string[], ids?: string[]): VerifiedPlace[] =>
          (names ?? []).flatMap((name, i) => {
            const found = place(ids?.[i], name);
            return found ? [found] : [];
          });
        const prefs = trip.preferences ?? {};

        setTripType(trip.tripType);
        setTripName(trip.name);
        setStartingCity(place(trip.startingCityPlaceId, trip.startingCity));
        if (trip.tripType === "destination") {
          const first = trip.stops?.[0];
          setPrimaryDestination(
            place(trip.primaryDestinationPlaceId, trip.primaryDestination) ?? place(first?.placeId, first?.name)
          );
          setAdditionalStops(places(trip.additionalStops, trip.additionalStopPlaceIds));
        } else {
          setEndingCity(place(trip.endingCityPlaceId, trip.endingCity));
          setStopsAlongWay(places(trip.stopsAlongWay, trip.stopsAlongWayPlaceIds));
          setIsRoundTrip(Boolean(trip.roundTrip ?? trip.isRoundTrip));
        }
        setDepartureDate(trip.startDate);
        setReturnDate(trip.endDate);
        if (prefs.budget != null) setBudget(String(prefs.budget));
        if (prefs.pace) setPacing(prefs.pace);
        const rawTripStyles = prefs.styles ?? prefs.tripStyles ?? [];
        const tripStylesMatched = rawTripStyles.map(matchStyleOption).filter((s): s is string => !!s);
        setSelectedStyles(tripStylesMatched);
        editedStyleRef.current = tripStylesMatched[0] ?? null;
        setTripStyle(tripStylesMatched[0] ?? "");
        const tripExcludedStyles = trip.excludedStyles?.length
          ? trip.excludedStyles
          : prefs.excludedStyles?.length
          ? prefs.excludedStyles
          : [];
        setExcludedStyles(tripExcludedStyles);
        setExcludedStylesAutoFilled(false);
        setDetourKm(
          String(
            convertDetourToKm(prefs.detourKm, prefs.maxOffPathMiles, trip.tripType) ??
              OFF_PATH_LIMITS[trip.tripType].default
          )
        );
        setPreferredAirline(prefs.preferredAirline ?? "");
        setSelectedAccommodations(prefs.accommodations ?? []);
        setMustVisit(trip.mustVisit ?? []);

        // Trips made before these were stored with the trip: this browser's copy of the form, if it made the trip;
        // for activities, else the ones the trip's styles suggest (as a new trip's form fills them in).
        const draft = readSavedDraft(trip.id);
        const styleActivities = Array.from(
          new Set((prefs.styles ?? prefs.tripStyles ?? []).flatMap((s) => STYLE_TO_ACTIVITIES[s] ?? []))
        );
        setSelectedActivities(
          prefs.activities?.length ? prefs.activities : draft?.activities?.length ? draft.activities : styleActivities
        );
        setActivityRequests(prefs.activityRequests ?? draft?.activityRequests ?? "");
        setAccommodationRequests(prefs.accommodationRequests ?? draft?.accommodationRequests ?? "");
        const driving = prefs.dailyDrivingDistance ?? draft?.dailyDrivingDistance;
        if (driving != null && String(driving).trim()) setDailyDrivingDistance(String(driving));

        // What's shown is the trip's own, not the profile's: no "auto-filled from your preferences" notes.
        const tripExcluded = trip.excludedLocations?.length
          ? trip.excludedLocations
          : prefs.excludedLocations?.length
          ? prefs.excludedLocations
          : [];
        setExcludedLocations(tripExcluded as VerifiedPlace[]);
        setExcludedLocationsAutoFilled(false);
        if (prefs.suggestTransport !== undefined) {
          setSuggestTransport(prefs.suggestTransport);
        }
        if (prefs.suggestHotels !== undefined) {
          setSuggestHotels(prefs.suggestHotels);
        }
        setSuggestTransportAutoFilled(false);
        setSuggestHotelsAutoFilled(false);
        setTripStyleAutoFilled(false);
        setPacingAutoFilled(false);
        setActivitiesAutoFilled(false);
        setAccommodationsAutoFilled(false);
        setAirlineAutoFilled(false);
        setEditingTrip(trip);
      } catch (err) {
        if (!cancelled) {
          setEditLoadError(err instanceof ApiError ? err.message : "We couldn't load this trip. Please try again.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [editTripId, currentUser]);

  /**
   * Save the form's changes to the trip being edited (only what changed, in an order each check needs: dates before
   * the budget, which is checked per day; the off-path distance before must-visits, which are checked against it),
   * then generate its plan again and open it.
   */
  async function saveTripEdits(trip: TripResponse, token: string) {
    const tripId = trip.id;
    const prefs = trip.preferences ?? {};
    setCreationStage("creating");
    let updated = trip;

    const name = tripName.trim();
    if (name !== trip.name) updated = await updateTripName(tripId, name, token);
    if (departureDate !== trip.startDate || returnDate !== trip.endDate) {
      updated = await updateTripDates(tripId, departureDate, returnDate, token);
    }
    const budgetUsd = parseFloat(budget.replace(/[^0-9.]/g, ""));
    if (Number.isFinite(budgetUsd) && budgetUsd !== prefs.budget) {
      updated = await updateTripBudget(tripId, budgetUsd, token);
    }

    const stored = prefs.styles ?? prefs.tripStyles ?? [];
    const styles = Array.from(
      new Set([
        ...selectedStyles,
        ...(tripStyle ? [tripStyle] : []),
        ...stored.filter((s) => s !== editedStyleRef.current),
      ])
    );
    updated = await updateTripPreferences(
      tripId,
      {
        pace: pacing,
        styles: styles.length > 0 ? styles : undefined,
        detourKm: clampOffPathKm(tripType, detourKm) ?? OFF_PATH_LIMITS[tripType].default,
        accommodations: selectedAccommodations,
        activities: selectedActivities,
        activityRequests: activityRequests.trim() || null,
        accommodationRequests: accommodationRequests.trim() || null,
        preferredAirline: tripType === "destination" ? preferredAirline || null : undefined,
        dailyDrivingDistance:
          tripType === "road_trip" && dailyDrivingDistance.trim() ? parseFloat(dailyDrivingDistance) : undefined,
        excludedLocations: excludedLocations.length > 0 ? excludedLocations : [],
        excludedStyles: excludedStyles.length > 0 ? excludedStyles : [],
        suggestHotels,
        suggestTransport,
      },
      token
    );

    const before = (trip.mustVisit ?? []).map((m) => m.placeId).join(",");
    if (mustVisit.map((m) => m.placeId).join(",") !== before) {
      updated = await updateTripMustVisit(tripId, mustVisit.map(toStoredMustVisit), token);
    }

    setCreationStage("planning");
    const { plan } = await generateAndGetPlan(tripId, token);
    saveSharedTripWorkspace(tripId, workspaceFromPlan(updated, plan));
    persistTripDatesToStorage(tripId, departureDate, returnDate);
    setCreationStage("opening");
    router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
  }

  // Submission state
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  // How far creating the trip has got (null when not creating): shown as a progress bar under the form.
  const [creationStage, setCreationStage] = useState<CreationStage | null>(null);

  // Load the planner's code while the form is filled in, so it opens the moment the trip is ready.
  useEffect(() => {
    router.prefetch("/trip-planning");
  }, [router]);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Toggle multi-select tags
  function toggleAccommodation(item: string) {
    userEditedAccommodations.current = true;
    setAccommodationsAutoFilled(false);
    setSelectedAccommodations((prev) =>
      prev.includes(item) ? prev.filter((i) => i !== item) : [...prev, item]
    );
  }

  function onOffPathChange(value: string) {
    setDetourKm(value);
    if (fieldErrors.detourKm) {
      setFieldErrors((prev) => ({ ...prev, detourKm: undefined, general: undefined }));
    }
  }

  function validateStep1(): FieldErrors {
    const errors: FieldErrors = {};

    if (!tripName.trim()) {
      errors.name = "Trip name is required.";
    } else if (tripName.trim().length > 100) {
      errors.name = "Trip name must be 100 characters or fewer.";
    }

    if (tripType === "destination") {
      if (!isVerifiedPlace(primaryDestination)) {
        errors.primaryDestination = primaryDestinationQuery.trim()
          ? `"${primaryDestinationQuery.trim()}" is not a verified destination. Please search and select a valid destination from the list.`
          : "Please choose a verified primary destination from the location search.";
      }
      if (!isVerifiedPlace(startingCity)) {
        errors.startingCity = startingCityQuery.trim()
          ? `"${startingCityQuery.trim()}" is not a verified location. Please search and select a valid starting city from the list.`
          : "Please choose a verified departure city / start location from the location search.";
      }
      if (
        isVerifiedPlace(startingCity) &&
        isVerifiedPlace(primaryDestination) &&
        (startingCity!.placeId === primaryDestination!.placeId ||
          startingCity!.name.trim().toLowerCase() === primaryDestination!.name.trim().toLowerCase())
      ) {
        errors.primaryDestination =
          "Destination cannot be the same as your starting city. Please choose a different destination.";
      } else if (additionalStops.some((s) => !isVerifiedPlace(s))) {
        errors.primaryDestination = "All additional stops must be valid, verified locations.";
      } else if (additionalStops.length + 1 > 10) {
        errors.primaryDestination = "Destination trips are limited to at most 10 total locations.";
      }
    } else {
      if (!isVerifiedPlace(startingCity)) {
        errors.startingCity = startingCityQuery.trim()
          ? `"${startingCityQuery.trim()}" is not a verified location. Please search and select a valid starting city from the list.`
          : "Please choose a verified starting city from the location search.";
      }
      if (!isRoundTrip && !isVerifiedPlace(endingCity)) {
        errors.endingCity = endingCityQuery.trim()
          ? `"${endingCityQuery.trim()}" is not a verified location. Please search and select a valid ending city from the list.`
          : "Please choose a verified ending city (or turn on Round Trip).";
      } else if (
        !isRoundTrip &&
        startingCity?.placeId &&
        endingCity?.placeId &&
        startingCity.placeId === endingCity.placeId &&
        stopsAlongWay.length === 0
      ) {
        errors.endingCity =
          "Ending city must be different from starting city unless Round Trip is enabled with stops along the way.";
      } else if (
        isRoundTrip &&
        stopsAlongWay.length === 0 &&
        (!endingCity?.placeId || endingCity.placeId === startingCity?.placeId)
      ) {
        errors.endingCity =
          "Please add at least one stop along the way for a round trip starting and ending in the same city.";
      } else if (stopsAlongWay.length + 2 > 10) {
        errors.endingCity = "Road trips are limited to at most 10 total stops.";
      }
      if (routeError) {
        errors.endingCity = routeError;
      }
      if (stopCandidateError) {
        errors.stopsAlongWay = stopCandidateError;
      }
      const effectiveEnd = isRoundTrip ? startingCity : endingCity;
      for (const stop of stopsAlongWay) {
        const stopName = stop.description || stop.name;
        const stopReg = getRegionBucket(stopName);
        if (stopReg) {
          if (startingCity) {
            const startReg = getRegionBucket(startingCity.description || startingCity.name);
            if (startReg && startReg !== stopReg) {
              errors.stopsAlongWay = "This trip has no available routes between the selected destinations.";
              break;
            }
          }
          if (effectiveEnd) {
            const endReg = getRegionBucket(effectiveEnd.description || effectiveEnd.name);
            if (endReg && endReg !== stopReg) {
              errors.stopsAlongWay = "This trip has no available routes between the selected destinations.";
              break;
            }
          }
        }
      }
    }

    if (detourKm) {
      const val = parseFloat(detourKm);
      const { min, max } = OFF_PATH_LIMITS[tripType];
      if (isNaN(val) || val < min || val > max) {
        errors.detourKm =
          tripType === "road_trip"
            ? `Off-path distance must be between ${min} and ${max} km from your route.`
            : `Off-path distance must be between ${min} and ${max} km outside your destination.`;
      }
    }

    if (tripType === "road_trip" && dailyDrivingDistance.trim()) {
      const driveVal = parseFloat(dailyDrivingDistance);
      if (isNaN(driveVal) || driveVal < 50 || driveVal > 1500) {
        errors.general = "Daily driving distance must be between 50 and 1,500 miles.";
      }
    }

    const todayDate = getTodayDateString();
    const isValidDateStr = (d: string) =>
      /^\d{4}-\d{2}-\d{2}$/.test(d) && !isNaN(Date.parse(`${d}T00:00:00Z`));

    if (!departureDate) {
      errors.departureDate = "Departure date is required.";
    } else if (!isValidDateStr(departureDate)) {
      errors.departureDate = "Please enter a valid departure date.";
    } else if (departureDate < todayDate) {
      errors.departureDate = "Departure date cannot be in the past.";
    }

    if (!returnDate) {
      errors.returnDate = "Return date is required.";
    } else if (!isValidDateStr(returnDate)) {
      errors.returnDate = "Please enter a valid return date.";
    } else if (departureDate && isValidDateStr(departureDate) && returnDate < departureDate) {
      errors.returnDate = "Return date cannot be earlier than departure date.";
    } else if (returnDate < todayDate) {
      errors.returnDate = "Return date cannot be in the past.";
    } else if (departureDate && isValidDateStr(departureDate)) {
      const days = tripDayCount(departureDate, returnDate);
      if (days != null && days > 30) {
        errors.returnDate = "Trips are limited to at most 30 days.";
      }
    }

    if (!budget.trim()) {
      errors.budget = "Budget is required.";
    } else {
      const normalizedBudget = budget.trim().replace(/[$,\s]/g, "");
      const num = Number(normalizedBudget);
      const days = tripDayCount(departureDate, returnDate);
      if (!/^\d+(\.\d+)?$/.test(normalizedBudget) || !Number.isFinite(num) || num <= 0) {
        errors.budget = "Please enter a valid budget greater than $0.";
      } else if (num > 1_000_000) {
        errors.budget = "Budget cannot exceed $1,000,000.";
      } else if (days != null && num < MIN_BUDGET_PER_DAY_USD * days) {
        errors.budget = `A budget of $${Math.round(num).toLocaleString("en-US")} is too low to plan ${days} day${
          days === 1 ? "" : "s"
        } around. Enter at least $${(MIN_BUDGET_PER_DAY_USD * days).toLocaleString("en-US")}.`;
      }
    }

    if (Object.keys(errors).length > 0 && !errors.general) {
      errors.general = Object.values(errors)[0];
    }

    return errors;
  }

  // Step Navigation
  function handleNext() {
    if (currentStep === 1) {
      const errors = validateStep1();
      if (Object.keys(errors).length > 0) {
        setFieldErrors(errors);
        window.scrollTo({ top: 0, behavior: "smooth" });
        return;
      }
      setFieldErrors({});
    }
    if (currentStep < 4) {
      setFieldErrors({});
      setCurrentStep((prev) => prev + 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function handleBack() {
    setFieldErrors({});
    if (currentStep > 1) {
      setCurrentStep((prev) => prev - 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else {
      router.push("/trips");
    }
  }

  // Final Action: Open Trip Plan
  async function handleOpenTripPlan(e: FormEvent) {
    e.preventDefault();
    setFieldErrors({});

    const validation = validateStep1();
    if (Object.keys(validation).length > 0) {
      setFieldErrors(validation);
      setCurrentStep(1);
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }

    const user = currentUser ?? auth.currentUser;
    if (!user) {
      setFieldErrors({
        general: "You must be logged in to create a trip. Please sign in or register to continue.",
      });
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }

    setIsSubmitting(true);
    setCreationStage("checking");

    try {
      let token: string;
      try {
        token = await user.getIdToken();
      } catch {
        setFieldErrors({
          general: "Authentication expired. Please log in again.",
        });
        setIsSubmitting(false);
        return;
      }

      if (isEditing) {
        if (!editingTrip) throw new Error("This trip is still loading. Try again in a moment.");
        await saveTripEdits(editingTrip, token);
        return;
      }

      const finalEndingCity =
        tripType === "road_trip" && isRoundTrip && !endingCity?.placeId
          ? startingCity
          : endingCity;

      const recommenderStops = buildRecommenderStops({
        tripType,
        roundTrip: isRoundTrip,
        primaryDestination: primaryDestination?.name,
        primaryDestinationPlaceId: primaryDestination?.placeId,
        startingCity: startingCity?.name,
        startingCityPlaceId: startingCity?.placeId,
        endingCity: finalEndingCity?.name,
        endingCityPlaceId: finalEndingCity?.placeId,
        stopsAlongWay: stopsAlongWay.map((s) => s.name),
        stopsAlongWayPlaceIds: stopsAlongWay.map((s) => s.placeId),
      });

      const parsedDetourKm = clampOffPathKm(tripType, detourKm) ?? OFF_PATH_LIMITS[tripType].default;

      const payload: TripCreatePayload = {
        name: tripName.trim(),
        tripType,
        startDate: departureDate,
        endDate: returnDate,
        roundTrip: isRoundTrip,
        isRoundTrip,
        isPublic: false,
        visibility: "private",
        isSharedOnHomepage: false,
        sharedUserIds: [],
        stops: recommenderStops,
        primaryDestination:
          tripType === "destination"
            ? (primaryDestination?.description || primaryDestination?.name)
            : undefined,
        primaryDestinationPlaceId:
          tripType === "destination" ? primaryDestination?.placeId : undefined,
        additionalStops:
          tripType === "destination" && additionalStops.length > 0
            ? additionalStops.map((s) => s.description || s.name)
            : undefined,
        additionalStopPlaceIds:
          tripType === "destination" && additionalStops.length > 0
            ? additionalStops.map((s) => s.placeId)
            : undefined,
        startingCity: startingCity
          ? (startingCity.description || startingCity.name)
          : undefined,
        startingCityPlaceId: startingCity ? startingCity.placeId : undefined,
        endingCity:
          tripType === "road_trip"
            ? (finalEndingCity?.description || finalEndingCity?.name)
            : undefined,
        endingCityPlaceId:
          tripType === "road_trip" ? finalEndingCity?.placeId : undefined,
        stopsAlongWay:
          tripType === "road_trip" && stopsAlongWay.length > 0
            ? stopsAlongWay.map((s) => s.description || s.name)
            : undefined,
        stopsAlongWayPlaceIds:
          tripType === "road_trip" && stopsAlongWay.length > 0
            ? stopsAlongWay.map((s) => s.placeId)
            : undefined,
        mustVisit: mustVisit.map(toStoredMustVisit),
        excludedLocations: excludedLocations.length > 0 ? excludedLocations : undefined,
        excludedStyles: excludedStyles.length > 0 ? excludedStyles : undefined,
        preferences: {
          budget: budget ? parseFloat(budget.replace(/[^0-9.]/g, "")) : undefined,
          pace: pacing,
          tripStyles: Array.from(new Set([
            ...selectedStyles,
            ...(tripStyle ? [tripStyle] : []),
          ])),
          styles: Array.from(new Set([
            ...selectedStyles,
            ...(tripStyle ? [tripStyle] : []),
          ])),
          roundTrip: tripType === "road_trip" ? isRoundTrip : false,
          detourKm: parsedDetourKm,
          maxOffPathMiles: Math.round(parsedDetourKm / 1.60934),
          preferredAirline:
            tripType === "destination" && preferredAirline ? preferredAirline : undefined,
          accommodations: selectedAccommodations.length > 0 ? selectedAccommodations : undefined,
          activities: selectedActivities.length > 0 ? selectedActivities : undefined,
          activityRequests: activityRequests.trim() || undefined,
          accommodationRequests: accommodationRequests.trim() || undefined,
          dailyDrivingDistance:
            tripType === "road_trip" && dailyDrivingDistance
              ? parseFloat(dailyDrivingDistance)
              : undefined,
          excludedLocations: excludedLocations.length > 0 ? excludedLocations : undefined,
          excludedStyles: excludedStyles.length > 0 ? excludedStyles : undefined,
          suggestHotels,
          suggestTransport,
        },
      };

      if (tripType === "road_trip") {
        // Every stop and the whole route are independent checks: asked side by side, reported in the same order.
        const [stopChecks, fullRoute] = await Promise.all([
          Promise.all(
            stopsAlongWay.map((stop) => checkStopAvailability(stop, startingCity, finalEndingCity, isRoundTrip))
          ),
          checkRoadTripRoute(startingCity, finalEndingCity, stopsAlongWay, isRoundTrip),
        ]);
        // Each check sets the route error as it finishes; show the one that decides, as checking in turn would.
        const failedStop = stopChecks.find((check) => !check.valid);
        setRouteError(failedStop ? failedStop.error ?? null : fullRoute.valid ? null : fullRoute.error ?? null);
        for (const check of stopChecks) {
          if (!check.valid) {
            const msg = check.error || "This trip has no available routes between the selected destinations.";
            setFieldErrors({
              stopsAlongWay: msg,
              general: msg,
            });
            setCurrentStep(1);
            setIsSubmitting(false);
            window.scrollTo({ top: 0, behavior: "smooth" });
            return;
          }
        }

        if (!fullRoute.valid) {
          const msg = fullRoute.error || "This trip has no available routes between the selected destinations.";
          setFieldErrors({
            endingCity: msg,
            general: msg,
          });
          setCurrentStep(1);
          setIsSubmitting(false);
          window.scrollTo({ top: 0, behavior: "smooth" });
          return;
        }
      }

      setCreationStage("creating");
      const created = await createTrip(payload, token);
      const tripId = created.id;

      // For road trips, verify that a drivable route is available between destinations before
      // sending the trip to the recommendation system / navigating to the loading screen.
      if (tripType === "road_trip") {
        try {
          const route = await getTripRoute(tripId, token);
          saveSharedTripWorkspace(tripId, { routeData: route }); // the planner draws it without asking again
        } catch (routeErr: unknown) {
          try {
            await deleteTrip(tripId, token);
          } catch {
            // Ignore cleanup failure
          }
          throw routeErr;
        }
      }

      // Generate the plan here and hand it to the planner, so it opens with the whole itinerary at once (it
      // refreshes it in the background for anything still coming in, like late weather or photos). A trip
      // whose plan can't be made is removed again, so fixing the form and resubmitting doesn't leave a copy.
      setCreationStage("planning");
      try {
        const { plan } = await generateAndGetPlan(tripId, token);
        saveSharedTripWorkspace(tripId, workspaceFromPlan(created, plan));
      } catch (genErr: unknown) {
        try {
          await deleteTrip(tripId, token);
        } catch {
          // Ignore cleanup failure
        }
        throw genErr;
      }

      // Save draft trip to localStorage for client-side persistence
      const destinationSummary =
        tripType === "destination"
          ? (primaryDestination?.name || "")
          : startingCity && finalEndingCity
            ? `${startingCity.name} → ${finalEndingCity.name}`
            : (startingCity?.name || finalEndingCity?.name || "");

      const draftTrip = {
        id: tripId,
        userId: user.uid,
        name: tripName.trim(),
        type: tripType,
        destination: destinationSummary,
        imageUrl: created.imageUrl || null,
        imageCredit: created.imageCredit || null,
        imageCreditUrl: created.imageCreditUrl || null,
        roundTrip: tripType === "road_trip" ? isRoundTrip : false,
        isRoundTrip: tripType === "road_trip" ? isRoundTrip : false,
        isPublic: false,
        isSharedOnHomepage: false,
        sharedUserIds: [],
        stops: recommenderStops,
        primaryDestination: tripType === "destination" ? primaryDestination?.name : undefined,
        primaryDestinationPlaceId: tripType === "destination" ? primaryDestination?.placeId : undefined,
        additionalStops:
          tripType === "destination" ? additionalStops.map((s) => s.name) : undefined,
        additionalStopPlaceIds:
          tripType === "destination" ? additionalStops.map((s) => s.placeId) : undefined,
        startingCity: startingCity?.name,
        startingCityPlaceId: startingCity?.placeId,
        endingCity: tripType === "road_trip" ? finalEndingCity?.name : undefined,
        endingCityPlaceId: tripType === "road_trip" ? finalEndingCity?.placeId : undefined,
        stopsAlongWay:
          tripType === "road_trip" ? stopsAlongWay.map((s) => s.name) : undefined,
        stopsAlongWayPlaceIds:
          tripType === "road_trip" ? stopsAlongWay.map((s) => s.placeId) : undefined,
        detourKm: parsedDetourKm,
        maxOffPathMiles: Math.round(parsedDetourKm / 1.60934),
        preferredAirline: tripType === "destination" ? preferredAirline : undefined,
        dailyDrivingDistance: tripType === "road_trip" ? dailyDrivingDistance : undefined,
        departureDate,
        returnDate,
        style: tripStyle,
        styles: Array.from(new Set([
          ...(tripStyle ? [tripStyle] : []),
          ...(profile?.preferences?.styles ?? []),
        ])),
        budget,
        pacing,
        accommodation: selectedAccommodations,
        accommodationRequests,
        activities: selectedActivities,
        activityRequests,
        mustVisit,
        createdAt: new Date().toISOString(),
      };

      if (typeof window !== "undefined") {
        const existing = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
        localStorage.setItem("waypoint_trips", JSON.stringify([draftTrip, ...existing]));
        persistTripDatesToStorage(tripId, departureDate, returnDate);
      }

      setCreationStage("opening");
      router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
    } catch (err: unknown) {
      setIsSubmitting(false);
      setCreationStage(null);
      let errorMsg = "Failed to create trip. Please check your fields and try again.";
      let errorField: string | undefined = undefined;

      if (err instanceof ApiError) {
        if (err.status === 401 || err.code === "MISSING_TOKEN" || err.code === "INVALID_TOKEN") {
          errorMsg = "You must be logged in to create a trip. Please sign in and try again.";
        } else if (err.status === 403 || err.code === "PROFILE_INCOMPLETE") {
          errorMsg = "Your profile is incomplete. Please finish signing up.";
        } else if (err.code === "ROUTE_NOT_DRIVABLE" || err.code === "ROUTE_NOT_COMPUTABLE") {
          errorMsg =
            err.message ||
            (tripType === "destination"
              ? "The selected destination is invalid or cannot be reached. Please choose a valid destination."
              : "This trip has no available routes between the selected destinations.");
          if (tripType === "destination") {
            errorField = errorMsg.toLowerCase().includes("starting city")
              ? "startingCity"
              : "primaryDestination";
          } else {
            errorField = "endingCity";
          }
        } else {
          errorMsg = err.message;
        }
        if (!errorField && err.field) {
          errorField =
            err.field === "stops"
              ? tripType === "destination"
                ? "primaryDestination"
                : "endingCity"
              : err.field;
        }
      } else if (err instanceof Error) {
        errorMsg = err.message;
      }

      const nextErrors: FieldErrors = { general: errorMsg };
      if (errorField) {
        (nextErrors as Record<string, string>)[errorField] = errorMsg;
        if (
          [
            "name",
            "primaryDestination",
            "startingCity",
            "endingCity",
            "departureDate",
            "returnDate",
            "budget",
            "detourKm",
            "maxOffPathMiles",
          ].includes(errorField)
        ) {
          setCurrentStep(1);
        }
      }
      setFieldErrors(nextErrors);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  // Formatting helpers for Review step
  function formatDatesDisplay(): string {
    if (!departureDate && !returnDate) return "—";
    if (departureDate && !returnDate) return `${departureDate} → —`;
    if (!departureDate && returnDate) return `— → ${returnDate}`;
    return `${departureDate} → ${returnDate}`;
  }

  function formatBudgetDisplay(): string {
    if (!budget.trim()) return "—";
    const cleaned = budget.replace(/[^0-9.]/g, "");
    const num = parseFloat(cleaned);
    if (isNaN(num)) return `$${budget}`;
    return `$${num.toLocaleString()}`;
  }

  const stepsList = [
    { number: 1, label: "Trip Basics" },
    { number: 2, label: "Accommodation" },
    { number: 3, label: "Activities & Styles" },
    { number: 4, label: "Review" },
  ];

  if (isEditing && !editingTrip) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-4 p-6 text-center">
        {editLoadError ? (
          <>
            <p role="alert" className="text-sm text-(color:--color-error) max-w-sm">{editLoadError}</p>
            <button
              type="button"
              onClick={() => router.push(editTripId ? `/trip-planning?id=${encodeURIComponent(editTripId)}` : "/trips")}
              className="px-4 py-2 rounded-lg border border-(color:--color-border) bg-(color:--color-surface) text-sm text-(color:--color-text-primary) hover:bg-(color:--color-background)"
            >
              Back to the trip
            </button>
          </>
        ) : (
          <p role="status" aria-live="polite" className="text-sm text-(color:--color-text-secondary)">Loading your trip…</p>
        )}
      </div>
    );
  }

  return (
    <div className="flex-1 text-(color:--color-text-primary) antialiased flex flex-col font-sans selection:bg-(color:--color-accent)/20 selection:text-(color:--color-accent)">
      {/* Top Header & Stepper */}
      <header className="w-full bg-(color:--color-background) border-b border-(color:--color-border) sticky top-16 z-30">
        <div className="wp-container py-4 sm:py-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          {/* Back link & Title */}
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleBack}
              className="inline-flex items-center gap-1.5 text-xs sm:text-sm font-medium text-(color:--color-text-secondary) hover:text-(color:--color-text-primary) transition-colors"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 19l-7-7m0 0l7-7m-7 7h18" />
              </svg>
              <span>Back</span>
            </button>
            <span className="text-(color:--color-border)">|</span>
            <span className="font-display text-lg sm:text-xl text-(color:--color-text-primary) tracking-tight">
              {isEditing ? "Edit & Regenerate" : "Plan Your Trip"}
            </span>
          </div>

          {/* Stepper */}
          <div className="flex items-center justify-center flex-1 max-w-md mx-auto md:mx-0">
            <div className="flex items-center w-full justify-between relative">
              {/* Connecting progress lines background */}
              <div className="absolute top-4 left-6 right-6 h-0.5 bg-(color:--color-surface-muted) -z-0" />
              <div
                className="absolute top-4 left-6 h-0.5 bg-(color:--color-accent) transition-all duration-300 -z-0"
                style={{
                  width: `${((Math.min(currentStep, 4) - 1) / 3) * 100}%`,
                  maxWidth: "calc(100% - 3rem)",
                }}
              />

              {stepsList.map((step) => {
                const isCompleted = currentStep > step.number;
                const isActive = currentStep === step.number;

                return (
                  <div
                    key={step.number}
                    className="flex flex-col items-center relative z-10 cursor-pointer group"
                    onClick={() => {
                      if (step.number < currentStep) {
                        setFieldErrors({});
                        setCurrentStep(step.number);
                      } else if (step.number > currentStep) {
                        if (currentStep === 1) {
                          const errors = validateStep1();
                          if (Object.keys(errors).length > 0) {
                            setFieldErrors(errors);
                            window.scrollTo({ top: 0, behavior: "smooth" });
                            return;
                          }
                        }
                        setFieldErrors({});
                        setCurrentStep(step.number);
                      }
                    }}
                  >
                    <div
                      className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-semibold transition-all duration-200 ${isCompleted
                        ? "bg-(color:--color-accent) text-(color:--color-on-accent) shadow-xs"
                        : isActive
                          ? "bg-(color:--color-accent) text-(color:--color-on-accent) ring-4 ring-(color:--color-focus)/15 shadow-xs"
                          : "bg-(color:--color-surface) border border-(color:--color-border) text-(color:--color-text-secondary) group-hover:border-(color:--color-border-strong)"
                        }`}
                    >
                      {isCompleted ? (
                        <svg className="w-4 h-4 text-(color:--color-on-accent)" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" />
                        </svg>
                      ) : (
                        step.number
                      )}
                    </div>
                    <span
                      className={`mt-1.5 text-[11px] sm:text-xs transition-colors whitespace-nowrap ${isActive
                        ? "font-semibold text-(color:--color-accent)"
                        : isCompleted
                          ? "font-medium text-(color:--color-accent)/90"
                          : "text-(color:--color-text-secondary) font-normal"
                        }`}
                    >
                      {step.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="wp-container wp-container--narrow flex-1 py-8 sm:py-12 flex flex-col justify-center">
        <div className="bg-(color:--color-surface) rounded-2xl border border-(color:--color-border) shadow-xs p-6 sm:p-10 transition-all">
          {/* Unauthenticated Alert Banner */}
          {!authLoading && !currentUser && (
            <div className="mb-6 p-4 rounded-xl border border-(color:--color-sun) bg-(color:--color-warning-subtle)/70 text-(color:--color-warning) flex flex-col sm:flex-row sm:items-center justify-between gap-3 animate-in fade-in shadow-xs">
              <div className="flex items-center gap-2.5">
                <svg className="w-5 h-5 text-(color:--color-accent) shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                </svg>
                <div>
                  <p className="text-sm font-semibold text-(color:--color-text-primary)">Sign in required to save</p>
                  <p className="text-xs text-(color:--color-text-secondary)">You must be logged in to create and save a trip to your account.</p>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <Link
                  href="/login"
                  className="inline-flex items-center justify-center px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-(color:--color-accent) text-(color:--color-on-accent) hover:bg-(color:--color-accent-hover) transition-colors shadow-xs"
                >
                  Log In
                </Link>
                <Link
                  href="/register"
                  className="inline-flex items-center justify-center px-3.5 py-1.5 text-xs font-semibold rounded-lg border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) hover:bg-(color:--color-background) transition-colors"
                >
                  Sign Up
                </Link>
              </div>
            </div>
          )}

          {/* General Form Error */}
          {fieldErrors.general && (
            <div className="mb-6 p-3.5 bg-(color:--color-error-subtle) border border-(color:--color-error) text-(color:--color-error) text-xs sm:text-sm rounded-xl flex items-center gap-2 animate-in fade-in">
              <span>⚠️</span>
              <span className="font-medium">{fieldErrors.general}</span>
            </div>
          )}

          {/* STEP 1: TRIP BASICS */}
          {currentStep === 1 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-display text-2xl sm:text-3xl font-normal text-(color:--color-text-primary) tracking-tight">
                  Trip Basics
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                  Start with the essentials — you can refine everything later.
                </p>
              </div>

              {isEditing && (
                <p className="rounded-xl border border-(color:--color-accent)/40 bg-(color:--color-surface) px-3.5 py-3 text-xs sm:text-sm text-(color:--color-accent) leading-relaxed">
                  You&apos;re editing <span className="font-semibold">{editingTrip?.name}</span>. Change the dates, budget,
                  style, pace, off-path distance or must-visit places, then save to regenerate its itinerary. The trip
                  type and places stay as they are; make a new trip to go somewhere else. Saving replaces any changes
                  you made to the itinerary by hand.
                </p>
              )}


              {/* Trip Type */}
              <div>
                <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2.5">
                  Trip Type
                </label>
                <div className="grid grid-cols-2 gap-3.5">
                  <button
                    type="button"
                    disabled={isEditing && tripType !== "destination"}
                    onClick={() => {
                      if (isEditing) return;
                      if (tripType !== "destination") setDetourKm(String(OFF_PATH_LIMITS.destination.default));
                      setTripType("destination");
                      setIsRoundTrip(false);
                      setFieldErrors({});
                    }}
                    className={`flex items-center justify-center gap-2.5 py-3 px-4 rounded-xl border text-sm font-medium transition-all ${tripType === "destination"
                      ? "border-(color:--color-accent) bg-(color:--color-surface) text-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                      : "border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary) hover:border-(color:--color-border) hover:bg-(color:--color-background)/50"
                      }`}
                  >
                    <svg className="w-4 h-4 text-current" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth={1.8}
                        d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"
                      />
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.8} d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
                    </svg>
                    <span>Destination Trip</span>
                  </button>

                  <button
                    type="button"
                    disabled={isEditing && tripType !== "road_trip"}
                    onClick={() => {
                      if (isEditing) return;
                      if (tripType !== "road_trip") setDetourKm(String(OFF_PATH_LIMITS.road_trip.default));
                      setTripType("road_trip");
                      setFieldErrors({});
                    }}
                    className={`flex items-center justify-center gap-2.5 py-3 px-4 rounded-xl border text-sm font-medium transition-all ${tripType === "road_trip"
                      ? "border-(color:--color-accent) bg-(color:--color-surface) text-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                      : "border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary) hover:border-(color:--color-border) hover:bg-(color:--color-background)/50"
                      }`}
                  >
                    <svg className="w-4 h-4 text-current" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth={1.8}
                        d="M8 17a2 2 0 100-4 2 2 0 000 4zm8 0a2 2 0 100-4 2 2 0 000 4zM4 17h1m10 0h1m2 0h2a1 1 0 001-1v-4a1 1 0 00-.293-.707l-3.414-3.414A1 1 0 0014.586 7H5a2 2 0 00-2 2v7a1 1 0 001 1h1"
                      />
                    </svg>
                    <span>Road Trip</span>
                  </button>
                </div>
              </div>

              {/* Trip Name */}
              <div>
                <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                  Trip Name <span className="text-(color:--color-error)">*</span>
                </label>
                <input
                  type="text"
                  value={tripName}
                  onChange={(e) => {
                    setTripName(e.target.value);
                    if (fieldErrors.name) {
                      setFieldErrors((prev) => ({ ...prev, name: undefined, general: undefined }));
                    }
                  }}
                  placeholder='e.g. "Summer in Spain"'
                  className={`w-full rounded-lg border bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none transition-all ${
                    fieldErrors.name
                      ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                      : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20"
                  }`}
                />
                {fieldErrors.name && (
                  <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
                    <span>⚠️</span>
                    <span>{fieldErrors.name}</span>
                  </p>
                )}
              </div>

              {/* Destination Trip: Departure City, Primary Destination, Airline & Additional Stops */}
              {tripType === "destination" ? (
                <div className="space-y-5">
                  <fieldset disabled={isEditing} className="contents">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <LocationPicker
                        id="starting-city-dest"
                        label="Starting City"
                        required
                        value={startingCity}
                        onQueryChange={setStartingCityQuery}
                        onChange={(place) => {
                          setStartingCity(place);
                          if (fieldErrors.startingCity) {
                            setFieldErrors((prev) => ({ ...prev, startingCity: undefined, general: undefined }));
                          }
                        }}
                        placeholder="e.g. New York, NY"
                        error={fieldErrors.startingCity}
                        helperText="Departure city (used for flight route & travel planning)"
                      />
                      {isLocationExcluded(startingCity, excludedLocations) && (
                        <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                          <span>⚠️</span>
                          <span>Note: You have this location on your do not suggest list.</span>
                        </p>
                      )}
                    </div>

                    <div>
                      <LocationPicker
                        id="primary-destination"
                        label="Destination"
                        required
                        value={primaryDestination}
                        onQueryChange={setPrimaryDestinationQuery}
                        onChange={(place) => {
                          setPrimaryDestination(place);
                          if (fieldErrors.primaryDestination) {
                            setFieldErrors((prev) => ({ ...prev, primaryDestination: undefined, general: undefined }));
                          }
                        }}
                        placeholder="e.g. Barcelona, Spain"
                        error={fieldErrors.primaryDestination}
                        helperText="Primary destination for stay, sights & activities"
                      />
                      {isLocationExcluded(primaryDestination, excludedLocations) && (
                        <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                          <span>⚠️</span>
                          <span>Note: You have this location on your do not suggest list.</span>
                        </p>
                      )}
                    </div>
                  </div>
                  </fieldset>

                  {/* Travel (Flight) Suggestions Toggle */}
                  <div className="space-y-1.5 pt-6 border-t border-(color:--color-border)">
                    <div className="flex items-center justify-between p-3.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50">
                      <div>
                        <div className="text-xs sm:text-sm font-medium text-(color:--color-text-primary) flex items-center gap-1.5">
                          <span>✈️</span>
                          <span>Travel (Flight) Suggestions</span>
                        </div>
                        <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">
                          {suggestTransport
                            ? "Suggest flight bookings and transit routes for this trip"
                            : "Flight and travel suggestions disabled (if you already have travel planned)"}
                        </div>
                      </div>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={suggestTransport}
                        onClick={() => {
                          userEditedTransport.current = true;
                          setSuggestTransportAutoFilled(false);
                          setSuggestTransport(!suggestTransport);
                        }}
                        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${
                          suggestTransport ? "bg-(color:--color-accent)" : "bg-(color:--color-border)"
                        }`}
                      >
                        <span
                          className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-(color:--color-surface) shadow-xs ring-0 transition duration-200 ease-in-out ${
                            suggestTransport ? "translate-x-5" : "translate-x-0"
                          }`}
                        />
                      </button>
                    </div>
                    {suggestTransportAutoFilled && (
                      <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                        <span>✨</span>
                        <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                      </p>
                    )}
                  </div>

                  {/* Preferred Airline Selection (Destination trips only) */}
                  <div className={!suggestTransport ? "opacity-60" : ""}>
                    <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                      Preferred Airline
                    </label>
                    <select
                      value={preferredAirline}
                      disabled={!suggestTransport}
                      onChange={(e) => {
                        userEditedAirline.current = true;
                        setAirlineAutoFilled(false);
                        setPreferredAirline(e.target.value);
                      }}
                      className="w-full rounded-lg border border-(color:--color-border) bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20 focus:outline-none transition-all disabled:bg-(color:--color-surface-muted) disabled:text-(color:--color-text-secondary)"
                    >
                      {AIRLINE_OPTIONS.map((airline) => (
                        <option key={airline.value} value={airline.value}>
                          {airline.label}
                        </option>
                      ))}
                    </select>
                    {!suggestTransport ? (
                      <p className="mt-1 text-[11px] text-(color:--color-warning) font-medium">
                        Flight suggestions disabled for this trip.
                      </p>
                    ) : airlineAutoFilled ? (
                      <p className="text-[11px] text-(color:--color-accent) mt-1.5 flex items-center gap-1 font-medium">
                        <span>✨</span>
                        <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                      </p>
                    ) : (
                      <p className="mt-1 text-[11px] text-(color:--color-text-secondary)">
                        Specify an airline preference for flight discovery and booking.
                      </p>
                    )}
                  </div>

                  <OffPathDistanceField
                    tripType="destination"
                    value={detourKm}
                    onChange={onOffPathChange}
                    error={fieldErrors.detourKm}
                    placeName={primaryDestination?.name}
                  />

                  <fieldset disabled={isEditing} className="contents">
                  <LocationMultiPicker
                    label="Additional Stops"
                    placeholder="Search another stop..."
                    places={additionalStops}
                    onAddPlace={(place) => setAdditionalStops((prev) => [...prev, place])}
                    onRemovePlace={(placeId) =>
                      setAdditionalStops((prev) => prev.filter((p) => p.placeId !== placeId))
                    }
                  />
                  {additionalStops.some((s) => isLocationExcluded(s, excludedLocations)) && (
                    <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                      <span>⚠️</span>
                      <span>
                        Note: You have{" "}
                        {additionalStops
                          .filter((s) => isLocationExcluded(s, excludedLocations))
                          .map((s) => s.name)
                          .join(", ")}{" "}
                        on your do not suggest list.
                      </span>
                    </p>
                  )}
                  </fieldset>
                </div>
              ) : (
                /* Road Trip: Starting City, Ending City, Stops Along The Way, Detour & Daily Driving */
                <div className="space-y-5">
                  <fieldset disabled={isEditing} className="contents">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <LocationPicker
                        id="starting-city"
                        label="Starting City"
                        required
                        value={startingCity}
                        onQueryChange={setStartingCityQuery}
                        onChange={async (place) => {
                          setStartingCity(place);
                          setFieldErrors((prev) => ({ ...prev, startingCity: undefined, general: undefined }));
                          if (place && tripType === "road_trip") {
                            const effectiveEnd = isRoundTrip ? place : endingCity;
                            if (effectiveEnd || stopsAlongWay.length > 0) {
                              const res = await checkRoadTripRoute(place, effectiveEnd, stopsAlongWay, isRoundTrip);
                              if (!res.valid) {
                                setFieldErrors((prev) => ({
                                  ...prev,
                                  endingCity: res.error,
                                  general: res.error,
                                }));
                              } else {
                                setFieldErrors((prev) => ({
                                  ...prev,
                                  endingCity: undefined,
                                  stopsAlongWay: undefined,
                                  general: prev.general === routeError ? undefined : prev.general,
                                }));
                              }
                            }
                            for (const stop of stopsAlongWay) {
                              const stopCheck = await checkStopAvailability(stop, place, endingCity, isRoundTrip);
                              if (!stopCheck.valid) {
                                const msg = stopCheck.error || "This trip has no available routes between the selected destinations.";
                                setFieldErrors((prev) => ({
                                  ...prev,
                                  stopsAlongWay: msg,
                                  general: msg,
                                }));
                                break;
                              }
                            }
                          }
                        }}
                        placeholder="e.g. Nashville, TN"
                        error={fieldErrors.startingCity}
                        helperText="Starting city for your road trip"
                      />
                      {isLocationExcluded(startingCity, excludedLocations) && (
                        <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                          <span>⚠️</span>
                          <span>Note: You have this location on your do not suggest list.</span>
                        </p>
                      )}
                    </div>

                    <div>
                      <LocationPicker
                        id="ending-city"
                        label="Ending City"
                        required={!isRoundTrip}
                        disabled={isRoundTrip}
                        value={isRoundTrip ? startingCity : endingCity}
                        onQueryChange={setEndingCityQuery}
                        onChange={async (place) => {
                          setEndingCity(place);
                          setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
                          if (place && startingCity && tripType === "road_trip") {
                            const res = await checkRoadTripRoute(startingCity, place, stopsAlongWay, isRoundTrip);
                            if (!res.valid) {
                              setFieldErrors((prev) => ({
                                ...prev,
                                endingCity: res.error,
                                general: res.error,
                              }));
                            } else {
                              setFieldErrors((prev) => ({
                                ...prev,
                                endingCity: undefined,
                                stopsAlongWay: undefined,
                                general: prev.general === routeError ? undefined : prev.general,
                              }));
                            }
                            for (const stop of stopsAlongWay) {
                              const stopCheck = await checkStopAvailability(stop, startingCity, place, isRoundTrip);
                              if (!stopCheck.valid) {
                                const msg = stopCheck.error || "This trip has no available routes between the selected destinations.";
                                setFieldErrors((prev) => ({
                                  ...prev,
                                  stopsAlongWay: msg,
                                  general: msg,
                                }));
                                break;
                              }
                            }
                          }
                        }}
                        placeholder={isRoundTrip ? "Same as starting city (Round Trip)" : "e.g. New Orleans, LA"}
                        error={fieldErrors.endingCity}
                        helperText={isRoundTrip ? "Automatic for round trips" : "Ending city for your road trip"}
                      />
                      {!isRoundTrip && isLocationExcluded(endingCity, excludedLocations) && (
                        <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                          <span>⚠️</span>
                          <span>Note: You have this location on your do not suggest list.</span>
                        </p>
                      )}
                    </div>
                  </div>

                  <LocationMultiPicker
                    label="Stops Along the Way"
                    placeholder="Search waypoint or attraction..."
                    places={stopsAlongWay}
                    error={fieldErrors.stopsAlongWay}
                    candidateError={stopCandidateError}
                    isLoading={isValidatingRoute}
                    onCandidateChange={async (place) => {
                      if (!place || tripType !== "road_trip") {
                        setStopCandidateError(null);
                        return;
                      }
                      const res = await checkStopAvailability(
                        place,
                        startingCity,
                        endingCity,
                        isRoundTrip,
                      );
                      if (!res.valid) {
                        setStopCandidateError(res.error || "This trip has no available routes between the selected destinations.");
                      } else {
                        setStopCandidateError(null);
                      }
                    }}
                    onAddPlace={async (place) => {
                      if (tripType === "road_trip") {
                        const res = await checkStopAvailability(
                          place,
                          startingCity,
                          endingCity,
                          isRoundTrip,
                        );
                        if (!res.valid) {
                          const msg = res.error || "This trip has no available routes between the selected destinations.";
                          setStopCandidateError(msg);
                          setFieldErrors((prev) => ({
                            ...prev,
                            stopsAlongWay: msg,
                            general: msg,
                          }));
                          return;
                        }
                      }
                      setStopCandidateError(null);
                      setStopsAlongWay((prev) => [...prev, place]);
                      setFieldErrors((prev) => ({
                        ...prev,
                        stopsAlongWay: undefined,
                        endingCity: undefined,
                        general: prev.general === routeError ? undefined : prev.general,
                      }));
                    }}
                    onRemovePlace={async (placeId) => {
                      const remaining = stopsAlongWay.filter((p) => p.placeId !== placeId);
                      setStopsAlongWay(remaining);
                      if (tripType === "road_trip") {
                        const effectiveEnd = isRoundTrip ? startingCity : endingCity;
                        const res = await checkRoadTripRoute(
                          startingCity,
                          effectiveEnd,
                          remaining,
                          isRoundTrip,
                        );
                        if (res.valid) {
                          setFieldErrors((prev) => ({
                            ...prev,
                            stopsAlongWay: undefined,
                            endingCity: undefined,
                            general: prev.general === routeError ? undefined : prev.general,
                          }));
                        }
                      }
                    }}
                  />
                  {stopsAlongWay.some((s) => isLocationExcluded(s, excludedLocations)) && (
                    <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-1.5 mt-1.5 flex items-center gap-1.5 font-medium">
                      <span>⚠️</span>
                      <span>
                        Note: You have{" "}
                        {stopsAlongWay
                          .filter((s) => isLocationExcluded(s, excludedLocations))
                          .map((s) => s.name)
                          .join(", ")}{" "}
                        on your do not suggest list.
                      </span>
                    </p>
                  )}

                  </fieldset>
                  <OffPathDistanceField
                    tripType="road_trip"
                    value={detourKm}
                    onChange={onOffPathChange}
                    error={fieldErrors.detourKm}
                  />

                  {/* Daily Driving Distance (Miles, Road Trip only) */}
                  <div className="p-3.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-xs sm:text-sm font-medium text-(color:--color-text-primary)">
                          Daily Driving Distance
                        </div>
                        <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">
                          Target driving distance per day between stops
                        </div>
                      </div>
                      <span className="text-xs font-semibold text-(color:--color-accent) bg-(color:--color-surface) px-2.5 py-1 rounded-md border border-(color:--color-border)">
                        {dailyDrivingDistance ? `${dailyDrivingDistance} miles` : "300 miles"}
                      </span>
                    </div>
                    <div className="flex items-center gap-3 pt-1">
                      <input
                        type="range"
                        min="50"
                        max="800"
                        step="25"
                        value={dailyDrivingDistance || "300"}
                        onChange={(e) => setDailyDrivingDistance(e.target.value)}
                        className="flex-1 accent-(color:--color-accent) h-1.5 bg-(color:--color-surface-muted) rounded-lg cursor-pointer"
                      />
                      <div className="relative w-24 shrink-0">
                        <input
                          type="number"
                          min="50"
                          max="1500"
                          value={dailyDrivingDistance}
                          onChange={(e) => setDailyDrivingDistance(e.target.value)}
                          placeholder="300"
                          className="w-full rounded-lg border border-(color:--color-border) bg-(color:--color-surface) px-2.5 py-1 text-center text-xs font-medium text-(color:--color-text-primary) focus:outline-none focus:border-(color:--color-accent) focus:ring-1 focus:ring-(color:--color-focus) [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                        />
                        <span className="absolute right-2 top-1.5 text-[10px] text-(color:--color-text-secondary) pointer-events-none">mi</span>
                      </div>
                    </div>
                    <div className="flex justify-between text-[10px] text-(color:--color-text-secondary) px-0.5">
                      <span>100 mi (relaxed)</span>
                      <span>300 mi (standard)</span>
                      <span>600+ mi (endurance)</span>
                    </div>
                  </div>
                </div>
              )}

              {/* Round Trip Toggle (Road Trip Only) */}
              {tripType === "road_trip" && (
                <div className="flex items-center justify-between p-3.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50">
                  <div>
                    <div className="text-xs sm:text-sm font-medium text-(color:--color-text-primary)">Round Trip</div>
                    <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">
                      End your road trip back in your starting city
                    </div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={isRoundTrip}
                    disabled={isEditing}
                    onClick={async () => {
                      const next = !isRoundTrip;
                      setIsRoundTrip(next);
                      if (next && startingCity && !endingCity) {
                        setEndingCity(startingCity);
                        if (fieldErrors.endingCity) {
                          setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
                        }
                      }
                      if (tripType === "road_trip" && startingCity) {
                        const effectiveEnd = next ? startingCity : (endingCity || startingCity);
                        const res = await checkRoadTripRoute(startingCity, effectiveEnd, stopsAlongWay, next);
                        if (!res.valid) {
                          setFieldErrors((prev) => ({
                            ...prev,
                            endingCity: res.error,
                            general: res.error,
                          }));
                        } else {
                          setFieldErrors((prev) => ({
                            ...prev,
                            endingCity: undefined,
                            stopsAlongWay: undefined,
                            general: prev.general === routeError ? undefined : prev.general,
                          }));
                        }
                      }
                    }}
                    className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${isRoundTrip ? "bg-(color:--color-accent)" : "bg-(color:--color-border)"
                      }`}
                  >
                    <span
                      className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-(color:--color-surface) shadow-xs ring-0 transition duration-200 ease-in-out ${isRoundTrip ? "translate-x-5" : "translate-x-0"
                        }`}
                    />
                  </button>
                </div>
              )}

              {/* Locations to Not Suggest */}
              <div className="p-4 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 space-y-3">
                <div>
                  <div className="flex items-center gap-1.5 text-xs sm:text-sm font-medium text-(color:--color-text-primary)">
                    <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-(color:--color-text-secondary) shrink-0">
                      <path d="M4 4l8 8M12 4l-8 8" />
                    </svg>
                    <span>Locations to Not Suggest</span>
                  </div>
                  <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5">
                    Places or cities Waypoint should avoid suggesting as detours or stops for this trip
                  </div>
                </div>
                <LocationMultiPicker
                  label="Excluded Locations"
                  placeholder="Search places or cities to avoid suggesting..."
                  places={excludedLocations}
                  onAddPlace={(place) => {
                    userEditedExcludedLocations.current = true;
                    setExcludedLocationsAutoFilled(false);
                    if (!excludedLocations.some((p) => p.placeId === place.placeId)) {
                      setExcludedLocations((prev) => [...prev, place]);
                    }
                  }}
                  onRemovePlace={(placeId) => {
                    userEditedExcludedLocations.current = true;
                    setExcludedLocationsAutoFilled(false);
                    setExcludedLocations((prev) => prev.filter((p) => p.placeId !== placeId));
                  }}
                />
                {excludedLocationsAutoFilled && (
                  <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                    <span>✨</span>
                    <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                  </p>
                )}
              </div>

              {/* Departure & Return Dates */}
              <div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                      Departure Date <span className="text-(color:--color-error)">*</span>
                    </label>
                    <input
                      type="date"
                      value={departureDate}
                      onChange={(e) => {
                        const nextStart = e.target.value;
                        setDepartureDate(nextStart);
                        const today = getTodayDateString();
                        let nextStartErr: string | undefined = undefined;
                        let nextEndErr: string | undefined = undefined;
                        if (nextStart && nextStart < today) {
                          nextStartErr = "Departure date cannot be in the past.";
                        }
                        if (returnDate) {
                          if (returnDate < today) {
                            nextEndErr = "Return date cannot be in the past.";
                          } else if (nextStart && returnDate < nextStart) {
                            nextEndErr = "Return date cannot be earlier than departure date.";
                          } else if (nextStart) {
                            const days = tripDayCount(nextStart, returnDate);
                            if (days != null && days > 30) {
                              nextEndErr = "Trips are limited to at most 30 days.";
                            }
                          }
                        }
                        setFieldErrors((prev) => ({
                          ...prev,
                          departureDate: nextStartErr,
                          returnDate: nextEndErr,
                          general: undefined,
                        }));
                      }}
                      className={`w-full rounded-lg border bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none transition-all ${
                        fieldErrors.departureDate
                          ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                          : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20"
                      }`}
                    />
                    {fieldErrors.departureDate && (
                      <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.departureDate}</span>
                      </p>
                    )}
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                      Return Date <span className="text-(color:--color-error)">*</span>
                    </label>
                    <input
                      type="date"
                      value={returnDate}
                      onChange={(e) => {
                        const nextEnd = e.target.value;
                        setReturnDate(nextEnd);
                        const today = getTodayDateString();
                        let nextEndErr: string | undefined = undefined;
                        if (nextEnd) {
                          if (nextEnd < today) {
                            nextEndErr = "Return date cannot be in the past.";
                          } else if (departureDate && nextEnd < departureDate) {
                            nextEndErr = "Return date cannot be earlier than departure date.";
                          } else if (departureDate) {
                            const days = tripDayCount(departureDate, nextEnd);
                            if (days != null && days > 30) {
                              nextEndErr = "Trips are limited to at most 30 days.";
                            }
                          }
                        }
                        setFieldErrors((prev) => ({
                          ...prev,
                          returnDate: nextEndErr,
                          general: undefined,
                        }));
                      }}
                      className={`w-full rounded-lg border bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none transition-all ${
                        fieldErrors.returnDate
                          ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                          : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20"
                      }`}
                    />
                    {fieldErrors.returnDate && (
                      <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.returnDate}</span>
                      </p>
                    )}
                  </div>
                </div>
              </div>

              {/* Total Budget */}
              <div>
                <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                  Total Budget <span className="text-(color:--color-error)">*</span>
                </label>
                <div className="relative">
                  <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center text-(color:--color-text-secondary) text-sm font-medium">
                    $
                  </span>
                  <input
                    type="text"
                    value={budget}
                    onChange={(e) => {
                      setBudget(e.target.value);
                      if (fieldErrors.budget) {
                        setFieldErrors((prev) => ({ ...prev, budget: undefined, general: undefined }));
                      }
                    }}
                    placeholder="e.g. 4500"
                    className={`w-full rounded-lg border bg-(color:--color-surface) pl-8 pr-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none transition-all ${
                      fieldErrors.budget
                        ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                        : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20"
                    }`}
                  />
                </div>
                {fieldErrors.budget ? (
                  <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
                    <span>⚠️</span>
                    <span>{fieldErrors.budget}</span>
                  </p>
                ) : (
                  <p className="text-[11px] text-(color:--color-text-secondary) mt-1.5 leading-snug">
                    For one traveler: {tripType === "road_trip" ? "fuel" : "your flight"}, food and activities. We
                    plan around it, picking cheaper places when needed. Hotels aren&apos;t included yet.
                  </p>
                )}
              </div>

              {/* Trip Pacing */}
              <div>
                <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2.5">
                  Trip Pacing
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      userEditedPacing.current = true;
                      setPacingAutoFilled(false);
                      setPacing("relaxed");
                    }}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "relaxed"
                      ? "border-(color:--color-accent) bg-(color:--color-surface) ring-1 ring-(color:--color-focus) shadow-xs"
                      : "border-(color:--color-border) bg-(color:--color-surface) hover:border-(color:--color-border)"
                      }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Relaxed</div>
                    <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">Few stops, lots of downtime</div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      userEditedPacing.current = true;
                      setPacingAutoFilled(false);
                      setPacing("moderate");
                    }}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "moderate"
                      ? "border-(color:--color-accent) bg-(color:--color-surface) ring-1 ring-(color:--color-focus) shadow-xs"
                      : "border-(color:--color-border) bg-(color:--color-surface) hover:border-(color:--color-border)"
                      }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Moderate</div>
                    <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">Balanced mix of activity and rest</div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      userEditedPacing.current = true;
                      setPacingAutoFilled(false);
                      setPacing("packed");
                    }}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "packed"
                      ? "border-(color:--color-accent) bg-(color:--color-surface) ring-1 ring-(color:--color-focus) shadow-xs"
                      : "border-(color:--color-border) bg-(color:--color-surface) hover:border-(color:--color-border)"
                      }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Packed</div>
                    <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">Maximize every day</div>
                  </button>
                </div>
                {pacingAutoFilled && (
                  <p className="text-[11px] text-(color:--color-accent) mt-2 flex items-center gap-1 font-medium">
                    <span>✨</span>
                    <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                  </p>
                )}
              </div>
            </div>
          )}

          {/* STEP 2: ACCOMMODATION */}
          {currentStep === 2 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-display text-2xl sm:text-3xl font-normal text-(color:--color-text-primary) tracking-tight">
                  Accommodation
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                  Where do you like to stay? Select all that apply.
                </p>
              </div>

              {/* Hotel & Accommodation Suggestions Toggle */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between p-3.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50">
                  <div>
                    <div className="text-xs sm:text-sm font-medium text-(color:--color-text-primary) flex items-center gap-1.5">
                      <span>🏨</span>
                      <span>Hotel & Accommodation Suggestions</span>
                    </div>
                    <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">
                      {suggestHotels
                        ? "Suggest hotels and places to stay for this trip"
                        : "Hotel suggestions disabled (if you already have lodging booked)"}
                    </div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={suggestHotels}
                    onClick={() => {
                      userEditedHotels.current = true;
                      setSuggestHotelsAutoFilled(false);
                      setSuggestHotels(!suggestHotels);
                    }}
                    className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${
                      suggestHotels ? "bg-(color:--color-accent)" : "bg-(color:--color-border)"
                    }`}
                  >
                    <span
                      className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-(color:--color-surface) shadow-xs ring-0 transition duration-200 ease-in-out ${
                        suggestHotels ? "translate-x-5" : "translate-x-0"
                      }`}
                    />
                  </button>
                </div>
                {suggestHotelsAutoFilled && (
                  <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                    <span>✨</span>
                    <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                  </p>
                )}
              </div>

              {/* Accommodation Options (only shown when hotel suggestions are enabled) */}
              {suggestHotels && (
                <>
                  {/* Accommodation Tag Pills */}
                  <div className="space-y-2">
                    {accommodationsAutoFilled && (
                      <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                        <span>✨</span>
                        <span>Pre-selected based on your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">accommodation preferences</Link></span>
                      </p>
                    )}
                    <div className="flex flex-wrap gap-2.5">
                      {ACCOMMODATION_OPTIONS.map((option) => {
                        const isSelected = selectedAccommodations.includes(option);
                        return (
                          <button
                            key={option}
                            type="button"
                            onClick={() => toggleAccommodation(option)}
                            className={`px-4 py-2 rounded-lg text-xs sm:text-sm font-medium border transition-all ${isSelected
                              ? "border-(color:--color-accent) bg-(color:--color-surface) text-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                              : "border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) hover:border-(color:--color-border) hover:bg-(color:--color-background)/50"
                              }`}
                          >
                            {option}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Specific Accommodation Requests */}
                  <div className="pt-2">
                    <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                      Any Specific Accommodation Requests?
                    </label>
                    <textarea
                      rows={4}
                      value={accommodationRequests}
                      onChange={(e) => setAccommodationRequests(e.target.value)}
                      placeholder="e.g. prefer ocean-facing rooms, need accessible facilities..."
                      className="w-full rounded-lg border border-(color:--color-border) bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20 transition-all resize-y"
                    />
                  </div>
                </>
              )}
            </div>
          )}

          {/* STEP 3: ACTIVITIES & STYLES */}
          {currentStep === 3 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-display text-2xl sm:text-3xl font-normal text-(color:--color-text-primary) tracking-tight">
                  Activities & Styles
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                  What do you want to experience? Pick your favorite vibes, activities, and must-see spots — or tell us what to skip.
                </p>
              </div>

              {/* Must-Visit Places (story 19) */}
              <div className="space-y-2">
                <MustVisitPicker
                  id="must-visit-search"
                  context={mustVisitContext}
                  value={mustVisit}
                  onChange={(places) => {
                    setMustVisit(places);
                    setMustVisitNotice(null);
                    if (fieldErrors.mustVisit) {
                      setFieldErrors((prev) => ({ ...prev, mustVisit: undefined, general: undefined }));
                    }
                  }}
                  missingContextText={
                    tripType === "destination"
                      ? "Pick your destination in Trip Basics first, then add the places you already know you want to visit."
                      : "Pick your starting and ending cities in Trip Basics first, then add the places you want to stop at."
                  }
                />
                {mustVisitNotice && (
                  <p className="text-xs text-(color:--color-warning) bg-(color:--color-warning-subtle) border border-(color:--color-sun) rounded-md px-3 py-2">
                    {mustVisitNotice}
                  </p>
                )}
                {fieldErrors.mustVisit && (
                  <p className="text-xs text-(color:--color-error) font-medium">{fieldErrors.mustVisit}</p>
                )}
              </div>

              {/* Trip Styles (What you want recommended) */}
              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between">
                  <div>
                    <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                      Trip Styles & Vibes
                    </label>
                    <p className="text-xs text-(color:--color-text-secondary) mt-0.5">
                      Select the vibes and styles you want Waypoint to recommend for this trip.
                    </p>
                  </div>
                  {selectedStyles.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        userEditedStyle.current = true;
                        setTripStyleAutoFilled(false);
                        setSelectedStyles([]);
                        setTripStyle("");
                      }}
                      className="text-xs text-(color:--color-text-secondary) hover:text-(color:--color-text-secondary) transition-colors"
                    >
                      Clear
                    </button>
                  )}
                </div>

                {tripStyleAutoFilled && (
                  <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                    <span>✨</span>
                    <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                  </p>
                )}

                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
                  {AVAILABLE_STYLES.map((opt) => {
                    const isSelected = selectedStyles.includes(opt.value);
                    const isExcluded = excludedStyles.includes(opt.value);
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        disabled={isExcluded}
                        onClick={() => toggleSelectedStyle(opt.value)}
                        className={`text-left p-3 rounded-xl border transition-all relative flex flex-col justify-between ${
                          isExcluded
                            ? "opacity-40 bg-(color:--color-surface-muted) border-(color:--color-border) text-(color:--color-text-secondary) cursor-not-allowed select-none"
                            : isSelected
                            ? "border-(color:--color-accent) bg-(color:--color-surface) text-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                            : "border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) hover:border-(color:--color-border) hover:bg-(color:--color-background)/50"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-1 mb-1.5">
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-(color:--color-text-secondary)">
                            {opt.category}
                          </span>
                          <div
                            className={`w-4 h-4 rounded flex items-center justify-center transition-colors text-[10px] ${
                              isExcluded
                                ? "border border-(color:--color-border) bg-(color:--color-surface-muted) text-(color:--color-text-secondary)"
                                : isSelected
                                ? "bg-(color:--color-accent) text-(color:--color-on-accent)"
                                : "border border-(color:--color-border) bg-(color:--color-surface)"
                            }`}
                          >
                            {isExcluded ? "—" : isSelected && "✓"}
                          </div>
                        </div>
                        <div>
                          <div className={`text-xs sm:text-sm font-semibold ${isExcluded ? "text-(color:--color-text-secondary)" : isSelected ? "text-(color:--color-accent)" : "text-(color:--color-text-primary)"}`}>
                            {opt.label}
                          </div>
                          <div className="text-[11px] text-(color:--color-text-secondary) line-clamp-2 mt-0.5 leading-snug">
                            {opt.description}
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Trip Styles to Not Recommend */}
              <div className="space-y-3 pt-4 border-t border-(color:--color-border)">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="flex items-center gap-1.5">
                      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-(color:--color-text-secondary) shrink-0">
                        <path d="M4 4l8 8M12 4l-8 8" />
                      </svg>
                      <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                        Styles & Activities to Not Recommend
                      </label>
                    </div>
                    <p className="text-xs text-(color:--color-text-secondary) mt-0.5">
                      Choose styles or activity types Waypoint should avoid suggesting on this trip.
                    </p>
                  </div>
                  {excludedStyles.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        userEditedExcludedStyles.current = true;
                        setExcludedStylesAutoFilled(false);
                        setExcludedStyles([]);
                      }}
                      className="text-xs text-(color:--color-text-secondary) hover:text-(color:--color-text-secondary) transition-colors"
                    >
                      Clear
                    </button>
                  )}
                </div>

                {excludedStylesAutoFilled && (
                  <p className="text-[11px] text-(color:--color-accent) flex items-center gap-1 font-medium">
                    <span>✨</span>
                    <span>Auto-filled from your <Link href={routes.profile} className="underline hover:text-(color:--color-accent-hover)">trip preferences</Link></span>
                  </p>
                )}

                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
                  {AVAILABLE_STYLES.map((opt) => {
                    const isExcluded = excludedStyles.includes(opt.value);
                    const isSelected = selectedStyles.includes(opt.value);
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        disabled={isSelected}
                        onClick={() => toggleExcludedStyle(opt.value)}
                        className={`text-left p-3 rounded-xl border transition-all relative flex flex-col justify-between ${
                          isSelected
                            ? "opacity-40 bg-(color:--color-surface-muted) border-(color:--color-border) text-(color:--color-text-secondary) cursor-not-allowed select-none"
                            : isExcluded
                            ? "bg-rose-50/70 border-rose-300 shadow-xs ring-1 ring-rose-400 text-rose-900"
                            : "border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) hover:border-(color:--color-border) hover:bg-(color:--color-background)/50"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-1 mb-1.5">
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-(color:--color-text-secondary)">
                            {opt.category}
                          </span>
                          <div
                            className={`w-4 h-4 rounded flex items-center justify-center transition-colors text-[10px] font-bold ${
                              isSelected
                                ? "border border-(color:--color-border) bg-(color:--color-surface-muted) text-(color:--color-text-secondary)"
                                : isExcluded
                                ? "bg-rose-600 text-(color:--color-on-accent)"
                                : "border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary)"
                            }`}
                          >
                            {isSelected ? "—" : isExcluded ? "✕" : ""}
                          </div>
                        </div>
                        <div>
                          <div className={`text-xs sm:text-sm font-semibold ${isSelected ? "text-(color:--color-text-secondary)" : isExcluded ? "text-rose-900" : "text-(color:--color-text-primary)"}`}>
                            {opt.label}
                          </div>
                          <div className="text-[11px] text-(color:--color-text-secondary) line-clamp-2 mt-0.5 leading-snug">
                            {opt.description}
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Anything Else You'd Like to Include */}
              <div className="pt-2 border-t border-(color:--color-border)">
                <label className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider mb-2">
                  Anything Else You&apos;d Like to Include?
                </label>
                <textarea
                  rows={4}
                  value={activityRequests}
                  onChange={(e) => setActivityRequests(e.target.value)}
                  placeholder="e.g. a day trip to a nearby island, a concert, local markets..."
                  className="w-full rounded-lg border border-(color:--color-border) bg-(color:--color-surface) px-3.5 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20 transition-all resize-y"
                />
              </div>
            </div>
          )}

          {/* STEP 4: REVIEW */}
          {currentStep === 4 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-display text-2xl sm:text-3xl font-normal text-(color:--color-text-primary) tracking-tight">
                  Review your trip
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                  Everything look good? Hit generate to build your itinerary.
                </p>
              </div>

              {/* Summary Card with Golden Banner */}
              <div className="rounded-xl border border-(color:--color-border)/90 overflow-hidden bg-(color:--color-surface) shadow-xs">
                {/* Golden Ochre Banner */}
                <div className="bg-(color:--color-accent) px-6 py-5 text-(color:--color-on-accent)">
                  <div className="text-[10px] font-semibold uppercase tracking-widest text-(color:--color-on-accent)/80">
                    {tripType === "destination" ? "Destination Trip" : "Road Trip"}
                  </div>
                  <div className="font-display text-2xl font-normal mt-0.5 tracking-tight">
                    {tripName.trim() || "Untitled Trip"}
                  </div>
                </div>

                {/* Details Table */}
                <div className="p-6 divide-y divide-(color:--color-border) text-xs sm:text-sm">
                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Type</span>
                    <span className="font-medium text-(color:--color-text-primary)">
                      {tripType === "destination" ? "Destination Trip" : "Road Trip"}
                    </span>
                  </div>

                  {tripType === "destination" ? (
                    <>
                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Departure City</span>
                        <div className="text-(color:--color-text-primary)">
                          {startingCity ? (
                            <div>
                              <span className="font-semibold">{startingCity.name}</span>
                              <span className="text-xs text-(color:--color-text-secondary) block">
                                {startingCity.description}
                              </span>
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Destination</span>
                        <div className="text-(color:--color-text-primary)">
                          {primaryDestination ? (
                            <div>
                              <span className="font-semibold">{primaryDestination.name}</span>
                              <span className="text-xs text-(color:--color-text-secondary) block">
                                {primaryDestination.description}
                              </span>
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Off-Path Distance</span>
                        <span className="text-(color:--color-text-primary)">
                          {(clampOffPathKm("destination", detourKm) ?? 0) > 0
                            ? `Up to ${clampOffPathKm("destination", detourKm)} km outside ${primaryDestination?.name ?? "the destination"}`
                            : "Destination only"}
                        </span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Preferred Airline</span>
                        <span className="text-(color:--color-text-primary)">
                          {preferredAirline || "No Preference"}
                        </span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Additional Stops</span>
                        <div className="text-(color:--color-text-primary)">
                          {additionalStops.length > 0 ? (
                            <div className="flex flex-wrap gap-1.5">
                              {additionalStops.map((stop) => (
                                <span
                                  key={stop.placeId}
                                  className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs bg-(color:--color-surface-muted) text-(color:--color-text-primary) border border-(color:--color-border)"
                                >
                                  {stop.name}
                                </span>
                              ))}
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Starting City</span>
                        <div className="text-(color:--color-text-primary)">
                          {startingCity ? (
                            <div>
                              <span className="font-semibold">{startingCity.name}</span>
                              <span className="text-xs text-(color:--color-text-secondary) block">
                                {startingCity.description}
                              </span>
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Ending City</span>
                        <div className="text-(color:--color-text-primary)">
                          {isRoundTrip ? (
                            startingCity ? (
                              <div>
                                <span className="font-semibold">{startingCity.name}</span>
                                <span className="text-xs text-(color:--color-accent) font-medium block">
                                  Round trip back to starting city
                                </span>
                              </div>
                            ) : (
                              "—"
                            )
                          ) : endingCity ? (
                            <div>
                              <span className="font-semibold">{endingCity.name}</span>
                              <span className="text-xs text-(color:--color-text-secondary) block">
                                {endingCity.description}
                              </span>
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Stops Along the Way</span>
                        <div className="text-(color:--color-text-primary)">
                          {stopsAlongWay.length > 0 ? (
                            <div className="flex flex-wrap gap-1.5">
                              {stopsAlongWay.map((stop) => (
                                <span
                                  key={stop.placeId}
                                  className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs bg-(color:--color-surface-muted) text-(color:--color-text-primary) border border-(color:--color-border)"
                                >
                                  {stop.name}
                                </span>
                              ))}
                            </div>
                          ) : (
                            "—"
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Off-Path Distance</span>
                        <span className="text-(color:--color-text-primary)">
                          {`${clampOffPathKm("road_trip", detourKm) ?? OFF_PATH_LIMITS.road_trip.default} km off the route`}
                        </span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Daily Driving</span>
                        <span className="text-(color:--color-text-primary)">
                          {dailyDrivingDistance ? `${dailyDrivingDistance} miles` : "300 miles (default)"}
                        </span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                        <span className="text-(color:--color-text-secondary) font-medium">Round Trip</span>
                        <span className="text-(color:--color-text-primary)">{isRoundTrip ? "Yes" : "No"}</span>
                      </div>
                    </>
                  )}

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Dates</span>
                    <span className="text-(color:--color-text-primary)">{formatDatesDisplay()}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Trip Styles</span>
                    <span className="text-(color:--color-text-primary)">
                      {selectedStyles.length > 0
                        ? selectedStyles
                            .map((s) => AVAILABLE_STYLES.find((opt) => opt.value === s)?.label || s)
                            .join(", ")
                        : STYLE_OPTIONS.find((opt) => opt.value === tripStyle)?.label || tripStyle || "—"}
                    </span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Excluded Styles</span>
                    <span className="text-(color:--color-text-primary)">
                      {excludedStyles.length > 0
                        ? excludedStyles
                            .map((s) => AVAILABLE_STYLES.find((opt) => opt.value === s)?.label || s)
                            .join(", ")
                        : "None"}
                    </span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Excluded Locations</span>
                    <div className="text-(color:--color-text-primary)">
                      {excludedLocations.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {excludedLocations.map((loc) => (
                            <span
                              key={loc.placeId}
                              className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs bg-rose-50 text-rose-800 border border-rose-200"
                            >
                              <svg width="9" height="9" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.5">
                                <path d="M4 4l8 8M12 4l-8 8" />
                              </svg>
                              <span>{loc.name}</span>
                            </span>
                          ))}
                        </div>
                      ) : (
                        "None"
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Budget</span>
                    <span className="text-(color:--color-text-primary)">{formatBudgetDisplay()}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Pacing</span>
                    <span className="text-(color:--color-text-primary) capitalize">{pacing || "—"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Accommodation</span>
                    <span className="text-(color:--color-text-primary)">
                      {selectedAccommodations.length > 0 ? selectedAccommodations.join(", ") : "—"}
                    </span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Hotel Suggestions</span>
                    <span className="text-(color:--color-text-primary)">{suggestHotels ? "Enabled" : "Disabled"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Flight Suggestions</span>
                    <span className="text-(color:--color-text-primary)">{suggestTransport ? "Enabled" : "Disabled"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Activities</span>
                    <span className="text-(color:--color-text-primary)">
                      {selectedActivities.length > 0 ? selectedActivities.join(", ") : "—"}
                    </span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-(color:--color-text-primary)">
                    <span className="text-(color:--color-text-secondary) font-medium">Must-Visit Places</span>
                    <div className="text-(color:--color-text-primary)">
                      {mustVisit.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {mustVisit.map((place) => (
                            <span
                              key={place.placeId}
                              className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs bg-(color:--color-surface) text-(color:--color-accent) border border-(color:--color-accent)/30"
                              title={place.address ?? undefined}
                            >
                              ★ {place.name}
                            </span>
                          ))}
                        </div>
                      ) : (
                        "—"
                      )}
                    </div>
                  </div>
                </div>
              </div>

              {creationStage && <TripCreationProgress key={creationStage} stage={creationStage} />}
            </div>
          )}


          {/* Card Footer Across All Steps */}
          <div className="mt-10 pt-6 border-t border-(color:--color-border) flex items-center justify-between">
            {/* Left Action: Home on step 1, Back on step 2-4 */}
            {currentStep === 1 ? (
              <Link
                href="/trips"
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) text-xs sm:text-sm font-medium hover:bg-(color:--color-background) transition-colors"
              >
                <span>←</span>
                <span>Home</span>
              </Link>
            ) : (
              <button
                type="button"
                onClick={handleBack}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-primary) text-xs sm:text-sm font-medium hover:bg-(color:--color-background) transition-colors"
              >
                <span>←</span>
                <span>Back</span>
              </button>
            )}

            {/* Center: Pagination Dots */}
            <div className="flex items-center gap-1.5">
              {[1, 2, 3, 4].map((dot) => (
                <span
                  key={dot}
                  className={`transition-all duration-300 ${currentStep === dot
                    ? "w-6 h-1.5 bg-(color:--color-accent) rounded-full"
                    : "w-1.5 h-1.5 bg-(color:--color-border) rounded-full"
                    }`}
                />
              ))}
            </div>

            {/* Right Action: Continue on steps 1-3, Open trip plan on step 4 */}
            {currentStep < 4 ? (
              <button
                type="button"
                onClick={handleNext}
                className="inline-flex items-center gap-1.5 px-6 py-2.5 rounded-lg bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) text-xs sm:text-sm font-medium transition-colors shadow-xs"
              >
                <span>Continue</span>
                <span>→</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleOpenTripPlan}
                disabled={isSubmitting}
                className="inline-flex items-center gap-1.5 px-6 py-2.5 rounded-lg bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) text-xs sm:text-sm font-medium transition-colors shadow-xs disabled:opacity-60"
              >
                {isSubmitting ? (
                  <>
                    <svg className="animate-spin -ml-1 mr-2 h-4 w-4 text-(color:--color-on-accent)" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                    </svg>
                    <span>Generating...</span>
                  </>
                ) : (
                  <span>{isEditing ? "Save & regenerate" : "Open trip plan"}</span>
                )}
              </button>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}

export default function CreateTripPage() {
  return (
    <Suspense
      fallback={
        <div className="flex-1 flex items-center justify-center p-6 select-none">
          <div className="flex flex-col items-center gap-3">
            <div className="w-8 h-8 rounded-full border-2 border-(color:--color-accent) border-t-transparent animate-spin" />
            <p className="text-sm font-medium text-(color:--color-text-secondary)">Loading trip builder...</p>
          </div>
        </div>
      }
    >
      <CreateTripForm />
    </Suspense>
  );
}
