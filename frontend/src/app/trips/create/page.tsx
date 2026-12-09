"use client";

import Icon from "@/components/Icon";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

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
  updateTripPlaces,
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
import { Button, Input } from "@/components/ui";
import { MustVisitPicker } from "@/components/MustVisitPicker";
import { prefetchTripHotels, saveSharedTripWorkspace, workspaceFromPlan } from "@/lib/tripPlanCache";
import TripCreationProgress, { type CreationStage } from "@/components/TripCreationProgress";
import { OFF_PATH_LIMITS, buildRecommenderStops, clampOffPathKm, convertDetourToKm } from "@/lib/tripAdapter";
import OffPathDistanceField from "@/components/OffPathDistanceField";
import IncludeExcludeChip from "@/components/IncludeExcludeChip";
import { cycleState, stateOf, toggleState, type IncludeExcludeLists } from "@/lib/includeExclude";
import {
  persistTripDatesToStorage,
  readPersistedTripDates,
} from "@/components/planning/TripDateRangePicker";
import { useAuth } from "@/context/AuthContext";
import { getRegionBucket } from "@/lib/regionBucket";
import type { IconName } from "@/lib/icons";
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
  dailyDrivingDistance?: string;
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

/** The preferred airlines saved, or the one saved before there could be several. */
function preferredAirlinesOf(prefs?: { preferredAirline?: string | null; preferredAirlines?: string[] } | null): string[] {
  if (prefs?.preferredAirlines?.length) return prefs.preferredAirlines;
  return prefs?.preferredAirline ? [prefs.preferredAirline] : [];
}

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

function styleLabel(value: string): string {
  return AVAILABLE_STYLES.find((s) => s.value === value)?.label ?? value;
}

const PACES: { value: Pacing; label: string; hint: string }[] = [
  { value: "relaxed", label: "Relaxed", hint: "Few stops, lots of downtime" },
  { value: "moderate", label: "Moderate", hint: "A balance of activity and rest" },
  { value: "packed", label: "Packed", hint: "Make the most of every day" },
];

/** The form's steps, in order. */
const STEPS = [
  { number: 1, label: "Trip Basics", title: <>Trip <span className="wp-emphasis">Basics</span></> },
  { number: 2, label: "Travel & Stay", title: <>Travel &amp; <span className="wp-emphasis">Stay</span></> },
  { number: 3, label: "Activities", title: <>What to <span className="wp-emphasis">do</span></> },
  { number: 4, label: "Review", title: <>Review your <span className="wp-emphasis">trip</span></> },
];

/** The step whose fields fix each problem. */
const FIELD_STEP: Record<keyof FieldErrors, number> = {
  name: 1,
  primaryDestination: 1,
  startingCity: 1,
  endingCity: 1,
  stopsAlongWay: 1,
  departureDate: 1,
  returnDate: 1,
  budget: 1,
  dailyDrivingDistance: 2,
  detourKm: 3,
  maxOffPathMiles: 3,
  mustVisit: 3,
  general: 1,
};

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

/** A date as local YYYY-MM-DD (toISOString would give the UTC date, a day off in the evening west of UTC). */
function toLocalDateString(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/** Today's date in local YYYY-MM-DD format, used as the minimum selectable date on trip calendars. */
function getTodayDateString(): string {
  return toLocalDateString(new Date());
}

/** A new trip nobody has chosen dates or a length for starts this many days from today (time to plan and book)... */
const DEFAULT_START_IN_DAYS = 14;
/** ...and is this many days long, counting its first and last day (so it ends 4 days after it starts). */
const DEFAULT_TRIP_DAYS = 5;

/** A local date from YYYY-MM-DD (new Date("2026-11-02") would be UTC midnight, a day off west of UTC). */
function parseLocalDate(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])) : null;
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

function computeDefaultDates(
  durationParam?: string | null,
  startDateParam?: string | null,
  endDateParam?: string | null
): { start: string; end: string } {
  if (startDateParam && endDateParam) {
    return { start: startDateParam, end: endDateParam };
  }

  // Only a trip nobody has said anything about gets the preset: two weeks out, 5 days long. Dates in the link win,
  // and so does a length the traveler picked (the landing page's Duration filter): that trip starts today and is as
  // long as asked, days after the start, as it has always been.
  const picked = Boolean(durationParam);
  const start = (startDateParam ? parseLocalDate(startDateParam) : null)
    ?? (picked ? new Date() : addDays(new Date(), DEFAULT_START_IN_DAYS));
  let daysAfterStart = DEFAULT_TRIP_DAYS - 1;
  if (durationParam === "weekend") daysAfterStart = 3;
  else if (durationParam === "short") daysAfterStart = 5;
  else if (durationParam === "week") daysAfterStart = 7;
  else if (durationParam === "extended") daysAfterStart = 10;
  else if (durationParam && !isNaN(Number(durationParam))) daysAfterStart = Number(durationParam);

  return {
    start: startDateParam || toLocalDateString(start),
    end: endDateParam || toLocalDateString(addDays(start, daysAfterStart)),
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

/** One group of a step's fields, ruled off from the group above it. */
function FormSection({ title, aside, children }: { title?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="grid gap-4 border-t border-(color:--color-border) py-7 first:border-t-0 first:pt-0 last:pb-0">
      {(title || aside) && (
        <div className="flex min-h-6 flex-wrap items-center justify-between gap-3">
          {title && <h2 className="wp-label">{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

/** A labelled on / off switch. */
function SwitchRow({ id, label, icon, checked, onToggle, disabled = false }: {
  id: string;
  label: string;
  icon?: IconName;
  checked: boolean;
  onToggle: () => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span id={id} className="flex items-center gap-2 text-sm font-semibold text-(color:--color-text-primary)">
        {icon && <Icon name={icon} size={16} />}
        {label}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={id}
        disabled={disabled}
        onClick={onToggle}
        className="wp-switch"
      />
    </div>
  );
}

/** Says which of the chosen places are on the traveler's list of places to avoid. */
function AvoidNote({ names }: { names: string[] }) {
  if (names.length === 0) return null;
  return (
    <p className="wp-caption mt-1.5 flex items-center gap-1.5 font-medium text-(color:--color-warning)">
      <Icon name="triangle-alert" size={13} />
      <span>
        {names.join(", ")} {names.length === 1 ? "is" : "are"} on your places to avoid
      </span>
    </p>
  );
}

function CreateTripForm() {
  const router = useRouter();
  const searchParams = useSearchParams();

  // Authentication state
  const { firebaseUser: currentUser, profile, loading: authLoading, profileConfirmed } = useAuth();

  const paramRegion = searchParams.get("region") || "";
  const paramDestination = searchParams.get("destination") || "";
  // One style ("food"), or several, comma-separated, from Browse Trips' "plan one yourself" ("food,museums").
  const paramStyles = (searchParams.get("style") || "").split(",").map((s) => s.trim()).filter(Boolean);
  const paramStyle = paramStyles[0] ?? "";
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
  // Kinds of places to stay never suggested (the included ones are selectedAccommodations, further down).
  const [excludedAccommodations, setExcludedAccommodations] = useState<string[]>(
    () => profile?.preferences?.excludedAccommodations ?? []
  );
  const [excludedAirlines, setExcludedAirlines] = useState<string[]>(
    () => profile?.preferences?.excludedAirlines ?? []
  );
  // Several now; trips and profiles saved with one airline have it as preferredAirline only.
  const [preferredAirlines, setPreferredAirlines] = useState<string[]>(() => preferredAirlinesOf(profile?.preferences));
  const preferredAirline = preferredAirlines[0] ?? "";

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
  // Dates kept for a specific trip win; a new trip starts from the defaults (never another trip's stored dates).
  const [departureDate, setDepartureDate] = useState<string>(() => {
    const persisted = paramTripId && !(paramStartDate && paramEndDate) ? readPersistedTripDates(paramTripId) : null;
    return persisted?.startDate || initialDates.start;
  });
  const [returnDate, setReturnDate] = useState<string>(() => {
    const persisted = paramTripId && !(paramStartDate && paramEndDate) ? readPersistedTripDates(paramTripId) : null;
    return persisted?.endDate || initialDates.end;
  });

  // Sync updated dates when returning from the Trip Planning or Calendar page
  useEffect(() => {
    if (isEditing || !paramTripId || (paramStartDate && paramEndDate)) return;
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
      return Array.from(
        new Set(paramStyles.map((s) => matchStyleOption(s) ?? computeDefaultStyle(s)).filter((s): s is string => Boolean(s)))
      );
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
    () => preferredAirlinesOf(profile?.preferences).length > 0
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
    userEditedStyle.current = true;
    setTripStyleAutoFilled(false);
    setSelectedStyles((prev) => {
      const next = prev.includes(styleValue)
        ? prev.filter((s) => s !== styleValue)
        : [...prev, styleValue];
      setTripStyle(next[0] || "");
      return next;
    });
    setExcludedStyles((prev) => prev.filter((s) => s !== styleValue));
  }

  function toggleExcludedStyle(styleValue: string) {
    userEditedExcludedStyles.current = true;
    setExcludedStylesAutoFilled(false);
    setExcludedStyles((prev) =>
      prev.includes(styleValue)
        ? prev.filter((s) => s !== styleValue)
        : [...prev, styleValue]
    );
    setSelectedStyles((prev) => {
      const next = prev.filter((s) => s !== styleValue);
      setTripStyle(next[0] || "");
      return next;
    });
  }

  function cycleSelectedStyle(styleValue: string) {
    userEditedStyle.current = true;
    userEditedExcludedStyles.current = true;
    setTripStyleAutoFilled(false);
    setExcludedStylesAutoFilled(false);
    if (selectedStyles.includes(styleValue)) {
      // Yes (Include) -> No (Exclude)
      const nextSelected = selectedStyles.filter((s) => s !== styleValue);
      setSelectedStyles(nextSelected);
      setTripStyle(nextSelected[0] || "");
      setExcludedStyles((prev) => (prev.includes(styleValue) ? prev : [...prev, styleValue]));
    } else if (excludedStyles.includes(styleValue)) {
      // No (Exclude) -> Off (Neutral)
      setExcludedStyles((prev) => prev.filter((s) => s !== styleValue));
    } else {
      // Off (Neutral) -> Yes (Include)
      const nextSelected = [...selectedStyles, styleValue];
      setSelectedStyles(nextSelected);
      setTripStyle(nextSelected[0] || "");
      setExcludedStyles((prev) => prev.filter((s) => s !== styleValue));
    }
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
    // A round trip's destination is where it turns around; with none chosen the trip just comes back to the start.
    const effectiveEnd = end ?? (roundTrip ? start : null);
    const allStops = [
      ...(start ? [start] : []),
      ...stops,
      ...(effectiveEnd && (effectiveEnd.placeId !== start?.placeId || stops.length > 0) ? [effectiveEnd] : []),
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
    const effectiveEnd = end ?? (roundTrip ? start : null);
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

  // Auto-fill preferences from user profile when profile is loaded (the backend's copy, not this browser's saved one)
  useEffect(() => {
    if (!profile || !profileConfirmed || !profile.preferences || autoFilledProfileRef.current) return;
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

    // 4. Auto-fill preferred airline, and the airlines to avoid
    if (preferredAirlinesOf(userPrefs).length > 0 && !userEditedAirline.current) {
      setPreferredAirlines(preferredAirlinesOf(userPrefs));
      setAirlineAutoFilled(true);
    }
    const userExcludedAirlines = userPrefs.excludedAirlines ?? [];
    if (userExcludedAirlines.length > 0 && !userEditedAirline.current) {
      setExcludedAirlines(userExcludedAirlines);
      setAirlineAutoFilled(true);
    }

    // 5. Auto-fill accommodations
    const userAccommodations = userPrefs.accommodations;
    if (userAccommodations && userAccommodations.length > 0 && !userEditedAccommodations.current) {
      setSelectedAccommodations((prev) => (prev.length > 0 ? prev : userAccommodations));
      setAccommodationsAutoFilled(true);
    }
    const userExcludedAccommodations = userPrefs.excludedAccommodations ?? [];
    if (userExcludedAccommodations.length > 0 && !userEditedAccommodations.current) {
      setExcludedAccommodations((prev) => (prev.length > 0 ? prev : userExcludedAccommodations));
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
  }, [profile, profileConfirmed, paramStyle]);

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
    const finalEnd = endingCity;
    return {
      tripType,
      roundTrip: tripType === "road_trip" ? isRoundTrip : false,
      detourKm: clampOffPathKm(tripType, detourKm),
      stops: buildRecommenderStops({
        tripType,
        roundTrip: isRoundTrip,
        primaryDestination: primaryDestination?.name,
        primaryDestinationPlaceId: primaryDestination?.placeId,
        additionalStops: additionalStops.map((s) => s.name),
        additionalStopPlaceIds: additionalStops.map((s) => s.placeId),
        startingCity: startingCity?.name,
        startingCityPlaceId: startingCity?.placeId,
        endingCity: finalEnd?.name,
        endingCityPlaceId: finalEnd?.placeId,
        stopsAlongWay: stopsAlongWay.map((s) => s.name),
        stopsAlongWayPlaceIds: stopsAlongWay.map((s) => s.placeId),
      }),
    };
  }, [tripType, primaryDestination, additionalStops, startingCity, endingCity, stopsAlongWay, isRoundTrip, detourKm]);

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
          // Older round trips saved their starting city as the ending city: that is no destination.
          const isRound = Boolean(trip.roundTrip ?? trip.isRoundTrip);
          setEndingCity(
            isRound && trip.endingCityPlaceId === trip.startingCityPlaceId
              ? null
              : place(trip.endingCityPlaceId, trip.endingCity)
          );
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
        setPreferredAirlines(preferredAirlinesOf(prefs));
        setExcludedAirlines(prefs.excludedAirlines ?? []);
        setSelectedAccommodations(prefs.accommodations ?? []);
        setExcludedAccommodations(prefs.excludedAccommodations ?? []);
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
        preferredAirlines: tripType === "destination" ? preferredAirlines : undefined,
        dailyDrivingDistance:
          tripType === "road_trip" && dailyDrivingDistance.trim() ? parseFloat(dailyDrivingDistance) : undefined,
        excludedLocations: excludedLocations.length > 0 ? excludedLocations : [],
        excludedStyles: excludedStyles.length > 0 ? excludedStyles : [],
        excludedAccommodations,
        excludedAirlines: tripType === "destination" ? excludedAirlines : undefined,
        suggestHotels,
        suggestTransport,
      },
      token
    );

    const before = (trip.mustVisit ?? []).map((m) => m.placeId).join(",");
    if (mustVisit.map((m) => m.placeId).join(",") !== before) {
      updated = await updateTripMustVisit(tripId, mustVisit.map(toStoredMustVisit), token);
    }

    // The extra places (a destination trip's additional stops, a road trip's stops along the way), when changed:
    // removed, added or put in another order.
    const extras = tripType === "destination" ? additionalStops : stopsAlongWay;
    const savedExtras = (tripType === "destination" ? trip.additionalStopPlaceIds : trip.stopsAlongWayPlaceIds) ?? [];
    if (extras.map((p) => p.placeId).join(",") !== savedExtras.join(",")) {
      updated = await updateTripPlaces(
        tripId,
        extras.map((p) => ({ placeId: p.placeId, name: p.name, description: p.description, types: p.types ?? [] })),
        token,
      );
    }

    setCreationStage("planning");
    const { plan } = await generateAndGetPlan(tripId, token);
    saveSharedTripWorkspace(tripId, workspaceFromPlan(updated, plan));
    // Its hotels are looked for now, while the planner opens, instead of once it has.
    prefetchTripHotels(updated, (updated.preferences?.suggestHotels ?? profile?.preferences?.suggestHotels) !== false);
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

  // Kinds of places to stay: included, excluded or neither (one card each, like trip styles)
  const accommodationLists = { included: selectedAccommodations, excluded: excludedAccommodations };
  function setAccommodationLists(next: IncludeExcludeLists) {
    userEditedAccommodations.current = true;
    setAccommodationsAutoFilled(false);
    setSelectedAccommodations(next.included);
    setExcludedAccommodations(next.excluded);
  }

  // Airlines: preferred or avoided, one card each (never both), like the kinds of places to stay.
  const airlineLists = { included: preferredAirlines, excluded: excludedAirlines };
  function setAirlineLists(next: IncludeExcludeLists) {
    userEditedAirline.current = true;
    setAirlineAutoFilled(false);
    setPreferredAirlines(next.included);
    setExcludedAirlines(next.excluded);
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
      if (isRoundTrip) {
        // The destination is where the trip turns around. Optional: with none, one is chosen (where we can).
        if (endingCityQuery.trim() && !isVerifiedPlace(endingCity)) {
          errors.endingCity = `"${endingCityQuery.trim()}" is not a verified location. Please search and select a valid destination from the list.`;
        } else if (endingCity?.placeId && endingCity.placeId === startingCity?.placeId) {
          errors.endingCity = "A round trip's destination must be somewhere other than the starting city.";
        } else if (stopsAlongWay.length + 2 > 10) {
          errors.endingCity = "Road trips are limited to at most 10 total stops.";
        }
      } else if (!isVerifiedPlace(endingCity)) {
        errors.endingCity = endingCityQuery.trim()
          ? `"${endingCityQuery.trim()}" is not a verified location. Please search and select a valid ending city from the list.`
          : "Please choose a verified ending city (or turn on Round Trip).";
      } else if (
        startingCity?.placeId &&
        endingCity?.placeId &&
        startingCity.placeId === endingCity.placeId &&
        stopsAlongWay.length === 0
      ) {
        errors.endingCity = "Ending city must be different from starting city.";
      } else if (stopsAlongWay.length + 2 > 10) {
        errors.endingCity = "Road trips are limited to at most 10 total stops.";
      }
      if (routeError) {
        errors.endingCity = routeError;
      }
      if (stopCandidateError) {
        errors.stopsAlongWay = stopCandidateError;
      }
      const effectiveEnd = endingCity ?? (isRoundTrip ? startingCity : null);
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
        errors.dailyDrivingDistance = "Daily driving distance must be between 50 and 1,500 miles.";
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
  // Every step can be visited in any order, filled in or not: what's missing is checked when the trip is created (on
  // the review page, before anything is sent). Errors already found stay, so their fields still say so, until fixed.
  function handleNext() {
    if (currentStep < 4) {
      setCurrentStep((prev) => prev + 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function handleBack() {
    if (currentStep > 1) {
      setCurrentStep((prev) => prev - 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else {
      router.push(isEditing && editTripId ? `/trip-planning?id=${encodeURIComponent(editTripId)}` : "/trips");
    }
  }

  // Final Action: Open Trip Plan
  async function handleOpenTripPlan(e: FormEvent) {
    e.preventDefault();
    setFieldErrors({});

    // Everything is checked here, before any request: a trip missing what it needs is never sent to the backend.
    const validation = validateStep1();
    if (Object.keys(validation).length > 0) {
      setFieldErrors(validation); // listed on the review page, and marked on their fields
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
        additionalStops: additionalStops.map((s) => s.name),
        additionalStopPlaceIds: additionalStops.map((s) => s.placeId),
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
          preferredAirlines: tripType === "destination" && preferredAirlines.length > 0 ? preferredAirlines : undefined,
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
          excludedAccommodations: excludedAccommodations.length > 0 ? excludedAccommodations : undefined,
          excludedAirlines: tripType === "destination" && excludedAirlines.length > 0 ? excludedAirlines : undefined,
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
        // Its hotels are looked for now, while the planner opens, instead of once it has.
        prefetchTripHotels(created, (created.preferences?.suggestHotels ?? profile?.preferences?.suggestHotels) !== false);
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
        if (errorField in FIELD_STEP) {
          setCurrentStep(FIELD_STEP[errorField as keyof FieldErrors]);
        }
      }
      setFieldErrors(nextErrors);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function goToStep(step: number) {
    setCurrentStep(step);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function chooseTripType(next: TripType) {
    if (isEditing || next === tripType) return;
    setDetourKm(String(OFF_PATH_LIMITS[next].default));
    setTripType(next);
    if (next === "destination") setIsRoundTrip(false);
    setFieldErrors({});
  }

  async function toggleRoundTrip() {
    const next = !isRoundTrip;
    setIsRoundTrip(next);
    if (fieldErrors.endingCity) {
      setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
    }
    if (tripType === "road_trip" && startingCity) {
      // The destination stays as chosen: turning the toggle on only adds the way home.
      const effectiveEnd = endingCity || startingCity;
      const res = await checkRoadTripRoute(startingCity, effectiveEnd, stopsAlongWay, next);
      if (!res.valid) {
        setFieldErrors((prev) => ({ ...prev, endingCity: res.error, general: res.error }));
      } else {
        setFieldErrors((prev) => ({
          ...prev,
          endingCity: undefined,
          stopsAlongWay: undefined,
          general: prev.general === routeError ? undefined : prev.general,
        }));
      }
    }
  }

  /** Checks the route again after the start or end changes, and each stop along the way against it. */
  async function recheckRoute(start: VerifiedPlace | null, end: VerifiedPlace | null) {
    if (tripType !== "road_trip" || !start) return;
    const effectiveEnd = end ?? (isRoundTrip ? start : null);
    if (effectiveEnd || stopsAlongWay.length > 0) {
      const res = await checkRoadTripRoute(start, effectiveEnd, stopsAlongWay, isRoundTrip);
      if (!res.valid) {
        setFieldErrors((prev) => ({ ...prev, endingCity: res.error, general: res.error }));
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
      const stopCheck = await checkStopAvailability(stop, start, end, isRoundTrip);
      if (!stopCheck.valid) {
        const msg = stopCheck.error || "This trip has no available routes between the selected destinations.";
        setFieldErrors((prev) => ({ ...prev, stopsAlongWay: msg, general: msg }));
        break;
      }
    }
  }

  function changeDates(nextStart: string, nextEnd: string) {
    setDepartureDate(nextStart);
    setReturnDate(nextEnd);
    const today = getTodayDateString();
    let startErr: string | undefined;
    let endErr: string | undefined;
    if (nextStart && nextStart < today) startErr = "Departure date cannot be in the past.";
    if (nextEnd) {
      if (nextEnd < today) {
        endErr = "Return date cannot be in the past.";
      } else if (nextStart && nextEnd < nextStart) {
        endErr = "Return date cannot be earlier than departure date.";
      } else if (nextStart) {
        const days = tripDayCount(nextStart, nextEnd);
        if (days != null && days > 30) endErr = "Trips are limited to at most 30 days.";
      }
    }
    setFieldErrors((prev) => ({ ...prev, departureDate: startErr, returnDate: endErr, general: undefined }));
  }

  function clearStyles() {
    userEditedStyle.current = true;
    userEditedExcludedStyles.current = true;
    setTripStyleAutoFilled(false);
    setExcludedStylesAutoFilled(false);
    setSelectedStyles([]);
    setExcludedStyles([]);
    setTripStyle("");
  }

  const extrasLabel = tripType === "destination" ? "additional stops" : "stops along the way";

  // What the review page lists when the trip can't be created yet: each problem, with the step that fixes it.
  const FIELD_LABELS: Record<keyof FieldErrors, string> = {
    name: "Trip name",
    startingCity: "Starting city",
    primaryDestination: "Destination",
    endingCity: tripType === "road_trip" && isRoundTrip ? "Destination" : "Ending city",
    stopsAlongWay: "Stops along the way",
    departureDate: "Departure date",
    returnDate: "Return date",
    budget: "Budget",
    dailyDrivingDistance: "Daily driving",
    detourKm: "Off-path distance",
    maxOffPathMiles: "Off-path distance",
    mustVisit: "Must-visit places",
    general: "Trip",
  };
  const missing = (Object.entries(fieldErrors) as [keyof FieldErrors, string | undefined][]).filter(
    ([key, message]) => message && key !== "general"
  );

  const dayCount = tripDayCount(departureDate, returnDate);
  const anyAutoFilled =
    !isEditing &&
    (tripStyleAutoFilled ||
      excludedStylesAutoFilled ||
      pacingAutoFilled ||
      accommodationsAutoFilled ||
      airlineAutoFilled ||
      excludedLocationsAutoFilled ||
      suggestTransportAutoFilled ||
      suggestHotelsAutoFilled);
  const avoided = (places: (VerifiedPlace | null)[]) =>
    places.filter((p): p is VerifiedPlace => isLocationExcluded(p, excludedLocations)).map((p) => p.name);
  const styleLists = { included: selectedStyles, excluded: excludedStyles };
  const allStyles = Array.from(new Set([...selectedStyles, ...(tripStyle ? [tripStyle] : [])]));

  function formatDatesDisplay(): string {
    const fmt = (value: string, withYear: boolean) =>
      parseLocalDate(value)?.toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        ...(withYear ? { year: "numeric" } : {}),
      }) ?? "—";
    if (!departureDate && !returnDate) return "—";
    const range = `${departureDate ? fmt(departureDate, false) : "—"} – ${returnDate ? fmt(returnDate, true) : "—"}`;
    return dayCount ? `${range} · ${dayCount} ${dayCount === 1 ? "day" : "days"}` : range;
  }

  function formatBudgetDisplay(): string {
    if (!budget.trim()) return "—";
    const num = parseFloat(budget.replace(/[^0-9.]/g, ""));
    return isNaN(num) ? `$${budget}` : `$${num.toLocaleString()}`;
  }

  const avoiding = (items: string[]) =>
    items.length > 0 ? (
      <span className="wp-caption block text-(color:--color-error)">Avoiding {items.join(", ")}</span>
    ) : null;

  const routeChosen =
    Boolean(startingCity) && (tripType === "destination" ? Boolean(primaryDestination) : Boolean(endingCity) || isRoundTrip);
  const routeNames =
    tripType === "destination"
      ? [startingCity?.name, primaryDestination?.name]
      : [
          startingCity?.name,
          ...stopsAlongWay.map((s) => s.name),
          endingCity?.name ?? (isRoundTrip ? "Chosen for you" : undefined),
          ...(isRoundTrip && startingCity ? [startingCity.name] : []),
        ];
  const offPathKm = clampOffPathKm(tripType, detourKm) ?? OFF_PATH_LIMITS[tripType].default;

  const reviewRows: { label: string; step: number; value: ReactNode }[] = [
    {
      label: "Route",
      step: 1,
      value: (
        <>
          {routeChosen ? (
            routeNames.join(" → ")
          ) : (
            <span className="text-(color:--color-text-secondary)">Not chosen yet</span>
          )}
          {tripType === "destination" && additionalStops.length > 0 && (
            <span className="wp-caption block text-(color:--color-text-secondary)">
              Also {additionalStops.map((s) => s.name).join(", ")}
            </span>
          )}
          {tripType === "road_trip" && isRoundTrip && (
            <span className="wp-caption block text-(color:--color-text-secondary)">Round trip</span>
          )}
        </>
      ),
    },
    { label: "Dates", step: 1, value: formatDatesDisplay() },
    { label: "Budget", step: 1, value: formatBudgetDisplay() },
    tripType === "destination"
      ? {
          label: "Flights",
          step: 2,
          value: !suggestTransport ? (
            "Not suggested"
          ) : (
            <>
              {preferredAirlines.length > 0 ? preferredAirlines.join(", ") : "Any airline"}
              {avoiding(excludedAirlines)}
            </>
          ),
        }
      : { label: "Driving", step: 2, value: `${dailyDrivingDistance || "300"} mi a day` },
    {
      label: "Stay",
      step: 2,
      value: !suggestHotels ? (
        "Not suggested"
      ) : (
        <>
          {selectedAccommodations.length > 0 ? selectedAccommodations.join(", ") : "Anywhere"}
          {avoiding(excludedAccommodations)}
        </>
      ),
    },
    { label: "Pace", step: 3, value: PACES.find((p) => p.value === pacing)?.label ?? pacing },
    {
      label: "Styles",
      step: 3,
      value: (
        <>
          {allStyles.length > 0 ? allStyles.map(styleLabel).join(", ") : "Anything"}
          {avoiding(excludedStyles.map(styleLabel))}
        </>
      ),
    },
    ...(mustVisit.length > 0
      ? [{ label: "Must-visit", step: 3, value: mustVisit.map((p) => p.name).join(", ") }]
      : []),
    {
      label: "Off-path",
      step: 3,
      value:
        tripType === "road_trip"
          ? `${offPathKm} km off the route`
          : offPathKm > 0
          ? `Up to ${offPathKm} km outside ${primaryDestination?.name ?? "the destination"}`
          : "Destination only",
    },
    ...(excludedLocations.length > 0
      ? [{ label: "Avoid", step: 3, value: excludedLocations.map((p) => p.name).join(", ") }]
      : []),
  ];

  if (isEditing && !editingTrip) {
    return (
      <main className="wp-container wp-container--narrow wp-section">
        <div className="wp-state">
          {editLoadError ? (
            <>
              <p role="alert" className="wp-body text-(color:--color-error)">{editLoadError}</p>
              <div className="mt-6">
                <Button
                  variant="secondary"
                  onClick={() => router.push(editTripId ? `/trip-planning?id=${encodeURIComponent(editTripId)}` : "/trips")}
                >
                  Back to the trip
                </Button>
              </div>
            </>
          ) : (
            <p role="status" aria-live="polite" className="wp-body text-(color:--color-text-secondary)">
              Loading your trip…
            </p>
          )}
        </div>
      </main>
    );
  }

  return (
    <main className="wp-create wp-container wp-container--narrow wp-section">
      {/* The top of the page on a panel of its own, as Browse Trips and My Trips have it: the heading and the steps. */}
      <div className="wp-browse-top mb-6">
        <div className="grid gap-2">
          <span className="wp-eyebrow">
            {isEditing ? "Edit trip" : "New trip"} · Step {currentStep} of {STEPS.length}
          </span>
          <h1 className="wp-h2" aria-live="polite">{STEPS[currentStep - 1].title}</h1>
        </div>

        {isEditing && (
          <p className="wp-body-sm mt-4 text-(color:--color-text-secondary)">
            You&apos;re editing <span className="font-semibold text-(color:--color-text-primary)">{editingTrip?.name}</span>.
            Its {tripType === "destination" ? "starting city and destination" : "start and end"} stay fixed; change its
            dates, budget, preferences or {extrasLabel}, then save to regenerate. This replaces edits made to the
            itinerary by hand.
          </p>
        )}
        {anyAutoFilled && currentStep < 4 && (
          <p className="wp-caption mt-4 flex items-center gap-1.5 text-(color:--color-text-secondary)">
            <Icon name="sparkles" size={13} className="text-(color:--color-accent)" />
            <span>
              Filled in from your{" "}
              <Link href={routes.profile} className="font-semibold underline" style={{ color: "var(--color-accent)" }}>
                trip preferences
              </Link>
            </span>
          </p>
        )}

        <div className="wp-segmented mt-6 max-w-full overflow-x-auto" role="tablist" aria-label="Trip form steps">
          {STEPS.map((step) => (
            <button
              key={step.number}
              type="button"
              role="tab"
              id={`create-step-${step.number}`}
              aria-selected={currentStep === step.number}
              aria-controls="create-step-panel"
              className="wp-segment inline-flex items-center gap-2 whitespace-nowrap"
              onClick={() => goToStep(step.number)}
            >
              <span className="tabular-nums opacity-60" aria-hidden="true">{step.number}</span>
              {/* On a phone only the open step is named, so every step fits without scrolling. */}
              <span className={currentStep === step.number ? undefined : "sr-only sm:not-sr-only"}>{step.label}</span>
            </button>
          ))}
        </div>
      </div>

      {!authLoading && !currentUser && (
        <div className="wp-panel mb-6 flex flex-col justify-between gap-3 p-4 sm:flex-row sm:items-center">
          <p className="wp-body-sm font-semibold">Sign in to save your trip.</p>
          <div className="flex shrink-0 items-center gap-2">
            <Button href={routes.login} size="sm">Log In</Button>
            <Button href={routes.createAccount} variant="secondary" size="sm">Sign Up</Button>
          </div>
        </div>
      )}

      {/* A problem no field shows (signing in, the server): field problems are marked on their fields instead. */}
      {fieldErrors.general && missing.length === 0 && (
        <div
          role="alert"
          className="wp-body-sm mb-6 flex items-center gap-2 rounded-(--radius-md) border border-(color:--color-error) bg-(color:--color-error-subtle) p-3.5 font-medium text-(color:--color-error)"
        >
          <Icon name="triangle-alert" size={14} />
          <span>{fieldErrors.general}</span>
        </div>
      )}

      <div
        role="tabpanel"
        id="create-step-panel"
        aria-labelledby={`create-step-${currentStep}`}
        className="wp-panel p-6 md:p-8"
      >
        {/* STEP 1: where, when and how much */}
        {currentStep === 1 && (
          <div>
            <FormSection>
              <div className="wp-segmented w-fit max-w-full" role="group" aria-label="Trip type">
                {(
                  [
                    { value: "destination", label: "Destination trip", icon: "map-pin" },
                    { value: "road_trip", label: "Road trip", icon: "car" },
                  ] as const
                ).map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    aria-pressed={tripType === option.value}
                    disabled={isEditing && tripType !== option.value}
                    onClick={() => chooseTripType(option.value)}
                    className="wp-segment inline-flex items-center gap-2 whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Icon name={option.icon} size={15} />
                    {option.label}
                  </button>
                ))}
              </div>
              <Input
                label={<>Trip name <span className="text-(color:--color-error)">*</span></>}
                type="text"
                value={tripName}
                onChange={(e) => {
                  setTripName(e.target.value);
                  if (fieldErrors.name) setFieldErrors((prev) => ({ ...prev, name: undefined, general: undefined }));
                }}
                placeholder='e.g. "Summer in Spain"'
                error={fieldErrors.name}
              />
            </FormSection>

            <FormSection>
              {/* Where the trip goes is fixed once it's made: editing keeps it. */}
              <fieldset disabled={isEditing} className="contents">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <LocationPicker
                      id={tripType === "destination" ? "starting-city-dest" : "starting-city"}
                      label="Starting City"
                      required
                      value={startingCity}
                      onQueryChange={setStartingCityQuery}
                      onChange={async (place) => {
                        setStartingCity(place);
                        setFieldErrors((prev) => ({ ...prev, startingCity: undefined, general: undefined }));
                        if (place) await recheckRoute(place, endingCity);
                      }}
                      placeholder={tripType === "destination" ? "e.g. New York, NY" : "e.g. Nashville, TN"}
                      error={fieldErrors.startingCity}
                    />
                    <AvoidNote names={avoided([startingCity])} />
                  </div>
                  {tripType === "destination" ? (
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
                      />
                      <AvoidNote names={avoided([primaryDestination])} />
                    </div>
                  ) : (
                    <div>
                      <LocationPicker
                        id="ending-city"
                        label={isRoundTrip ? "Destination" : "Ending City"}
                        required={!isRoundTrip}
                        value={endingCity}
                        onQueryChange={setEndingCityQuery}
                        onChange={async (place) => {
                          setEndingCity(place);
                          setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
                          if (place && startingCity) await recheckRoute(startingCity, place);
                        }}
                        placeholder="e.g. New Orleans, LA"
                        error={fieldErrors.endingCity}
                      />
                      <AvoidNote names={avoided([endingCity])} />
                    </div>
                  )}
                </div>
              </fieldset>

              {tripType === "road_trip" && (
                <SwitchRow
                  id="round-trip-label"
                  label="Round trip"
                  checked={isRoundTrip}
                  onToggle={() => void toggleRoundTrip()}
                  disabled={isEditing}
                />
              )}

              {/* Editable when editing too: places can be removed and added, then the trip is planned again. */}
              {tripType === "destination" ? (
                <LocationMultiPicker
                  label="Additional Stops"
                  placeholder="Search another stop..."
                  places={additionalStops}
                  onAddPlace={(place) => setAdditionalStops((prev) => [...prev, place])}
                  onRemovePlace={(placeId) => setAdditionalStops((prev) => prev.filter((p) => p.placeId !== placeId))}
                />
              ) : (
                <LocationMultiPicker
                  label="Stops Along the Way"
                  placeholder="Search waypoint or attraction..."
                  places={stopsAlongWay}
                  error={fieldErrors.stopsAlongWay}
                  candidateError={stopCandidateError}
                  isLoading={isValidatingRoute}
                  onCandidateChange={async (place) => {
                    if (!place) {
                      setStopCandidateError(null);
                      return;
                    }
                    const res = await checkStopAvailability(place, startingCity, endingCity, isRoundTrip);
                    setStopCandidateError(
                      res.valid ? null : res.error || "This trip has no available routes between the selected destinations."
                    );
                  }}
                  onAddPlace={async (place) => {
                    const res = await checkStopAvailability(place, startingCity, endingCity, isRoundTrip);
                    if (!res.valid) {
                      const msg = res.error || "This trip has no available routes between the selected destinations.";
                      setStopCandidateError(msg);
                      setFieldErrors((prev) => ({ ...prev, stopsAlongWay: msg, general: msg }));
                      return;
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
                    const effectiveEnd = endingCity ?? (isRoundTrip ? startingCity : null);
                    const res = await checkRoadTripRoute(startingCity, effectiveEnd, remaining, isRoundTrip);
                    if (res.valid) {
                      setFieldErrors((prev) => ({
                        ...prev,
                        stopsAlongWay: undefined,
                        endingCity: undefined,
                        general: prev.general === routeError ? undefined : prev.general,
                      }));
                    }
                  }}
                />
              )}
              <AvoidNote names={avoided(tripType === "destination" ? additionalStops : stopsAlongWay)} />
            </FormSection>

            <FormSection>
              <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-3">
                <Input
                  label={<>Departure <span className="text-(color:--color-error)">*</span></>}
                  type="date"
                  min={getTodayDateString()}
                  value={departureDate}
                  onChange={(e) => changeDates(e.target.value, returnDate)}
                  error={fieldErrors.departureDate}
                />
                {/* The trip's length sits at the top right, on the Return label's line (road and destination trips alike) */}
                <div className="relative">
                  {dayCount ? (
                    <span id="trip-day-count" aria-live="polite"
                      className="pointer-events-none absolute right-0 top-0 text-xs font-semibold text-(color:--color-text-secondary)">
                      {dayCount} {dayCount === 1 ? "day" : "days"}
                    </span>
                  ) : null}
                  <Input
                    label={<>Return <span className="text-(color:--color-error)">*</span></>}
                    type="date"
                    min={departureDate || getTodayDateString()}
                    value={returnDate}
                    onChange={(e) => changeDates(departureDate, e.target.value)}
                    error={fieldErrors.returnDate}
                    aria-describedby={dayCount ? "trip-day-count" : undefined}
                  />
                </div>
                <div className="wp-field">
                  <label htmlFor="trip-budget" className="wp-label">
                    Budget per person <span className="text-(color:--color-error)">*</span>
                  </label>
                  <div className="relative">
                    <span className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-sm font-medium text-(color:--color-text-secondary)">
                      $
                    </span>
                    <input
                      id="trip-budget"
                      type="text"
                      inputMode="decimal"
                      value={budget}
                      onChange={(e) => {
                        setBudget(e.target.value);
                        if (fieldErrors.budget) setFieldErrors((prev) => ({ ...prev, budget: undefined, general: undefined }));
                      }}
                      placeholder="e.g. 4500"
                      aria-invalid={Boolean(fieldErrors.budget) || undefined}
                      aria-describedby={fieldErrors.budget ? "trip-budget-helper" : undefined}
                      className="wp-control"
                      style={{ paddingLeft: "1.75rem" }}
                    />
                  </div>
                  {fieldErrors.budget && (
                    <p id="trip-budget-helper" className="wp-helper wp-helper--error" role="alert">
                      {fieldErrors.budget}
                    </p>
                  )}
                </div>
              </div>
            </FormSection>
          </div>
        )}

        {/* STEP 2: getting there, and where to stay */}
        {currentStep === 2 && (
          <div>
            {tripType === "destination" ? (
              <FormSection>
                <SwitchRow
                  id="suggest-flights-label"
                  label="Suggest flights"
                  icon="plane"
                  checked={suggestTransport}
                  onToggle={() => {
                    userEditedTransport.current = true;
                    setSuggestTransportAutoFilled(false);
                    setSuggestTransport(!suggestTransport);
                  }}
                />
                {suggestTransport && (
                  <div className="grid gap-3">
                    <h2 className="wp-label">Airlines</h2>
                    <div className="flex flex-wrap gap-2" role="group" aria-label="Airlines">
                      {AIRLINE_OPTIONS.filter((airline) => airline.value).map((airline) => (
                        <IncludeExcludeChip
                          key={airline.value}
                          label={airline.label}
                          state={stateOf(airline.value, airlineLists)}
                          onCycle={() => setAirlineLists(cycleState(airline.value, airlineLists))}
                          onToggleInclude={() => setAirlineLists(toggleState(airline.value, "include", airlineLists))}
                          onToggleExclude={() => setAirlineLists(toggleState(airline.value, "exclude", airlineLists))}
                        />
                      ))}
                    </div>
                  </div>
                )}
              </FormSection>
            ) : (
              <FormSection
                title="Daily driving"
                aside={
                  <div className="relative w-24">
                    <input
                      type="number"
                      min="50"
                      max="1500"
                      value={dailyDrivingDistance}
                      onChange={(e) => {
                        setDailyDrivingDistance(e.target.value);
                        if (fieldErrors.dailyDrivingDistance) {
                          setFieldErrors((prev) => ({ ...prev, dailyDrivingDistance: undefined, general: undefined }));
                        }
                      }}
                      placeholder="300"
                      aria-label="Daily driving distance in miles (50 to 1,500)"
                      aria-invalid={Boolean(fieldErrors.dailyDrivingDistance) || undefined}
                      className="wp-control text-center [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                      style={{ minHeight: "2rem", paddingBlock: "0.25rem", paddingRight: "2rem" }}
                    />
                    <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs text-(color:--color-text-secondary)">
                      mi
                    </span>
                  </div>
                }
              >
                <input
                  type="range"
                  min="50"
                  max="800"
                  step="25"
                  value={dailyDrivingDistance || "300"}
                  onChange={(e) => {
                    setDailyDrivingDistance(e.target.value);
                    if (fieldErrors.dailyDrivingDistance) {
                      setFieldErrors((prev) => ({ ...prev, dailyDrivingDistance: undefined, general: undefined }));
                    }
                  }}
                  aria-label="Daily driving distance in miles"
                  className="h-1.5 w-full cursor-pointer accent-(color:--color-accent)"
                />
                {fieldErrors.dailyDrivingDistance && (
                  <p className="wp-helper wp-helper--error" role="alert">{fieldErrors.dailyDrivingDistance}</p>
                )}
              </FormSection>
            )}

            <FormSection>
              <SwitchRow
                id="suggest-hotels-label"
                label="Suggest places to stay"
                icon="hotel"
                checked={suggestHotels}
                onToggle={() => {
                  userEditedHotels.current = true;
                  setSuggestHotelsAutoFilled(false);
                  setSuggestHotels(!suggestHotels);
                }}
              />
              {suggestHotels && (
                <>
                  <div className="flex flex-wrap gap-2" role="group" aria-label="Places to stay">
                    {ACCOMMODATION_OPTIONS.map((option) => (
                      <IncludeExcludeChip
                        key={option}
                        label={option}
                        state={stateOf(option, accommodationLists)}
                        onCycle={() => setAccommodationLists(cycleState(option, accommodationLists))}
                        onToggleInclude={() => setAccommodationLists(toggleState(option, "include", accommodationLists))}
                        onToggleExclude={() => setAccommodationLists(toggleState(option, "exclude", accommodationLists))}
                      />
                    ))}
                  </div>
                </>
              )}
            </FormSection>
          </div>
        )}

        {/* STEP 3: pace, styles and places */}
        {currentStep === 3 && (
          <div>
            <FormSection title="Pace">
              <div className="wp-segmented w-fit max-w-full" role="group" aria-label="Pace">
                {PACES.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    aria-pressed={pacing === option.value}
                    title={option.hint}
                    onClick={() => {
                      userEditedPacing.current = true;
                      setPacingAutoFilled(false);
                      setPacing(option.value);
                    }}
                    className="wp-segment whitespace-nowrap"
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </FormSection>

            <FormSection
              title="Trip styles"
              aside={
                (selectedStyles.length > 0 || excludedStyles.length > 0) && (
                  <div className="wp-caption flex items-center gap-2 text-(color:--color-text-secondary)">
                    <span>{selectedStyles.length} included</span>
                    <span aria-hidden="true">·</span>
                    <span>{excludedStyles.length} excluded</span>
                    <button
                      type="button"
                      onClick={clearStyles}
                      className="ml-1 cursor-pointer border-0 bg-transparent p-0 font-semibold underline"
                    >
                      Clear
                    </button>
                  </div>
                )
              }
            >
              <div className="flex flex-wrap gap-2" role="group" aria-label="Trip styles">
                {AVAILABLE_STYLES.map((opt) => (
                  <IncludeExcludeChip
                    key={opt.value}
                    label={opt.label}
                    hint={opt.description}
                    state={stateOf(opt.value, styleLists)}
                    onCycle={() => cycleSelectedStyle(opt.value)}
                    onToggleInclude={() => toggleSelectedStyle(opt.value)}
                    onToggleExclude={() => toggleExcludedStyle(opt.value)}
                  />
                ))}
              </div>
            </FormSection>

            <FormSection>
              <MustVisitPicker
                id="must-visit-search"
                context={mustVisitContext}
                value={mustVisit}
                // Editing a saved trip: a place another member added can't be taken off from here (the save would be
                // refused), unless you own the trip.
                canRemove={(place) =>
                  (Boolean(currentUser) && editingTrip?.tripMembers?.[currentUser?.uid ?? ""]?.role === "owner") ||
                  // A place the group voted for is the owner's to remove (a veto).
                  (!place.addedByVote && (!place.addedBy || place.addedBy === currentUser?.uid))
                }
                onChange={(places) => {
                  setMustVisit(places);
                  setMustVisitNotice(null);
                  if (fieldErrors.mustVisit) {
                    setFieldErrors((prev) => ({ ...prev, mustVisit: undefined, general: undefined }));
                  }
                }}
                missingContextText={
                  tripType === "destination"
                    ? "Choose a destination in Trip Basics first."
                    : "Choose your starting and ending cities in Trip Basics first."
                }
              />
              {mustVisitNotice && <p className="wp-caption text-(color:--color-warning)">{mustVisitNotice}</p>}
              {fieldErrors.mustVisit && (
                <p className="wp-helper wp-helper--error" role="alert">{fieldErrors.mustVisit}</p>
              )}
            </FormSection>

            <FormSection>
              <OffPathDistanceField
                plain
                tripType={tripType}
                value={detourKm}
                onChange={onOffPathChange}
                error={fieldErrors.detourKm}
                placeName={primaryDestination?.name}
              />
            </FormSection>

            <FormSection>
              <LocationMultiPicker
                label="Places to avoid"
                placeholder="Search a place to avoid..."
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
            </FormSection>
          </div>
        )}

        {/* STEP 4: REVIEW */}
        {currentStep === 4 && (
          <div className="grid gap-6">
            {missing.length > 0 && (
              <div
                role="alert"
                aria-label="What the trip still needs"
                className="wp-body-sm grid gap-2 rounded-(--radius-md) border border-(color:--color-error) bg-(color:--color-error-subtle) p-4"
              >
                <p className="font-semibold text-(color:--color-error)">Before your trip can be created:</p>
                <ul className="grid gap-1.5">
                  {missing.map(([key, message]) => (
                    <li key={key} className="flex flex-col items-start gap-1 sm:flex-row sm:justify-between sm:gap-3">
                      <span className="text-(color:--color-text-primary)">
                        <span className="font-semibold">{FIELD_LABELS[key]}:</span> {message}
                      </span>
                      <button
                        type="button"
                        onClick={() => goToStep(FIELD_STEP[key])}
                        className="shrink-0 cursor-pointer border-0 bg-transparent p-0 font-semibold text-(color:--color-error) underline"
                      >
                        Fix in {STEPS[FIELD_STEP[key] - 1].label}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="grid gap-1">
              <span className="wp-eyebrow">{tripType === "destination" ? "Destination trip" : "Road trip"}</span>
              <h2 className="wp-h3">{tripName.trim() || "Untitled trip"}</h2>
            </div>

            <dl className="divide-y divide-(color:--color-border) border-t border-(color:--color-border)">
              {reviewRows.map((row) => (
                <div key={row.label} className="grid grid-cols-[6.5rem_1fr] gap-3 py-3 sm:grid-cols-[9rem_1fr]">
                  <dt className="wp-label pt-0.5" style={{ color: "var(--color-text-secondary)" }}>{row.label}</dt>
                  <dd className="wp-body-sm flex min-w-0 items-start justify-between gap-3">
                    <span className="min-w-0 break-words">{row.value}</span>
                    <button
                      type="button"
                      onClick={() => goToStep(row.step)}
                      aria-label={`Edit ${row.label.toLowerCase()}`}
                      className="wp-caption shrink-0 cursor-pointer border-0 bg-transparent p-0 font-semibold text-(color:--color-text-secondary) underline hover:text-(color:--color-text-primary)"
                    >
                      Edit
                    </button>
                  </dd>
                </div>
              ))}
            </dl>

            {creationStage && <TripCreationProgress key={creationStage} stage={creationStage} />}
          </div>
        )}

        <div className="mt-8 flex items-center justify-between gap-3 border-t border-(color:--color-border) pt-6">
          <Button variant="secondary" onClick={handleBack}>
            {currentStep === 1 ? "Cancel" : "Back"}
          </Button>
          {currentStep < STEPS.length ? (
            <Button onClick={handleNext}>Continue</Button>
          ) : (
            <Button onClick={handleOpenTripPlan} loading={isSubmitting}>
              {isSubmitting ? "Generating..." : isEditing ? "Save & regenerate" : "Open trip plan"}
            </Button>
          )}
        </div>
      </div>
    </main>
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
