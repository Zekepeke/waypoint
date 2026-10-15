"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import UserMenu from "@/components/auth/UserMenu";
import { routes } from "@/lib/routes";
import {
  ApiError,
  getTrip,
  getTripPlan,
  generateTripPlan,
  updateTripDates,
  savePlanDays,
  cancelPlacePhotoLookups,
  prefetchPlacePhotos,
  setPhotoTrip,
  type TripResponse,
  type TripPlanResponse,
  type PlanDay,
  type PlanDayWeather,
  type PlanActivityWeather,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import PlaceImage from "@/components/PlaceImage";
import PlaceFacts from "@/components/PlaceFacts";
import { useAuth } from "@/context/AuthContext";
import {
  TripDateRangePicker,
  getTodayDateString,
  getTripDayCount,
  persistTripDatesToStorage,
  readPersistedTripDates,
  validateTripDateRange,
  DayWeatherTile,
  ActivityWeatherTile,
  TemperatureUnitToggle,
  useTemperatureUnit,
  TimeRangeEditor,
  InsertStopPicker,
  insertVisit,
  removeVisit,
  retimeVisit,
  visitFromSuggestion,
  visitsOn,
  planDays,
  suggestionsForSlot,
  toMinutes,
  toClock,
  toPlanEdit,
  validateModifiedLocations,
  readSharedTripWorkspace,
  saveSharedTripWorkspace,
} from "@/components/calendar";
import {
  adaptPlanToTripLocations,
  formatPlanDate,
  type PlanDaySummary,
} from "@/lib/tripAdapter";
import type { TripLocation, SwapSuggestion } from "@/app/trip-planning/page";

// Types for Calendar Timeline
export type CalendarItemType = "activity" | "meal" | "transit";

export interface CalendarActivityItem {
  id: string;
  type: "activity";
  dayNumber: number;
  planDate?: string;
  name: string;
  category: string;
  startTime: string;
  endTime: string;
  durationMinutes: number;
  placeId?: string | null;
  formattedAddress?: string | null;
  description?: string | null;
  reasons?: string[];
  imageUrl?: string | null;
  /** What the trip stored about this place's photo (see PlaceImage's `stored`). */
  stored?: { placeId?: string | null; imageCredit?: string | null; imageCreditUrl?: string | null; photoChecked?: boolean };
  rating?: number | null;
  userRatingsTotal?: number | null;
  travelMinutesFromPrevious?: number;
  travelMode?: "drive" | "walk";
  latitude?: number | null;
  longitude?: number | null;
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
  openingHours?: string | null;
  mustVisit?: boolean;
  summary?: string | null;
  about?: string | null;
  website?: string | null;
  phone?: string | null;
  wikipediaUrl?: string | null;
  estimatedCostUsd?: number | null;
  costNote?: string | null;
}

export interface CalendarMealItem {
  id: string;
  type: "meal";
  dayNumber: number;
  planDate?: string;
  name: string;
  category: string;
  mealType: "Breakfast" | "Lunch" | "Dinner" | "Meal Break";
  startTime: string;
  endTime: string;
  durationMinutes: number;
  placeId?: string | null;
  formattedAddress?: string | null;
  description?: string | null;
  imageUrl?: string | null;
  /** What the trip stored about this place's photo (see PlaceImage's `stored`). */
  stored?: { placeId?: string | null; imageCredit?: string | null; imageCreditUrl?: string | null; photoChecked?: boolean };
  latitude?: number | null;
  longitude?: number | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  travelMinutesFromPrevious?: number;
  travelMode?: "drive" | "walk";
  reasons?: string[];
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
  openingHours?: string | null;
  mustVisit?: boolean;
  summary?: string | null;
  about?: string | null;
  website?: string | null;
  phone?: string | null;
  wikipediaUrl?: string | null;
  estimatedCostUsd?: number | null;
  costNote?: string | null;
}

export interface CalendarTransitItem {
  id: string;
  type: "transit";
  fromName: string;
  toName: string;
  durationMinutes: number;
  mode: "drive" | "walk";
}

export type CalendarTimelineItem =
  | CalendarActivityItem
  | CalendarMealItem
  | CalendarTransitItem;

export interface CalendarDayData {
  dayNumber: number;
  dayIndex: number;
  dateStr: string;
  formattedDate: string;
  weekday: string;
  stopName: string;
  weather?: PlanDayWeather | null;
  items: CalendarTimelineItem[];
  totalActivities: number;
  totalMeals: number;
  totalTransitMinutes: number;
}

// Format time string "09:00" -> "9:00 AM"
function formatTime(timeStr?: string | null): string {
  if (!timeStr) return "";
  const parts = timeStr.split(":");
  if (parts.length < 2) return timeStr;
  const hours = parseInt(parts[0], 10);
  const minutes = parts[1].slice(0, 2);
  if (isNaN(hours)) return timeStr;
  const ampm = hours >= 12 ? "PM" : "AM";
  const h12 = hours % 12 || 12;
  return `${h12}:${minutes} ${ampm}`;
}

// Convert "HH:MM" to minutes from midnight
function timeToMinutes(timeStr?: string | null): number {
  if (!timeStr) return 0;
  const parts = timeStr.split(":");
  const h = parseInt(parts[0], 10) || 0;
  const m = parseInt(parts[1], 10) || 0;
  return h * 60 + m;
}

// Format duration minutes into "1 hr 30 mins"
function formatDuration(minutes: number): string {
  if (minutes <= 0) return "15 mins";
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h > 0 && m > 0) return `${h} hr ${m} min`;
  if (h > 0) return `${h} hr${h > 1 ? "s" : ""}`;
  return `${m} mins`;
}

// Determine meal type based on time
function getMealTypeFromTime(startTimeStr: string): "Breakfast" | "Lunch" | "Dinner" {
  const m = timeToMinutes(startTimeStr);
  if (m < 11 * 60) return "Breakfast";
  if (m < 16 * 60) return "Lunch";
  return "Dinner";
}

// Haversine distance in kilometers
function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLon = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos((lat1 * Math.PI) / 180) *
      Math.cos((lat2 * Math.PI) / 180) *
      Math.sin(dLon / 2) *
      Math.sin(dLon / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return R * c;
}

// Consistent with Recommendation System: walk_max_km = 1.5 km (with 1.3 detour factor)
function determineTransitMode(
  prevLoc?: { lat?: number | null; lng?: number | null } | null,
  currLoc?: { lat?: number | null; lng?: number | null } | null,
  durationMinutes?: number
): "drive" | "walk" {
  if (
    prevLoc?.lat != null &&
    prevLoc?.lng != null &&
    currLoc?.lat != null &&
    currLoc?.lng != null
  ) {
    const km = haversineKm(prevLoc.lat, prevLoc.lng, currLoc.lat, currLoc.lng) * 1.3;
    return km <= 1.5 ? "walk" : "drive";
  }
  return (durationMinutes ?? 0) <= 15 ? "walk" : "drive";
}

function buildCalendarDaysFromLocations(
  locations: TripLocation[],
  daysSummary: PlanDaySummary[],
  rawPlanDays?: PlanDay[]
): CalendarDayData[] {
  const orderedDays = planDays(daysSummary, locations);
  if (orderedDays.length === 0) return [];

  // Map placeId pairs to backend travelMinutesFromPrevious when available
  const travelMinutesMap = new Map<string, number>();
  (rawPlanDays ?? []).forEach((rDay) => {
    const acts = rDay.activities ?? [];
    for (let i = 1; i < acts.length; i++) {
      const prevKey = acts[i - 1].placeId || acts[i - 1].name;
      const currKey = acts[i].placeId || acts[i].name;
      if (acts[i].travelMinutesFromPrevious != null) {
        travelMinutesMap.set(`${prevKey}:::${currKey}`, acts[i].travelMinutesFromPrevious!);
      }
    }
  });

  return orderedDays.map((day, dayIdx) => {
    const dayNumber = day.dayNumber;
    const dateStr = day.planDate || "";
    let formattedDate = day.dayDate || `Day ${dayNumber}`;
    let weekday = `Day ${dayNumber}`;

    if (dateStr) {
      try {
        const parts = dateStr.split("-");
        if (parts.length === 3) {
          const d = new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, parseInt(parts[2], 10));
          if (!isNaN(d.getTime())) {
            formattedDate = d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
            weekday = d.toLocaleDateString("en-US", { weekday: "long" });
          }
        }
      } catch {
        // fallback
      }
    }

    const stopName =
      day.dayTitle.replace(/^Day\s+\d+\s*[·•-]\s*/i, "").trim() ||
      rawPlanDays?.[dayIdx]?.stopName ||
      `Day ${dayNumber}`;

    const dayVisits = visitsOn(locations, dayNumber);
    const items: CalendarTimelineItem[] = [];
    let prevLoc: TripLocation | null = null;
    let totalActivities = 0;
    let totalMeals = 0;
    let totalTransitMinutes = 0;

    dayVisits.forEach((loc, actIdx) => {
      const isMeal = Boolean(
        loc.isMeal ||
          loc.category?.toLowerCase() === "meal" ||
          loc.category?.toLowerCase() === "food"
      );
      const startTime = loc.startTime || (actIdx === 0 ? "09:00" : "13:00");
      const endTime = loc.endTime || (actIdx === 0 ? "11:00" : "15:00");
      const startMin = timeToMinutes(startTime);
      const endMin = timeToMinutes(endTime);
      const durationMinutes = Math.max(15, endMin > startMin ? endMin - startMin : 60);

      let transitMin: number | undefined;
      if (prevLoc) {
        const pairKey = `${prevLoc.placeId || prevLoc.name}:::${loc.placeId || loc.name}`;
        if (travelMinutesMap.has(pairKey)) {
          transitMin = travelMinutesMap.get(pairKey);
        } else if (
          prevLoc.latitude != null &&
          prevLoc.longitude != null &&
          loc.latitude != null &&
          loc.longitude != null
        ) {
          const distKm = haversineKm(prevLoc.latitude, prevLoc.longitude, loc.latitude, loc.longitude) * 1.3;
          transitMin = distKm <= 1.5 ? Math.max(5, Math.round((distKm / 4.8) * 60)) : Math.max(8, Math.round((distKm / 35) * 60));
        } else {
          const prevEnd = timeToMinutes(prevLoc.endTime);
          transitMin = startMin > prevEnd ? Math.min(60, startMin - prevEnd) : 15;
        }
      }

      const transitMode = determineTransitMode(
        prevLoc ? { lat: prevLoc.latitude, lng: prevLoc.longitude } : null,
        { lat: loc.latitude, lng: loc.longitude },
        transitMin
      );

      if (prevLoc && transitMin && transitMin > 0) {
        items.push({
          id: `transit-${dayNumber}-${actIdx}-${loc.id}`,
          type: "transit",
          fromName: prevLoc.name,
          toName: loc.name,
          durationMinutes: transitMin,
          mode: transitMode,
        });
        totalTransitMinutes += transitMin;
      }

      const storedPhoto = {
        placeId: loc.placeId,
        imageCredit: loc.imageCredit,
        imageCreditUrl: loc.imageCreditUrl,
        photoChecked: loc.photoChecked,
      };

      if (isMeal) {
        totalMeals++;
        const mealType = getMealTypeFromTime(startTime);
        items.push({
          id: loc.id,
          type: "meal",
          dayNumber,
          planDate: dateStr,
          name: loc.name || `${mealType} Break`,
          category: loc.category || "restaurant",
          mealType,
          startTime,
          endTime,
          durationMinutes,
          placeId: loc.placeId,
          formattedAddress: loc.formattedAddress || stopName,
          description: loc.description || `Recommended ${mealType.toLowerCase()} stop in ${stopName}.`,
          imageUrl: loc.imageUrl || null,
          stored: storedPhoto,
          latitude: loc.latitude,
          longitude: loc.longitude,
          rating: loc.rating,
          userRatingsTotal: loc.userRatingsTotal,
          travelMinutesFromPrevious: transitMin,
          travelMode: transitMode,
          reasons: loc.reasons ?? undefined,
          weather: loc.weather ?? null,
          dayWeather: day.dayWeather ?? null,
          openingHours: loc.openingHours ?? null,
          mustVisit: loc.mustVisit,
          summary: loc.summary,
          about: loc.about,
          website: loc.website,
          phone: loc.phone,
          wikipediaUrl: loc.wikipediaUrl,
          estimatedCostUsd: loc.estimatedCostUsd,
          costNote: loc.costNote,
        });
      } else {
        totalActivities++;
        items.push({
          id: loc.id,
          type: "activity",
          dayNumber,
          planDate: dateStr,
          name: loc.name,
          category: loc.category || loc.type || "Sightseeing",
          startTime,
          endTime,
          durationMinutes,
          placeId: loc.placeId,
          formattedAddress: loc.formattedAddress || stopName,
          description: loc.description || `Highlights and curated sights in ${stopName}.`,
          reasons: loc.reasons ?? undefined,
          imageUrl: loc.imageUrl || null,
          stored: storedPhoto,
          rating: loc.rating,
          userRatingsTotal: loc.userRatingsTotal,
          travelMinutesFromPrevious: transitMin,
          travelMode: transitMode,
          latitude: loc.latitude,
          longitude: loc.longitude,
          weather: loc.weather ?? null,
          dayWeather: day.dayWeather ?? null,
          openingHours: loc.openingHours ?? null,
          mustVisit: loc.mustVisit,
          summary: loc.summary,
          about: loc.about,
          website: loc.website,
          phone: loc.phone,
          wikipediaUrl: loc.wikipediaUrl,
          estimatedCostUsd: loc.estimatedCostUsd,
          costNote: loc.costNote,
        });
      }

      prevLoc = loc;
    });

    return {
      dayNumber,
      dayIndex: dayIdx,
      dateStr,
      formattedDate,
      weekday,
      stopName,
      weather: day.dayWeather ?? null,
      items,
      totalActivities,
      totalMeals,
      totalTransitMinutes,
    };
  });
}

function CalendarPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");
  const { firebaseUser } = useAuth();
  const [isAccessDenied, setIsAccessDenied] = useState<boolean>(false);
  const [tempUnit, setTempUnit] = useTemperatureUnit();

  const initialCachedWorkspace = useMemo(
    () => readSharedTripWorkspace(tripId, firebaseUser?.uid),
    [tripId, firebaseUser?.uid]
  );

  const [trip, setTrip] = useState<TripResponse | null>(
    () => initialCachedWorkspace?.trip ?? null
  );
  const myRole = firebaseUser ? trip?.tripMembers?.[firebaseUser.uid]?.role : undefined;
  const canEditPlan = Boolean(!tripId || myRole === "owner" || myRole === "editor");
  const [loading, setLoading] = useState<boolean>(() =>
    Boolean(
      tripId &&
        !(
          initialCachedWorkspace &&
          (initialCachedWorkspace.locations.length > 0 ||
            initialCachedWorkspace.days.length > 0)
        )
    )
  );
  const [error, setError] = useState<string | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [editWarning, setEditWarning] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [isUpdatingDates, setIsUpdatingDates] = useState(false);
  const [isSavingEdit, setIsSavingEdit] = useState(false);
  const [customDates, setCustomDates] = useState<{ startDate: string; endDate: string } | null>(() => {
    const persisted = readPersistedTripDates(tripId);
    if (persisted) return persisted;
    if (initialCachedWorkspace?.startDate && initialCachedWorkspace?.endDate) {
      return {
        startDate: initialCachedWorkspace.startDate,
        endDate: initialCachedWorkspace.endDate,
      };
    }
    return null;
  });

  // Shared itinerary state (hydrated immediately from shared workspace cache when available)
  const [locations, setLocations] = useState<TripLocation[]>(
    () => initialCachedWorkspace?.locations ?? []
  );
  const [planDaysState, setPlanDaysState] = useState<PlanDaySummary[]>(
    () => initialCachedWorkspace?.days ?? []
  );
  const [additionalStops, setAdditionalStops] = useState<SwapSuggestion[]>(
    () => initialCachedWorkspace?.additionalStops ?? []
  );
  const [rawPlanDays, setRawPlanDays] = useState<PlanDay[]>(
    () => initialCachedWorkspace?.rawPlanDays ?? []
  );

  // Inline editing state on calendar cards
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [insertSlotIndex, setInsertSlotIndex] = useState<number | null>(null);
  const [draggedSuggestion, setDraggedSuggestion] = useState<SwapSuggestion | null>(null);
  const [isDragOverTimeline, setIsDragOverTimeline] = useState(false);

  // View state: 'day' (detailed daily timeline), 'full' (all days multi-column overview), 'month' (classic monthly calendar grid)
  const [viewMode, setViewMode] = useState<"day" | "full" | "month">("day");
  const [selectedDayNumber, setSelectedDayNumber] = useState<number>(1);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);

  // Month grid view state: year and month index (0-11)
  const [gridMonthDate, setGridMonthDate] = useState<Date>(() => {
    const firstIso =
      initialCachedWorkspace?.days?.[0]?.planDate ||
      initialCachedWorkspace?.startDate ||
      initialCachedWorkspace?.trip?.startDate;
    if (firstIso) {
      const parts = firstIso.split("-");
      if (parts.length === 3) {
        const parsed = new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, 1);
        if (!isNaN(parsed.getTime())) return parsed;
      }
    }
    return new Date();
  });

  const calendarDays = useMemo(
    () => buildCalendarDaysFromLocations(locations, planDaysState, rawPlanDays),
    [locations, planDaysState, rawPlanDays]
  );

  const selectedItem = useMemo(() => {
    if (!selectedItemId) return null;
    for (const day of calendarDays) {
      for (const item of day.items) {
        if (item.type !== "transit" && item.id === selectedItemId) {
          return item;
        }
      }
    }
    return null;
  }, [calendarDays, selectedItemId]);

  const selectedLocation = useMemo(() => {
    if (!selectedItemId) return null;
    return locations.find((l) => l.id === selectedItemId) ?? null;
  }, [locations, selectedItemId]);

  function applyPlanToCalendarState(plan: TripPlanResponse | null, tripObj: TripResponse | null) {
    const adapted = adaptPlanToTripLocations(plan, tripObj);
    setLocations(adapted.locations);
    setPlanDaysState(adapted.days);
    setAdditionalStops(adapted.additionalStops);
    setRawPlanDays(plan?.days ?? []);
  }

  /**
   * Validates and saves schedule edits made on the Calendar page,
   * enforcing opening-hours checks, conflict shift warnings, and backend persistence.
   */
  async function commitCalendarEdit(
    nextLocations: TripLocation[],
    primaryIds: string[],
    statusMessage?: string,
    daysOverride?: PlanDaySummary[]
  ): Promise<boolean> {
    if (!canEditPlan) {
      setEditError("You have view-only access to this trip.");
      return false;
    }
    const editDays = planDays(daysOverride ?? planDaysState, nextLocations);
    const startDateRef = customDates?.startDate || trip?.startDate || editDays[0]?.planDate;
    const issues = validateModifiedLocations(
      locations,
      nextLocations,
      primaryIds,
      editDays,
      startDateRef
    );
    if (issues.error) {
      setEditError(issues.error);
      return false;
    }

    setEditError(null);
    if (issues.warning) {
      setEditWarning(issues.warning);
    } else {
      setEditWarning(null);
    }

    setLocations(nextLocations);
    if (statusMessage) setNotice(statusMessage);

    if (!tripId || editDays.some((d) => !d.planDate)) return true;

    setIsSavingEdit(true);
    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const savedDays = await savePlanDays(tripId, toPlanEdit(nextLocations, editDays), token);
      if (savedDays && savedDays.length > 0) {
        const adapted = adaptPlanToTripLocations(
          {
            tripId,
            status: "ready",
            stops: [],
            days: savedDays,
            legs: [],
            suggestions: [],
          },
          trip
        );
        setLocations(adapted.locations);
        setPlanDaysState(adapted.days);
        setRawPlanDays(savedDays);
      }
    } catch (err) {
      setEditError(
        err instanceof Error ? err.message : "Could not save calendar change to the server."
      );
    } finally {
      setIsSavingEdit(false);
    }
    return true;
  }

  async function handleRetimeItem(
    itemId: string,
    nextStartTime: string,
    nextEndTime: string,
    nextDayNumber?: number
  ) {
    const target = locations.find((l) => l.id === itemId);
    if (!target) return;
    const currentDay = target.dayNumber ?? selectedDayNumber;
    const targetDay = nextDayNumber ?? currentDay;
    const allDays = planDays(planDaysState, locations);
    const dayMeta = allDays.find((d) => d.dayNumber === targetDay);
    const result = retimeVisit(
      locations,
      planDaysState,
      itemId,
      nextStartTime,
      nextEndTime,
      targetDay
    );
    const movedDays = targetDay !== currentDay;
    const ok = await commitCalendarEdit(
      result.locations,
      [itemId],
      movedDays
        ? `Moved "${target.name}" to Day ${targetDay} (${dayMeta?.dayDate || `Day ${targetDay}`}).`
        : `Updated schedule for "${target.name}".`
    );
    if (ok) {
      setEditingItemId(null);
      if (movedDays) {
        setSelectedDayNumber(targetDay);
      }
    }
  }

  async function handleMoveItemOrder(itemId: string, direction: -1 | 1) {
    const target = locations.find((l) => l.id === itemId);
    if (!target) return;
    const dayNum = target.dayNumber ?? selectedDayNumber;
    const dayList = visitsOn(locations, dayNum);
    const idx = dayList.findIndex((v) => v.id === itemId);
    const swapIdx = idx + direction;
    if (idx < 0 || swapIdx < 0 || swapIdx >= dayList.length) return;

    const currentVisit = dayList[idx];
    const neighborVisit = dayList[swapIdx];
    const currDur = Math.max(
      30,
      (toMinutes(currentVisit.endTime) ?? 600) - (toMinutes(currentVisit.startTime) ?? 540)
    );
    const neighborStart = toMinutes(neighborVisit.startTime) ?? 540;
    const nextStartMin =
      direction < 0
        ? neighborStart
        : Math.max(neighborStart + 15, (toMinutes(neighborVisit.endTime) ?? 600) - currDur + 15);
    const result = retimeVisit(
      locations,
      planDaysState,
      itemId,
      toClock(nextStartMin),
      toClock(nextStartMin + currDur),
      dayNum
    );
    await commitCalendarEdit(
      result.locations,
      [itemId],
      `Moved "${currentVisit.name}" ${direction < 0 ? "earlier" : "later"} on Day ${dayNum}.`
    );
  }

  async function handleDeleteItem(itemId: string) {
    const target = locations.find((l) => l.id === itemId);
    if (!target) return;
    const updated = removeVisit(locations, itemId);
    const ok = await commitCalendarEdit(updated, [], `Removed "${target.name}" from the trip plan.`);
    if (ok) {
      if (selectedItemId === itemId) setSelectedItemId(null);
      if (editingItemId === itemId) setEditingItemId(null);
    }
  }

  async function handleInsertSuggestedStop(place: SwapSuggestion, dayNumber: number, indexInDay: number) {
    const visit = visitFromSuggestion(place);
    const result = insertVisit(locations, planDaysState, dayNumber, indexInDay, visit);
    const ok = await commitCalendarEdit(
      result.locations,
      [visit.id],
      `Added "${place.name}" to Day ${dayNumber} and adjusted the schedule.`
    );
    if (ok) {
      setInsertSlotIndex(null);
    }
  }

  function adjustPlanDaysForRange(
    days: PlanDaySummary[],
    locs: TripLocation[],
    nextStartDate: string,
    nextEndDate: string
  ): { nextDays: PlanDaySummary[]; nextLocs: TripLocation[] } {
    const count = getTripDayCount(nextStartDate, nextEndDate) ?? Math.max(1, days.length);
    const addDays = (iso: string, offset: number) => {
      const [y, m, d] = iso.split("-").map(Number);
      const dt = new Date(Date.UTC(y, m - 1, d + offset));
      return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(
        dt.getUTCDate()
      ).padStart(2, "0")}`;
    };

    const nextDays: PlanDaySummary[] = [];
    for (let idx = 0; idx < count; idx++) {
      const dayNumber = idx + 1;
      const planDate = addDays(nextStartDate, idx);
      const dayDate = formatPlanDate(planDate) || `Day ${dayNumber}`;
      const existing = days[idx];
      const fallbackStop =
        existing?.dayTitle?.replace(/^Day\s+\d+\s*·\s*/i, "") ||
        days[days.length - 1]?.dayTitle?.replace(/^Day\s+\d+\s*·\s*/i, "") ||
        trip?.destinationSummary ||
        `Stop ${dayNumber}`;
      nextDays.push({
        dayNumber,
        planDate,
        dayTitle: `Day ${dayNumber} · ${fallbackStop}`,
        dayDate,
        dayWeather: existing?.dayWeather ?? null,
      });
    }

    const byDay = new Map(nextDays.map((d) => [d.dayNumber, d]));
    const nextLocs = locs
      .filter((l) => (l.dayNumber ?? 1) <= count)
      .map((l) => {
        const d = byDay.get(l.dayNumber ?? 1);
        return d
          ? {
              ...l,
              planDate: d.planDate,
              dayDate: d.dayDate,
              dayTitle: d.dayTitle,
            }
          : l;
      });

    return { nextDays, nextLocs };
  }

  async function handleCalendarDatesChange(nextStartDate: string, nextEndDate: string) {
    if (!canEditPlan) {
      setError("You have view-only access to this trip.");
      return;
    }
    const check = validateTripDateRange(nextStartDate, nextEndDate);
    if (!check.valid) {
      setError(check.error || "Please select a valid date range.");
      return;
    }

    setIsUpdatingDates(true);
    setError(null);
    persistTripDatesToStorage(tripId, nextStartDate, nextEndDate);
    setCustomDates({ startDate: nextStartDate, endDate: nextEndDate });
    setTrip((prev) => (prev ? { ...prev, startDate: nextStartDate, endDate: nextEndDate } : prev));

    const { nextDays, nextLocs } = adjustPlanDaysForRange(
      planDaysState,
      locations,
      nextStartDate,
      nextEndDate
    );
    setPlanDaysState(nextDays);
    setLocations(nextLocs);
    if (selectedDayNumber > nextDays.length) {
      setSelectedDayNumber(Math.max(1, nextDays.length));
    }

    const [y, m] = nextStartDate.split("-").map(Number);
    if (y && m) {
      setGridMonthDate(new Date(y, m - 1, 1));
    }

    if (!tripId) {
      setIsUpdatingDates(false);
      return;
    }

    try {
      const token = (await firebaseUser?.getIdToken()) ?? undefined;
      const updated = await updateTripDates(tripId, nextStartDate, nextEndDate, token);
      setTrip(updated);
      await generateTripPlan(tripId, undefined, token);
      const plan = await getTripPlan(tripId, token);
      if (plan?.days && plan.days.length > 0) {
        applyPlanToCalendarState(plan, updated);
      }
    } catch {
      // Local adjustment already applied
    } finally {
      setIsUpdatingDates(false);
    }
  }

  // Every day's photos are looked up as soon as the plan loads, not when its day is opened.
  useEffect(() => {
    prefetchPlacePhotos(
      calendarDays.flatMap((day) =>
        day.items.flatMap((item) =>
          item.type === "transit"
            ? []
            : [{ name: item.name, lat: item.latitude, lng: item.longitude, imageUrl: item.imageUrl,
                 placeId: item.stored?.placeId, photoChecked: item.stored?.photoChecked }]
        )
      )
    );
  }, [calendarDays]);
  useEffect(() => {
    setPhotoTrip(tripId);
    return () => {
      cancelPlacePhotoLookups();
      setPhotoTrip(null);
    };
  }, [tripId]);

  // Load real trip and itinerary only if ?id= is given and not already loaded in shared workspace cache
  useEffect(() => {
    const cached = readSharedTripWorkspace(tripId, firebaseUser?.uid);
    if (cached && (cached.locations.length > 0 || cached.days.length > 0)) {
      if (cached.trip) setTrip(cached.trip);
      if (cached.startDate && cached.endDate) {
        setCustomDates({ startDate: cached.startDate, endDate: cached.endDate });
      }
      setLocations(cached.locations);
      setPlanDaysState(cached.days);
      setAdditionalStops(cached.additionalStops);
      setRawPlanDays(cached.rawPlanDays);
      const firstDate = cached.days[0]?.planDate || cached.startDate || cached.trip?.startDate;
      if (firstDate) {
        const parts = firstDate.split("-");
        if (parts.length === 3) {
          const parsed = new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, 1);
          if (!isNaN(parsed.getTime())) setGridMonthDate(parsed);
        }
      }
      setLoading(false);
      return;
    }

    if (!tripId) {
      return;
    }

    let isMounted = true;
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        let token: string | undefined;
        try {
          token = (await (firebaseUser ?? auth.currentUser)?.getIdToken()) ?? undefined;
        } catch {
          // guest or unauthenticated
        }

        let loadedTripObj: TripResponse | null = null;
        try {
          loadedTripObj = await getTrip(tripId!, token);
        } catch (fetchErr: unknown) {
          const isForbidden =
            (fetchErr instanceof ApiError && (fetchErr.status === 403 || fetchErr.status === 401)) ||
            (fetchErr instanceof Error &&
              (fetchErr.message.includes("403") ||
                fetchErr.message.toLowerCase().includes("access denied") ||
                fetchErr.message.toLowerCase().includes("permission")));

          if (isForbidden) {
            if (isMounted) {
              setIsAccessDenied(true);
              setError("You do not have permission to view or edit this trip.");
              setLoading(false);
            }
            return;
          }

          // Check localStorage draft fallback
          try {
            const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
            if (Array.isArray(stored)) {
              const found = stored.find((item: { id?: string }) => item.id === tripId);
              if (found) {
                loadedTripObj = {
                  id: found.id || "draft",
                  name: found.name || "My Trip",
                  tripType: found.type === "destination" ? "destination" : "road_trip",
                  startDate: found.departureDate || "",
                  endDate: found.returnDate || "",
                  isRoundTrip: Boolean(found.isRoundTrip),
                  visibility: "private",
                  destinationSummary: found.destination || "",
                  additionalStops: found.additionalStops || [],
                  stopsAlongWay: found.stopsAlongWay || [],
                  preferences: {},
                  tripMembers: {},
                  shareLink: null,
                  packingList: [],
                  createdAt: new Date().toISOString(),
                  updatedAt: new Date().toISOString(),
                };
              }
            }
          } catch {
            // ignore
          }
          if (!loadedTripObj) {
            console.warn("Could not fetch remote trip:", fetchErr);
          }
        }

        if (!isMounted) return;
        if (loadedTripObj) {
          const currentUid = firebaseUser?.uid ?? auth.currentUser?.uid;
          const isMember = currentUid
            ? Boolean(
                (loadedTripObj.tripMembers && currentUid in loadedTripObj.tripMembers) ||
                (loadedTripObj.sharedUserIds && loadedTripObj.sharedUserIds.includes(currentUid))
              )
            : false;

          if (loadedTripObj.id !== "draft" && !isMember) {
            setIsAccessDenied(true);
            setError("You do not have permission to view or edit this trip.");
            setLoading(false);
            return;
          }

          setTrip(loadedTripObj);
          if (loadedTripObj.startDate && loadedTripObj.endDate) {
            setCustomDates({ startDate: loadedTripObj.startDate, endDate: loadedTripObj.endDate });
            persistTripDatesToStorage(tripId, loadedTripObj.startDate, loadedTripObj.endDate);
          }
        }

        // Fetch plan
        let plan: TripPlanResponse | null = null;
        try {
          plan = await getTripPlan(tripId!, token);
          if (
            plan.status === "not_generated" ||
            !plan.days ||
            plan.days.length === 0
          ) {
            try {
              await generateTripPlan(tripId!, undefined, token);
              plan = await getTripPlan(tripId!, token);
            } catch {
              // ignore generation failure
            }
          }
        } catch (planErr: unknown) {
          const isForbidden =
            (planErr instanceof ApiError && (planErr.status === 403 || planErr.status === 401)) ||
            (planErr instanceof Error &&
              (planErr.message.includes("403") ||
                planErr.message.toLowerCase().includes("access denied") ||
                planErr.message.toLowerCase().includes("permission")));

          if (isForbidden) {
            if (isMounted) {
              setIsAccessDenied(true);
              setError("You do not have permission to view or edit this trip.");
              setLoading(false);
            }
            return;
          }
          console.warn("Could not load plan:", planErr);
        }

        if (!isMounted) return;
        if (plan?.days && plan.days.length > 0) {
          applyPlanToCalendarState(plan, loadedTripObj);
          // Sync gridMonthDate to the trip's starting month if valid
          const firstDate = plan.days[0]?.date;
          if (firstDate) {
            const dateParts = firstDate.split("-");
            if (dateParts.length === 3) {
              const parsedFirstDay = new Date(
                parseInt(dateParts[0], 10),
                parseInt(dateParts[1], 10) - 1,
                1
              );
              if (!isNaN(parsedFirstDay.getTime())) {
                setGridMonthDate(parsedFirstDay);
              }
            }
          }
        } else {
          applyPlanToCalendarState(null, loadedTripObj);
        }
      } catch (err: unknown) {
        if (!isMounted) return;
        console.error("Calendar load error:", err);
        const isForbidden =
          (err instanceof ApiError && (err.status === 403 || err.status === 401)) ||
          (err instanceof Error &&
            (err.message.includes("403") ||
              err.message.toLowerCase().includes("access denied") ||
              err.message.toLowerCase().includes("permission")));

        if (isForbidden) {
          setIsAccessDenied(true);
          setError("You do not have permission to view or edit this trip.");
        } else {
          setError(err instanceof Error ? err.message : "Failed to load itinerary");
        }
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    loadData();
    return () => {
      isMounted = false;
    };
  }, [tripId, firebaseUser]);

  // Active day object for Day View
  const activeDay = useMemo(() => {
    return (
      calendarDays.find((d) => d.dayNumber === selectedDayNumber) ||
      calendarDays[0] ||
      null
    );
  }, [calendarDays, selectedDayNumber]);

  const orderedPlanDays = useMemo(
    () => planDays(planDaysState, locations),
    [planDaysState, locations]
  );

  // Overall statistics for full-trip view
  const tripStats = useMemo(() => {
    let activities = 0;
    let meals = 0;
    let transit = 0;
    calendarDays.forEach((d) => {
      activities += d.totalActivities;
      meals += d.totalMeals;
      transit += d.totalTransitMinutes;
    });
    return {
      daysCount: calendarDays.length,
      activities,
      meals,
      transitHoursText: formatDuration(transit),
    };
  }, [calendarDays]);

  const tripTitle =
    trip?.name ||
    initialCachedWorkspace?.tripTitle ||
    (loading ? "Loading Trip..." : "Trip Itinerary");
  const effectiveStartDate =
    customDates?.startDate ||
    trip?.startDate ||
    calendarDays[0]?.dateStr ||
    getTodayDateString();
  const effectiveEndDate =
    customDates?.endDate ||
    trip?.endDate ||
    calendarDays[calendarDays.length - 1]?.dateStr ||
    effectiveStartDate;

  // Keep shared workspace cache synchronized with any edits made on the Calendar page
  useEffect(() => {
    if (loading || isAccessDenied) return;
    if (locations.length === 0 && planDaysState.length === 0 && !trip) return;
    saveSharedTripWorkspace(tripId, {
      trip,
      tripTitle,
      startDate: effectiveStartDate,
      endDate: effectiveEndDate,
      locations,
      days: planDaysState,
      additionalStops,
      rawPlanDays,
    });
  }, [
    tripId,
    loading,
    isAccessDenied,
    trip,
    tripTitle,
    effectiveStartDate,
    effectiveEndDate,
    locations,
    planDaysState,
    additionalStops,
    rawPlanDays,
  ]);

  if (isAccessDenied) {
    return (
      <div className="min-h-screen bg-ground font-body text-ink flex flex-col items-center justify-center p-6 text-center">
        <div className="max-w-md w-full bg-panel border border-border rounded-xl p-8 shadow-sm">
          <div className="w-12 h-12 mx-auto mb-4 rounded-full bg-red-500/10 text-red-500 flex items-center justify-center">
            <svg
              className="w-6 h-6"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z"
              />
            </svg>
          </div>
          <h2 className="font-serif text-2xl font-normal text-stone-900 mb-2">
            Access Denied
          </h2>
          <p className="text-sm text-muted mb-6">
            You do not have permission to view or edit this trip. Make sure you are signed in to the correct account or ask the trip owner for an invitation.
          </p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <button
              type="button"
              onClick={() => router.push("/trips")}
              className="rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 transition-colors border-0 cursor-pointer"
            >
              Back to My Trips
            </button>
            <button
              type="button"
              onClick={() => router.push("/")}
              className="rounded-md border border-border bg-surface px-4 py-2 text-xs font-semibold text-ink hover:bg-stone-100 transition-colors cursor-pointer"
            >
              Home
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-ground font-body text-ink flex flex-col antialiased selection:bg-amber/20 selection:text-ink">
      {/* Top Application Header */}
      <header className="sticky top-0 z-30 min-h-16 py-2 shrink-0 border-b border-border bg-panel/95 backdrop-blur-md px-4 sm:px-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => {
              saveSharedTripWorkspace(tripId, {
                trip,
                tripTitle,
                startDate: effectiveStartDate,
                endDate: effectiveEndDate,
                locations,
                days: planDaysState,
                additionalStops,
                rawPlanDays,
              });
              if (tripId) {
                router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
              } else {
                router.push("/trip-planning");
              }
            }}
            className="flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink transition-colors bg-transparent border border-border/80 hover:border-amber rounded-lg px-2.5 py-1.5 cursor-pointer"
            aria-label="Back to planner"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M11 3L5 8l6 5" />
            </svg>
            <span>Back to Map Planner</span>
          </button>

          <div className="h-4 w-px bg-border/80 hidden sm:block" />

          <div className="min-w-0">
            <h1 className="font-display text-base font-bold text-ink leading-none truncate">
              {tripTitle}
            </h1>
            <p className="text-[11px] text-muted mt-0.5 truncate">
              Trip Itinerary Calendar • {tripStats.daysCount} Days
            </p>
          </div>
        </div>

        {/* Center: Date Range Picker */}
        <div className="flex items-center justify-center">
          <TripDateRangePicker
            startDate={effectiveStartDate}
            endDate={effectiveEndDate}
            disabled={!canEditPlan}
            isSaving={isUpdatingDates}
            onConfirmDates={handleCalendarDatesChange}
            onValidationError={(err) => setError(err)}
          />
        </div>

        {/* View Mode Switcher + Settings Icon */}
        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="wp-segmented bg-surface-muted p-1 rounded-lg border border-border/70 flex items-center">
            <button
              onClick={() => setViewMode("day")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md transition-all cursor-pointer border-0 ${
                viewMode === "day"
                  ? "bg-panel text-ink shadow-xs font-semibold"
                  : "bg-transparent text-muted hover:text-ink"
              }`}
            >
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor">
                <rect x="2" y="3" width="12" height="11" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <path d="M2 7h12M6 2v2M10 2v2" stroke="currentColor" strokeWidth="1.5" />
              </svg>
              <span>Day View</span>
            </button>
            <button
              onClick={() => setViewMode("full")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md transition-all cursor-pointer border-0 ${
                viewMode === "full"
                  ? "bg-panel text-ink shadow-xs font-semibold"
                  : "bg-transparent text-muted hover:text-ink"
              }`}
            >
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor">
                <rect x="1" y="3" width="4" height="10" rx="1" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <rect x="6" y="3" width="4" height="10" rx="1" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <rect x="11" y="3" width="4" height="10" rx="1" fill="none" stroke="currentColor" strokeWidth="1.5" />
              </svg>
              <span>Full Trip View</span>
            </button>
            <button
              onClick={() => setViewMode("month")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md transition-all cursor-pointer border-0 ${
                viewMode === "month"
                  ? "bg-panel text-ink shadow-xs font-semibold"
                  : "bg-transparent text-muted hover:text-ink"
              }`}
            >
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor">
                <rect x="2" y="2" width="12" height="12" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <path d="M2 6h12M6 2v12M10 2v12M2 10h12" stroke="currentColor" strokeWidth="1.2" />
              </svg>
              <span>Month Calendar</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => {
              saveSharedTripWorkspace(tripId, {
                trip,
                tripTitle,
                startDate: effectiveStartDate,
                endDate: effectiveEndDate,
                locations,
                days: planDaysState,
                additionalStops,
                rawPlanDays,
              });
              router.push(routes.preferences);
            }}
            className="rounded-lg border border-border bg-panel p-2 text-muted hover:border-amber hover:text-ink hover:bg-surface transition-colors cursor-pointer inline-flex items-center justify-center"
            title="User Preferences & Settings"
            aria-label="User Preferences & Settings"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="w-4 h-4"
            >
              <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
              <circle cx="12" cy="12" r="3" />
            </svg>
          </button>

          <UserMenu
            usernameClassName="hidden md:inline text-xs text-muted"
            buttonClassName="rounded-lg border border-border bg-panel px-3 py-1.5 text-xs font-semibold text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
          />
        </div>
      </header>

      {/* Main Container */}
      <main className="flex-1 max-w-7xl w-full mx-auto p-4 sm:p-6 md:p-8 flex flex-col gap-6">
        {loading ? (
          <div className="space-y-6">
            {/* Loading Skeleton Banner */}
            <div className="bg-panel rounded-xl border border-border p-6 shadow-xs animate-pulse flex items-center justify-between">
              <div className="flex items-center gap-4">
                <div className="w-12 h-12 rounded-xl bg-surface-muted" />
                <div className="space-y-2">
                  <div className="h-4 w-48 bg-surface-muted rounded" />
                  <div className="h-3 w-32 bg-surface-muted rounded" />
                </div>
              </div>
              <div className="h-8 w-28 bg-surface-muted rounded-lg" />
            </div>

            {/* Timeline Skeletons */}
            <div className="bg-panel rounded-xl border border-border p-6 shadow-xs space-y-4">
              {[1, 2, 3].map((i) => (
                <div key={i} className="animate-pulse space-y-3">
                  <div className="h-24 rounded-xl bg-surface-muted/50 border border-border/60" />
                  {i < 3 && <div className="h-5 w-40 mx-auto bg-surface-muted/30 rounded-full" />}
                </div>
              ))}
            </div>
          </div>
        ) : calendarDays.length === 0 ? (
          <div className="bg-panel rounded-2xl border border-dashed border-border p-12 text-center max-w-lg mx-auto my-8">
            <div className="w-14 h-14 rounded-full bg-surface-muted flex items-center justify-center text-2xl mx-auto mb-4">
              📅
            </div>
            <h2 className="font-display text-lg font-bold text-ink">
              {trip ? "No schedule generated yet" : "No trip selected"}
            </h2>
            <p className="text-xs text-muted mt-2 max-w-sm mx-auto leading-relaxed">
              {trip
                ? "This trip does not have an itinerary schedule generated yet. Return to the Trip Planner to generate or add stops."
                : "Please select a trip from your dashboard to view its calendar schedule."}
            </p>
            <button
              onClick={() => {
                if (tripId) {
                  router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
                } else {
                  router.push("/trips");
                }
              }}
              className="mt-6 px-5 py-2.5 rounded-lg bg-amber text-white text-xs font-semibold hover:bg-amber-hover transition-colors cursor-pointer border-0 shadow-xs"
            >
              {trip ? "Open Trip Planner" : "Go to My Trips"}
            </button>
          </div>
        ) : (
          <>
            {/* Status / Validation Banners */}
            {error && (
              <div className="bg-amber/10 border border-amber/30 text-ink rounded-lg p-3 text-xs flex items-center justify-between">
                <span>Notice: {error}</span>
                <button
                  onClick={() => setError(null)}
                  className="text-muted hover:text-ink bg-transparent border-0 cursor-pointer"
                >
                  ✕
                </button>
              </div>
            )}

            {editError && (
              <div
                role="alert"
                className="bg-rose-500/10 border border-rose-500/30 text-rose-700 rounded-lg p-3 text-xs flex items-center justify-between gap-3"
              >
                <span>⚠️ Schedule Error: {editError}</span>
                <button
                  onClick={() => setEditError(null)}
                  className="text-rose-700 hover:opacity-80 bg-transparent border-0 cursor-pointer shrink-0"
                >
                  ✕
                </button>
              </div>
            )}

            {editWarning && (
              <div
                role="status"
                className="bg-amber/15 border border-amber/40 text-ink rounded-lg p-3 text-xs flex items-center justify-between gap-3"
              >
                <span>⚠️ {editWarning}</span>
                <button
                  onClick={() => setEditWarning(null)}
                  className="text-muted hover:text-ink bg-transparent border-0 cursor-pointer shrink-0"
                >
                  ✕
                </button>
              </div>
            )}

            {notice && (
              <div className="bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 rounded-lg p-3 text-xs flex items-center justify-between gap-3">
                <span>
                  ✓ {notice}
                  {isSavingEdit ? " (Saving...)" : ""}
                </span>
                <button
                  onClick={() => setNotice(null)}
                  className="text-emerald-800 hover:opacity-80 bg-transparent border-0 cursor-pointer shrink-0"
                >
                  ✕
                </button>
              </div>
            )}

            {/* ---------------- DAY VIEW ---------------- */}
            {viewMode === "day" && activeDay && (() => {
              const activeDayVisits = visitsOn(locations, activeDay.dayNumber);
              const availableSlotSuggestions = suggestionsForSlot(
                additionalStops,
                locations,
                activeDayVisits
              );

              return (
                <div className="flex flex-col gap-6">
                  {/* Day Navigation Bar */}
                  <div className="bg-panel rounded-xl border border-border p-4 shadow-xs flex flex-col sm:flex-row items-center justify-between gap-4">
                    {/* Prev / Next controls */}
                    <div className="flex items-center gap-2 w-full sm:w-auto justify-between sm:justify-start">
                      <button
                        disabled={selectedDayNumber <= 1}
                        onClick={() => setSelectedDayNumber((prev) => Math.max(1, prev - 1))}
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-border text-xs font-semibold bg-panel hover:bg-surface-muted disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                        aria-label="Previous Day"
                      >
                        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M10 3L5 8l5 5" />
                        </svg>
                        <span>Prev Day</span>
                      </button>

                      <div className="sm:hidden text-xs font-bold text-ink">
                        Day {activeDay.dayNumber} of {calendarDays.length}
                      </div>

                      <button
                        disabled={selectedDayNumber >= calendarDays.length}
                        onClick={() => setSelectedDayNumber((prev) => Math.min(calendarDays.length, prev + 1))}
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-border text-xs font-semibold bg-panel hover:bg-surface-muted disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                        aria-label="Next Day"
                      >
                        <span>Next Day</span>
                        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M6 3l5 5-5 5" />
                        </svg>
                      </button>
                    </div>

                    {/* Day selection pills */}
                    <div className="flex items-center gap-1.5 overflow-x-auto w-full sm:w-auto pb-1 sm:pb-0 scrollbar-none">
                      {calendarDays.map((day) => {
                        const isActive = day.dayNumber === selectedDayNumber;
                        return (
                          <button
                            key={`pill-${day.dayNumber}`}
                            onClick={() => setSelectedDayNumber(day.dayNumber)}
                            className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-all cursor-pointer border ${
                              isActive
                                ? "bg-amber text-white border-amber shadow-xs"
                                : "bg-surface-muted text-muted hover:text-ink border-transparent hover:border-border"
                            }`}
                          >
                            Day {day.dayNumber}
                            <span className="ml-1.5 text-[10px] opacity-80 font-normal">
                              {day.weekday.slice(0, 3)}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Selected Day Header Banner + DayWeatherTile */}
                  <div className="bg-panel rounded-xl border border-border p-5 md:p-6 shadow-xs flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                    <div className="flex items-start gap-4">
                      <div className="w-12 h-12 rounded-xl bg-amber/15 border border-amber/30 text-amber font-display font-bold text-lg flex items-center justify-center shrink-0">
                        D{activeDay.dayNumber}
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <h2 className="font-display text-xl font-bold text-ink">
                            {activeDay.stopName}
                          </h2>
                          <span className="text-xs px-2.5 py-0.5 rounded-full bg-surface-muted border border-border font-medium text-muted">
                            {activeDay.weekday}, {activeDay.formattedDate}
                          </span>
                        </div>
                        <p className="text-xs text-muted mt-1 flex flex-wrap items-center gap-3">
                          <span>📍 {activeDay.totalActivities} Planned Stops</span>
                          <span>•</span>
                          <span>🍽️ {activeDay.totalMeals} Meal Breaks</span>
                          <span>•</span>
                          <span>🚗 {formatDuration(activeDay.totalTransitMinutes)} Travel Time</span>
                        </p>
                      </div>
                    </div>

                    {/* Full Day Weather Summary (supports °F/°C, Historical vs 14-day Forecast, and missing fallback) */}
                    <div className="w-full lg:w-auto lg:min-w-[320px]">
                      <DayWeatherTile
                        weather={activeDay.weather}
                        variant="detailed"
                        unit={tempUnit}
                      />
                    </div>
                  </div>

                  {/* Single Day Chronological Timeline (Drop zone for suggested stops) */}
                  <div
                    onDragOver={(e) => {
                      if (canEditPlan && draggedSuggestion) {
                        e.preventDefault();
                        setIsDragOverTimeline(true);
                      }
                    }}
                    onDragLeave={() => setIsDragOverTimeline(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setIsDragOverTimeline(false);
                      if (canEditPlan && draggedSuggestion) {
                        void handleInsertSuggestedStop(
                          draggedSuggestion,
                          activeDay.dayNumber,
                          activeDayVisits.length
                        );
                        setDraggedSuggestion(null);
                      }
                    }}
                    className={`bg-panel rounded-xl border p-4 sm:p-6 shadow-xs transition-colors ${
                      isDragOverTimeline
                        ? "border-amber ring-2 ring-amber/30 bg-amber/5"
                        : "border-border"
                    }`}
                  >
                    <div className="relative pl-4 sm:pl-8 before:absolute before:left-6 sm:before:left-10 before:top-4 before:bottom-4 before:w-0.5 before:bg-border/80">
                      <div className="space-y-4">
                        {activeDay.items.map((item, itemIdx) => {
                          // 1. TRAVEL TIME BLOCK
                          if (item.type === "transit") {
                            return (
                              <div
                                key={item.id || `transit-${itemIdx}`}
                                className="relative flex items-center gap-3 pl-8 sm:pl-10 my-2"
                              >
                                <div className="absolute left-[3px] sm:left-[7px] w-5 h-5 rounded-full bg-surface-muted border border-border text-muted flex items-center justify-center text-[10px] shadow-xs">
                                  {item.mode === "walk" ? "🚶" : "🚗"}
                                </div>

                                <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-lg border border-dashed border-border bg-surface-muted/50 text-muted hover:border-amber/60 hover:text-ink transition-colors text-xs">
                                  <span className="font-semibold text-ink">
                                    {formatDuration(item.durationMinutes)} {item.mode === "walk" ? "walk" : "drive"}
                                  </span>
                                  <span className="text-[11px] text-muted">
                                    between {item.fromName} and {item.toName}
                                  </span>
                                </div>
                              </div>
                            );
                          }

                          const visitIndex = activeDayVisits.findIndex((v) => v.id === item.id);
                          const isEditingThis = editingItemId === item.id;

                          // 2. MEAL BREAK BLOCK
                          if (item.type === "meal") {
                            return (
                              <div
                                key={item.id}
                                onClick={() => setSelectedItemId(item.id)}
                                className="relative pl-8 sm:pl-10 group cursor-pointer"
                              >
                                <div className="absolute left-[2px] sm:left-[6px] top-4 w-5 h-5 rounded-full bg-amber text-white flex items-center justify-center text-[10px] shadow-xs font-bold ring-4 ring-panel">
                                  🍽️
                                </div>

                                <div className="rounded-xl border border-amber/30 bg-amber/5 hover:bg-amber/10 hover:border-amber/60 p-4 transition-all shadow-xs group-hover:shadow-md">
                                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2 border-b border-amber/20">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="px-2 py-0.5 rounded-md bg-amber text-white text-[10px] font-bold tracking-wide uppercase">
                                        {item.mealType}
                                      </span>
                                      <span className="text-xs font-semibold text-amber">
                                        Meal Break • {formatDuration(item.durationMinutes)}
                                      </span>
                                      {/* Weather Summary Pill */}
                                      <ActivityWeatherTile
                                        weather={item.weather}
                                        dayWeather={activeDay.weather}
                                        startTime={item.startTime}
                                        endTime={item.endTime}
                                        variant="pill"
                                        unit={tempUnit}
                                      />
                                    </div>

                                    {canEditPlan ? (
                                      <div
                                        className="flex items-center gap-1.5"
                                        onClick={(e) => e.stopPropagation()}
                                      >
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setEditingItemId(isEditingThis ? null : item.id)
                                          }
                                          title="Edit time or date"
                                          className="text-xs font-mono font-medium text-muted hover:text-ink bg-panel px-2.5 py-1 rounded-md border border-border/60 hover:border-amber cursor-pointer transition-colors"
                                        >
                                          🕒 {formatTime(item.startTime)} – {formatTime(item.endTime)}
                                        </button>
                                        <button
                                          type="button"
                                          disabled={visitIndex <= 0}
                                          onClick={() => void handleMoveItemOrder(item.id, -1)}
                                          title="Move earlier"
                                          className="px-2 py-1 rounded-md border border-border/60 bg-panel text-xs text-muted hover:text-ink hover:border-amber disabled:opacity-35 cursor-pointer"
                                        >
                                          ↑
                                        </button>
                                        <button
                                          type="button"
                                          disabled={visitIndex < 0 || visitIndex >= activeDayVisits.length - 1}
                                          onClick={() => void handleMoveItemOrder(item.id, 1)}
                                          title="Move later"
                                          className="px-2 py-1 rounded-md border border-border/60 bg-panel text-xs text-muted hover:text-ink hover:border-amber disabled:opacity-35 cursor-pointer"
                                        >
                                          ↓
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => void handleDeleteItem(item.id)}
                                          title="Remove from trip"
                                          className="px-2 py-1 rounded-md border border-border/60 bg-panel text-xs text-muted hover:text-rose-600 hover:border-rose-400 cursor-pointer"
                                        >
                                          ✕
                                        </button>
                                      </div>
                                    ) : (
                                      <div
                                        className="text-xs font-mono font-medium text-muted bg-panel px-2.5 py-1 rounded-md border border-border/60"
                                        onClick={(e) => e.stopPropagation()}
                                      >
                                        🕒 {formatTime(item.startTime)} – {formatTime(item.endTime)}
                                      </div>
                                    )}
                                  </div>

                                  {isEditingThis && canEditPlan && (
                                    <div
                                      className="mt-3"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      <TimeRangeEditor
                                        start={item.startTime}
                                        end={item.endTime}
                                        date={item.planDate || activeDay.dateStr}
                                        dayNumber={activeDay.dayNumber}
                                        days={orderedPlanDays}
                                        tripStartDate={effectiveStartDate}
                                        tripEndDate={effectiveEndDate}
                                        activityName={item.name}
                                        onDateWarning={(msg) => setEditWarning(msg)}
                                        onSave={(nextStart, nextEnd, nextDay) =>
                                          void handleRetimeItem(item.id, nextStart, nextEnd, nextDay)
                                        }
                                        onCancel={() => setEditingItemId(null)}
                                      />
                                    </div>
                                  )}

                                  <div className="flex items-start gap-3 mt-3">
                                    {(item.imageUrl || item.latitude != null) && (
                                      <PlaceImage
                                        name={item.name}
                                        lat={item.latitude}
                                        lng={item.longitude}
                                        imageUrl={item.imageUrl}
                                        stored={item.stored}
                                        className="w-14 h-14 rounded-lg border border-amber/20 shrink-0"
                                        showCredit={false}
                                      />
                                    )}
                                    <div className="min-w-0 flex-1">
                                      <h3 className="text-sm font-bold text-ink group-hover:text-amber transition-colors truncate">
                                        {item.name}
                                      </h3>
                                      {item.description && (
                                        <p className="text-xs text-muted mt-0.5 line-clamp-2">
                                          {item.description}
                                        </p>
                                      )}
                                      {item.formattedAddress && (
                                        <p className="text-[11px] text-muted/80 mt-1 flex items-center gap-1 truncate">
                                          <span>📍</span> {item.formattedAddress}
                                        </p>
                                      )}
                                    </div>
                                  </div>
                                </div>
                              </div>
                            );
                          }

                          // 3. REGULAR ACTIVITY BLOCK
                          return (
                            <div
                              key={item.id}
                              onClick={() => setSelectedItemId(item.id)}
                              className="relative pl-8 sm:pl-10 group cursor-pointer"
                            >
                              <div className="absolute left-[3px] sm:left-[7px] top-4 w-4 h-4 rounded-full bg-ink text-white flex items-center justify-center text-[9px] shadow-xs ring-4 ring-panel">
                                •
                              </div>

                              <div className="rounded-xl border border-border bg-panel hover:border-amber hover:shadow-md p-4 transition-all">
                                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2 border-b border-border/70">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="px-2 py-0.5 rounded-md bg-surface-muted text-ink text-[10px] font-semibold border border-border/80 uppercase tracking-wide">
                                      {item.category}
                                    </span>
                                    <span className="text-xs text-muted">
                                      {formatDuration(item.durationMinutes)}
                                    </span>
                                    {/* Weather Summary Pill */}
                                    <ActivityWeatherTile
                                      weather={item.weather}
                                      dayWeather={activeDay.weather}
                                      startTime={item.startTime}
                                      endTime={item.endTime}
                                      variant="pill"
                                      unit={tempUnit}
                                    />
                                  </div>

                                  {canEditPlan ? (
                                    <div
                                      className="flex items-center gap-1.5"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      <button
                                        type="button"
                                        onClick={() =>
                                          setEditingItemId(isEditingThis ? null : item.id)
                                        }
                                        title="Edit time or date"
                                        className="text-xs font-mono font-medium text-muted hover:text-ink bg-surface-muted px-2.5 py-1 rounded-md border border-border/60 hover:border-amber cursor-pointer transition-colors"
                                      >
                                        🕒 {formatTime(item.startTime)} – {formatTime(item.endTime)}
                                      </button>
                                      <button
                                        type="button"
                                        disabled={visitIndex <= 0}
                                        onClick={() => void handleMoveItemOrder(item.id, -1)}
                                        title="Move earlier"
                                        className="px-2 py-1 rounded-md border border-border/60 bg-surface-muted text-xs text-muted hover:text-ink hover:border-amber disabled:opacity-35 cursor-pointer"
                                      >
                                        ↑
                                      </button>
                                      <button
                                        type="button"
                                        disabled={visitIndex < 0 || visitIndex >= activeDayVisits.length - 1}
                                        onClick={() => void handleMoveItemOrder(item.id, 1)}
                                        title="Move later"
                                        className="px-2 py-1 rounded-md border border-border/60 bg-surface-muted text-xs text-muted hover:text-ink hover:border-amber disabled:opacity-35 cursor-pointer"
                                      >
                                        ↓
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDeleteItem(item.id)}
                                        title="Remove from trip"
                                        className="px-2 py-1 rounded-md border border-border/60 bg-surface-muted text-xs text-muted hover:text-rose-600 hover:border-rose-400 cursor-pointer"
                                      >
                                        ✕
                                      </button>
                                    </div>
                                  ) : (
                                    <div
                                      className="text-xs font-mono font-medium text-muted bg-surface-muted px-2.5 py-1 rounded-md border border-border/60"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      🕒 {formatTime(item.startTime)} – {formatTime(item.endTime)}
                                    </div>
                                  )}
                                </div>

                                {isEditingThis && canEditPlan && (
                                  <div
                                    className="mt-3"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <TimeRangeEditor
                                      start={item.startTime}
                                      end={item.endTime}
                                      date={item.planDate || activeDay.dateStr}
                                      dayNumber={activeDay.dayNumber}
                                      days={orderedPlanDays}
                                      tripStartDate={effectiveStartDate}
                                      tripEndDate={effectiveEndDate}
                                      activityName={item.name}
                                      onDateWarning={(msg) => setEditWarning(msg)}
                                      onSave={(nextStart, nextEnd, nextDay) =>
                                        void handleRetimeItem(item.id, nextStart, nextEnd, nextDay)
                                      }
                                      onCancel={() => setEditingItemId(null)}
                                    />
                                  </div>
                                )}

                                <div className="flex items-start gap-3 mt-3">
                                  {(item.imageUrl || item.latitude != null) && (
                                    <PlaceImage
                                      name={item.name}
                                      lat={item.latitude}
                                      lng={item.longitude}
                                      imageUrl={item.imageUrl}
                                      stored={item.stored}
                                      className="w-16 h-16 rounded-lg border border-border shrink-0"
                                      showCredit={false}
                                    />
                                  )}
                                  <div className="min-w-0 flex-1">
                                    <div className="flex items-center justify-between gap-2">
                                      <h3 className="text-sm font-bold text-ink group-hover:text-amber transition-colors truncate">
                                        {item.name}
                                      </h3>
                                      {item.rating && (
                                        <span className="text-xs font-semibold text-amber shrink-0 flex items-center gap-1">
                                          ★ {item.rating.toFixed(1)}
                                        </span>
                                      )}
                                    </div>
                                    {item.description && (
                                      <p className="text-xs text-muted mt-0.5 line-clamp-2">
                                        {item.description}
                                      </p>
                                    )}
                                    {item.formattedAddress && (
                                      <p className="text-[11px] text-muted/80 mt-1 flex items-center gap-1 truncate">
                                        <span>📍</span> {item.formattedAddress}
                                      </p>
                                    )}
                                  </div>
                                </div>
                              </div>
                            </div>
                          );
                        })}

                        {/* + Add Stop Slot at bottom of Day Timeline */}
                        {canEditPlan && (
                          <div className="relative pl-8 sm:pl-10 pt-2">
                            <div className="absolute left-[3px] sm:left-[7px] top-4 w-4 h-4 rounded-full bg-surface-muted border border-border text-muted flex items-center justify-center text-[10px]">
                              +
                            </div>
                            {insertSlotIndex === activeDayVisits.length ? (
                              <InsertStopPicker
                                label={`Day ${activeDay.dayNumber} · ${activeDay.stopName}`}
                                options={availableSlotSuggestions}
                                onPick={(place) =>
                                  void handleInsertSuggestedStop(
                                    place,
                                    activeDay.dayNumber,
                                    activeDayVisits.length
                                  )
                                }
                                onClose={() => setInsertSlotIndex(null)}
                              />
                            ) : (
                              <button
                                type="button"
                                onClick={() => setInsertSlotIndex(activeDayVisits.length)}
                                className="w-full py-2.5 px-4 rounded-xl border border-dashed border-border hover:border-amber text-xs font-semibold text-muted hover:text-amber bg-surface-muted/30 hover:bg-amber/5 transition-colors cursor-pointer text-left flex items-center justify-between"
                              >
                                <span>+ Add a suggested stop to Day {activeDay.dayNumber}</span>
                                <span className="text-[11px] font-normal">
                                  {availableSlotSuggestions.length} suggestions available
                                </span>
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Suggested Stops Drawer (Supports Drag-to-Schedule and Click-to-Add) */}
                  {availableSlotSuggestions.length > 0 && canEditPlan && (
                    <div className="bg-panel rounded-xl border border-border p-5 shadow-xs">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
                        <div>
                          <h3 className="font-display text-sm font-bold text-ink">
                            Suggested Stops Near {activeDay.stopName}
                          </h3>
                          <p className="text-xs text-muted">
                            Drag any suggestion into the timeline above or click &ldquo;+ Add to Day {activeDay.dayNumber}&rdquo; to automatically fit it into the schedule.
                          </p>
                        </div>
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                        {availableSlotSuggestions.slice(0, 6).map((sug) => (
                          <div
                            key={sug.id}
                            draggable
                            onDragStart={() => setDraggedSuggestion(sug)}
                            onDragEnd={() => {
                              setDraggedSuggestion(null);
                              setIsDragOverTimeline(false);
                            }}
                            className="p-3 rounded-xl border border-border bg-surface-muted/30 hover:border-amber/70 transition-all flex flex-col justify-between gap-2 cursor-grab active:cursor-grabbing"
                          >
                            <div className="flex items-start gap-2.5">
                              <PlaceImage
                                name={sug.name}
                                lat={sug.latitude}
                                lng={sug.longitude}
                                imageUrl={sug.imageUrl}
                                stored={{
                                  placeId: sug.placeId,
                                  imageCredit: sug.imageCredit,
                                  imageCreditUrl: sug.imageCreditUrl,
                                  photoChecked: sug.photoChecked,
                                }}
                                className="w-12 h-12 rounded-lg border border-border shrink-0"
                                showCredit={false}
                              />
                              <div className="min-w-0 flex-1">
                                <p className="text-xs font-bold text-ink truncate">{sug.name}</p>
                                <p className="text-[11px] text-muted line-clamp-2 mt-0.5">
                                  {sug.description}
                                </p>
                              </div>
                            </div>
                            <div className="flex items-center justify-between pt-2 border-t border-border/60">
                              <span className="text-[10px] font-medium text-muted uppercase">
                                {sug.category || "Suggested"}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  void handleInsertSuggestedStop(
                                    sug,
                                    activeDay.dayNumber,
                                    activeDayVisits.length
                                  )
                                }
                                className="px-2.5 py-1 rounded-md bg-amber text-white text-[11px] font-semibold hover:bg-amber-hover transition-colors border-0 cursor-pointer"
                              >
                                + Add to Day {activeDay.dayNumber}
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })()}

        {/* ---------------- FULL TRIP VIEW ---------------- */}
        {viewMode === "full" && (
          <div className="flex flex-col gap-6">
            {/* Full Trip Summary Header */}
            <div className="bg-panel rounded-xl border border-border p-6 shadow-xs flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
              <div>
                <span className="text-[11px] font-bold uppercase tracking-wider text-amber bg-amber/10 px-2.5 py-1 rounded-md border border-amber/20">
                  Full Itinerary Overview
                </span>
                <h2 className="font-display text-2xl font-bold text-ink mt-2">
                  All {tripStats.daysCount} Days at a Glance
                </h2>
                <p className="text-xs text-muted mt-1">
                  Click any activity to view detailed weather or edit its schedule, or click a day header to jump to Day View.
                </p>
              </div>

              <div className="grid grid-cols-3 gap-3 w-full md:w-auto">
                <div className="bg-surface-muted/60 border border-border/80 rounded-xl px-4 py-2.5 text-center">
                  <p className="text-lg font-bold text-ink">{tripStats.activities}</p>
                  <p className="text-[10px] text-muted uppercase tracking-wider">Activities</p>
                </div>
                <div className="bg-surface-muted/60 border border-border/80 rounded-xl px-4 py-2.5 text-center">
                  <p className="text-lg font-bold text-ink">{tripStats.meals}</p>
                  <p className="text-[10px] text-muted uppercase tracking-wider">Meal Breaks</p>
                </div>
                <div className="bg-surface-muted/60 border border-border/80 rounded-xl px-4 py-2.5 text-center">
                  <p className="text-lg font-bold text-ink">{tripStats.transitHoursText}</p>
                  <p className="text-[10px] text-muted uppercase tracking-wider">Travel Time</p>
                </div>
              </div>
            </div>

            {/* Multi-Day Column Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 items-start">
              {calendarDays.map((day) => (
                <div
                  key={`day-col-${day.dayNumber}`}
                  className="bg-panel rounded-xl border border-border shadow-xs flex flex-col overflow-hidden hover:border-amber/50 transition-colors"
                >
                  {/* Column Header */}
                  <div className="bg-surface-muted/80 border-b border-border p-4 flex flex-col gap-2">
                    <div className="flex items-center justify-between">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="w-6 h-6 rounded-md bg-amber text-white text-xs font-bold flex items-center justify-center shrink-0">
                            D{day.dayNumber}
                          </span>
                          <h3 className="font-display text-sm font-bold text-ink truncate">
                            {day.stopName}
                          </h3>
                        </div>
                        <p className="text-[11px] text-muted mt-0.5 pl-8">
                          {day.weekday}, {day.formattedDate}
                        </p>
                      </div>

                      <button
                        onClick={() => {
                          setSelectedDayNumber(day.dayNumber);
                          setViewMode("day");
                        }}
                        className="text-xs font-semibold text-amber hover:underline bg-transparent border-0 cursor-pointer p-0 shrink-0"
                      >
                        Open Day →
                      </button>
                    </div>

                    {/* Day Weather Compact Summary */}
                    <DayWeatherTile
                      weather={day.weather}
                      variant="compact"
                      unit={tempUnit}
                    />
                  </div>

                  {/* Day Content Timeline */}
                  <div className="p-4 space-y-3 flex-1">
                    {day.items.map((item, idx) => {
                      // Transit Block
                      if (item.type === "transit") {
                        return (
                          <div
                            key={item.id || `col-transit-${idx}`}
                            className="flex items-center justify-center py-1"
                          >
                            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-dashed border-border bg-surface-muted/40 text-[11px] text-muted">
                              <span>{item.mode === "walk" ? "🚶" : "🚗"}</span>
                              <span>{formatDuration(item.durationMinutes)} {item.mode === "walk" ? "walk" : "drive"}</span>
                            </div>
                          </div>
                        );
                      }

                      // Meal Break Block
                      if (item.type === "meal") {
                        return (
                          <div
                            key={item.id}
                            onClick={() => setSelectedItemId(item.id)}
                            className="rounded-lg border border-amber/30 bg-amber/5 hover:bg-amber/10 p-3 cursor-pointer transition-all hover:shadow-xs space-y-1.5"
                          >
                            <div className="flex items-center justify-between text-[11px]">
                              <span className="font-bold text-amber flex items-center gap-1">
                                <span>🍽️</span> {item.mealType}
                              </span>
                              <span className="font-mono text-muted text-[10px]">
                                {formatTime(item.startTime)} – {formatTime(item.endTime)}
                              </span>
                            </div>
                            <p className="text-xs font-semibold text-ink truncate">
                              {item.name}
                            </p>
                            <ActivityWeatherTile
                              weather={item.weather}
                              dayWeather={day.weather}
                              startTime={item.startTime}
                              endTime={item.endTime}
                              variant="pill"
                              unit={tempUnit}
                            />
                          </div>
                        );
                      }

                      // Activity Block
                      return (
                        <div
                          key={item.id}
                          onClick={() => setSelectedItemId(item.id)}
                          className="rounded-lg border border-border bg-surface-muted/20 hover:bg-surface-muted/60 hover:border-amber/80 p-3 cursor-pointer transition-all hover:shadow-xs space-y-1.5"
                        >
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="px-1.5 py-0.5 rounded bg-surface-muted text-muted font-medium text-[10px] uppercase">
                              {item.category}
                            </span>
                            <span className="font-mono text-muted text-[10px]">
                              {formatTime(item.startTime)} – {formatTime(item.endTime)}
                            </span>
                          </div>
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-xs font-bold text-ink truncate">
                              {item.name}
                            </p>
                            {item.rating && (
                              <span className="text-[11px] text-amber font-medium shrink-0">
                                ★ {item.rating.toFixed(1)}
                              </span>
                            )}
                          </div>
                          <ActivityWeatherTile
                            weather={item.weather}
                            dayWeather={day.weather}
                            startTime={item.startTime}
                            endTime={item.endTime}
                            variant="pill"
                            unit={tempUnit}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* ---------------- MONTH CALENDAR GRID VIEW ---------------- */}
        {viewMode === "month" && (() => {
          const year = gridMonthDate.getFullYear();
          const month = gridMonthDate.getMonth();
          const monthTitle = gridMonthDate.toLocaleDateString("en-US", {
            month: "long",
            year: "numeric",
          });

          // Days in this month
          const firstDayOfMonth = new Date(year, month, 1);
          const startDayOfWeek = firstDayOfMonth.getDay(); // 0 is Sunday
          const daysInCurrentMonth = new Date(year, month + 1, 0).getDate();

          // Map trip days by YYYY-MM-DD
          const tripDaysByDateStr = new Map<string, CalendarDayData>();
          calendarDays.forEach((d) => {
            if (d.dateStr) {
              tripDaysByDateStr.set(d.dateStr, d);
            }
          });

          // Build grid cells (35 or 42 cells)
          const cells: {
            dayNumber: number;
            dateStr: string;
            isCurrentMonth: boolean;
            tripDay?: CalendarDayData;
          }[] = [];

          // Previous month padding
          const prevMonthDays = new Date(year, month, 0).getDate();
          for (let i = startDayOfWeek - 1; i >= 0; i--) {
            const pDay = prevMonthDays - i;
            const pMonth = month === 0 ? 12 : month;
            const pYear = month === 0 ? year - 1 : year;
            const pMonthStr = String(pMonth).padStart(2, "0");
            const pDayStr = String(pDay).padStart(2, "0");
            const pDateStr = `${pYear}-${pMonthStr}-${pDayStr}`;
            cells.push({
              dayNumber: pDay,
              dateStr: pDateStr,
              isCurrentMonth: false,
              tripDay: tripDaysByDateStr.get(pDateStr),
            });
          }

          // Current month days
          for (let d = 1; d <= daysInCurrentMonth; d++) {
            const mStr = String(month + 1).padStart(2, "0");
            const dStr = String(d).padStart(2, "0");
            const dateStr = `${year}-${mStr}-${dStr}`;
            cells.push({
              dayNumber: d,
              dateStr,
              isCurrentMonth: true,
              tripDay: tripDaysByDateStr.get(dateStr),
            });
          }

          // Next month padding to fill out 35 or 42 cells
          const totalCellsNeeded = cells.length > 35 ? 42 : 35;
          const remaining = totalCellsNeeded - cells.length;
          for (let n = 1; n <= remaining; n++) {
            const nMonth = month + 2 > 12 ? 1 : month + 2;
            const nYear = month + 2 > 12 ? year + 1 : year;
            const nMonthStr = String(nMonth).padStart(2, "0");
            const nDayStr = String(n).padStart(2, "0");
            const dateStr = `${nYear}-${nMonthStr}-${nDayStr}`;
            cells.push({
              dayNumber: n,
              dateStr,
              isCurrentMonth: false,
              tripDay: tripDaysByDateStr.get(dateStr),
            });
          }

          return (
            <div className="flex flex-col gap-6">
              {/* Month Navigation Banner */}
              <div className="bg-panel rounded-xl border border-border p-4 shadow-xs flex flex-col sm:flex-row items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <span className="w-10 h-10 rounded-xl bg-amber/10 border border-amber/20 text-amber flex items-center justify-center text-lg font-bold">
                    🗓️
                  </span>
                  <div>
                    <h2 className="font-display text-lg font-bold text-ink">
                      {monthTitle}
                    </h2>
                    <p className="text-xs text-muted">
                      Select any scheduled day to open its timeline or click an activity directly to view weather & edit schedule.
                    </p>
                  </div>
                </div>

                {/* Prev / Next Month Buttons */}
                <div className="flex items-center gap-2">
                  <button
                    onClick={() =>
                      setGridMonthDate(new Date(year, month - 1, 1))
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border text-xs font-semibold bg-panel hover:bg-surface-muted transition-colors cursor-pointer text-muted hover:text-ink"
                  >
                    ← Prev Month
                  </button>
                  <button
                    onClick={() => {
                      if (calendarDays[0]?.dateStr) {
                        const parts = calendarDays[0].dateStr.split("-");
                        if (parts.length === 3) {
                          setGridMonthDate(
                            new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, 1)
                          );
                        }
                      } else {
                        setGridMonthDate(new Date());
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg border border-border text-xs font-semibold bg-surface-muted hover:bg-surface-muted/80 text-muted transition-colors cursor-pointer"
                  >
                    Jump to Trip
                  </button>
                  <button
                    onClick={() =>
                      setGridMonthDate(new Date(year, month + 1, 1))
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border text-xs font-semibold bg-panel hover:bg-surface-muted transition-colors cursor-pointer text-muted hover:text-ink"
                  >
                    Next Month →
                  </button>
                </div>
              </div>

              {/* Month Grid Card */}
              <div className="bg-panel rounded-xl border border-border shadow-xs overflow-hidden">
                {/* Weekday Column Headers */}
                <div className="grid grid-cols-7 border-b border-border bg-surface-muted/60 text-center py-2.5 text-xs font-bold text-muted uppercase tracking-wider">
                  <div>Sun</div>
                  <div>Mon</div>
                  <div>Tue</div>
                  <div>Wed</div>
                  <div>Thu</div>
                  <div>Fri</div>
                  <div>Sat</div>
                </div>

                {/* Day Grid Cells */}
                <div className="grid grid-cols-7 divide-x divide-y divide-border/60">
                  {cells.map((cell, idx) => {
                    const hasTrip = Boolean(cell.tripDay);
                    const isSelected = cell.tripDay?.dayNumber === selectedDayNumber;

                    return (
                      <div
                        key={idx}
                        className={`min-h-[115px] sm:min-h-[135px] p-2 flex flex-col transition-colors ${
                          !cell.isCurrentMonth
                            ? "bg-surface-muted/20 text-muted/40"
                            : hasTrip
                            ? "bg-panel hover:bg-surface-muted/40"
                            : "bg-panel text-ink"
                        } ${isSelected ? "ring-2 ring-inset ring-amber/70" : ""}`}
                      >
                        {/* Day Cell Header */}
                        <div className="flex items-center justify-between gap-1 mb-1.5">
                          <span
                            className={`text-xs font-bold w-6 h-6 rounded-full flex items-center justify-center ${
                              hasTrip
                                ? "bg-amber text-white shadow-xs"
                                : cell.isCurrentMonth
                                ? "text-ink font-semibold"
                                : "text-muted/40"
                            }`}
                          >
                            {cell.dayNumber}
                          </span>

                          {cell.tripDay && (
                            <button
                              onClick={() => {
                                setSelectedDayNumber(cell.tripDay!.dayNumber);
                                setViewMode("day");
                              }}
                              className="text-[10px] font-bold text-amber hover:underline bg-transparent border-0 cursor-pointer p-0 shrink-0 truncate max-w-[80px]"
                              title={`Jump to Day ${cell.tripDay.dayNumber}: ${cell.tripDay.stopName}`}
                            >
                              Day {cell.tripDay.dayNumber} →
                            </button>
                          )}
                        </div>

                        {/* Activities for this day */}
                        {cell.tripDay ? (
                          <div className="space-y-1 flex-1 overflow-y-auto">
                            <div className="text-[10px] font-semibold text-muted truncate">
                              📍 {cell.tripDay.stopName}
                            </div>
                            {cell.tripDay.items
                              .filter((it) => it.type !== "transit")
                              .slice(0, 3)
                              .map((item) => (
                                <div
                                  key={item.id}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setSelectedItemId(item.id);
                                  }}
                                  className={`px-1.5 py-0.5 rounded text-[10px] truncate cursor-pointer transition-colors ${
                                    item.type === "meal"
                                      ? "bg-amber/10 text-amber font-medium hover:bg-amber/20"
                                      : "bg-surface-muted text-ink hover:bg-amber hover:text-white"
                                  }`}
                                  title={`${item.name} (${formatTime(item.startTime)})`}
                                >
                                  {item.type === "meal" ? "🍽️ " : ""}
                                  {item.name}
                                </div>
                              ))}
                            {cell.tripDay.items.filter((it) => it.type !== "transit").length > 3 && (
                              <button
                                onClick={() => {
                                  setSelectedDayNumber(cell.tripDay!.dayNumber);
                                  setViewMode("day");
                                }}
                                className="text-[10px] font-semibold text-muted hover:text-amber bg-transparent border-0 cursor-pointer p-0 text-left block"
                              >
                                +{cell.tripDay.items.filter((it) => it.type !== "transit").length - 3} more
                              </button>
                            )}
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          );
        })()}
          </>
        )}
      </main>

      {/* ---------------- ACTIVITY / MEAL DETAILS & SCHEDULE EDIT MODAL ---------------- */}
      {selectedItem && (() => {
        const itemDayVisits = visitsOn(locations, selectedItem.dayNumber);
        const modalVisitIdx = itemDayVisits.findIndex((v) => v.id === selectedItem.id);

        return (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/50 backdrop-blur-xs"
            onClick={() => setSelectedItemId(null)}
          >
            <div
              className="bg-panel rounded-2xl border border-border shadow-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto overflow-x-hidden relative animate-fade-in"
              onClick={(e) => e.stopPropagation()}
            >
              {/* Close button */}
              <button
                onClick={() => setSelectedItemId(null)}
                className="absolute top-4 right-4 z-10 w-8 h-8 rounded-full bg-ink/70 hover:bg-ink text-white flex items-center justify-center border-0 cursor-pointer transition-colors"
                aria-label="Close modal"
              >
                ✕
              </button>

              {/* Header Image */}
              <div className="relative h-48 sm:h-56 w-full bg-surface-muted overflow-hidden">
                <PlaceImage
                  key={selectedItem.id}
                  name={selectedItem.name}
                  lat={selectedItem.latitude}
                  lng={selectedItem.longitude}
                  imageUrl={selectedItem.imageUrl}
                  stored={selectedItem.stored}
                  className="w-full h-full"
                  creditPosition="top-left"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-ink/80 via-ink/20 to-transparent" />
                <div className="absolute bottom-4 left-4 right-4 text-white">
                  <span className="px-2.5 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider bg-amber text-white">
                    {selectedItem.type === "meal" ? selectedItem.mealType : selectedItem.category}
                  </span>
                  <h2 className="font-display text-xl sm:text-2xl font-bold leading-tight mt-1 text-white">
                    {selectedItem.name}
                  </h2>
                </div>
              </div>

              {/* Details & Editing Content */}
              <div className="p-6 space-y-4">
                {/* Detailed Weather Preview for Selected Activity */}
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted mb-2">
                    Weather Forecast During Visit
                  </h3>
                  <ActivityWeatherTile
                    weather={selectedItem.weather}
                    dayWeather={selectedItem.dayWeather}
                    startTime={selectedItem.startTime}
                    endTime={selectedItem.endTime}
                    variant="detail"
                    unit={tempUnit}
                  />
                </div>

                {/* Schedule & Calendar Date Editor */}
                {canEditPlan ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-muted">
                        Edit Schedule & Date
                      </h3>
                      <span className="text-[11px] font-mono text-muted">
                        Day {selectedItem.dayNumber} • {formatTime(selectedItem.startTime)} – {formatTime(selectedItem.endTime)}
                      </span>
                    </div>
                    <TimeRangeEditor
                      start={selectedItem.startTime}
                      end={selectedItem.endTime}
                      date={selectedItem.planDate}
                      dayNumber={selectedItem.dayNumber}
                      days={orderedPlanDays}
                      tripStartDate={effectiveStartDate}
                      tripEndDate={effectiveEndDate}
                      activityName={selectedItem.name}
                      onDateWarning={(msg) => setEditWarning(msg)}
                      onSave={(nextStart, nextEnd, nextDay) =>
                        void handleRetimeItem(selectedItem.id, nextStart, nextEnd, nextDay)
                      }
                      onCancel={() => setSelectedItemId(null)}
                    />
                    <div className="flex items-center justify-between gap-2 pt-1">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={modalVisitIdx <= 0}
                          onClick={() => void handleMoveItemOrder(selectedItem.id, -1)}
                          className="px-2.5 py-1.5 rounded-lg border border-border bg-surface-muted text-xs font-semibold text-ink hover:border-amber disabled:opacity-40 cursor-pointer"
                        >
                          ↑ Move Earlier
                        </button>
                        <button
                          type="button"
                          disabled={modalVisitIdx < 0 || modalVisitIdx >= itemDayVisits.length - 1}
                          onClick={() => void handleMoveItemOrder(selectedItem.id, 1)}
                          className="px-2.5 py-1.5 rounded-lg border border-border bg-surface-muted text-xs font-semibold text-ink hover:border-amber disabled:opacity-40 cursor-pointer"
                        >
                          ↓ Move Later
                        </button>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleDeleteItem(selectedItem.id)}
                        className="px-3 py-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 text-rose-700 text-xs font-semibold hover:bg-rose-500/20 transition-colors cursor-pointer"
                      >
                        Remove from Trip
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-1">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-muted">
                      Schedule
                    </h3>
                    <p className="text-xs font-mono text-ink">
                      Day {selectedItem.dayNumber} • {formatTime(selectedItem.startTime)} – {formatTime(selectedItem.endTime)} ({formatDuration(selectedItem.durationMinutes)})
                    </p>
                  </div>
                )}

                {/* Transit travel info if available */}
                {selectedItem.travelMinutesFromPrevious !== undefined && (
                  <div className="flex items-center gap-2 text-xs text-muted bg-amber/5 border border-amber/20 px-3 py-2 rounded-lg">
                    <span>{selectedItem.travelMode === "walk" ? "🚶" : "🚗"}</span>
                    <span>
                      Estimated {formatDuration(selectedItem.travelMinutesFromPrevious)}{" "}
                      {selectedItem.travelMode === "walk" ? "walk" : "drive"} from previous stop
                    </span>
                  </div>
                )}

                {/* Rating */}
                {selectedItem.rating && (
                  <div className="flex items-center gap-2 text-xs">
                    <span className="font-bold text-amber">★ {selectedItem.rating.toFixed(1)}</span>
                    {selectedItem.userRatingsTotal && (
                      <span className="text-muted">
                        ({selectedItem.userRatingsTotal.toLocaleString()} reviews)
                      </span>
                    )}
                  </div>
                )}

                {/* Rich Place Facts */}
                {selectedLocation && (
                  <PlaceFacts
                    reasons={selectedLocation.reasons}
                    about={selectedLocation.about}
                    address={selectedLocation.address || selectedLocation.formattedAddress}
                    openingHours={selectedLocation.openingHours}
                    phone={selectedLocation.phone}
                    website={selectedLocation.website}
                    wikipediaUrl={selectedLocation.wikipediaUrl}
                  />
                )}

                {/* Description */}
                {selectedItem.description && (
                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-muted">
                      About this stop
                    </h3>
                    <p className="text-sm text-ink/90 mt-1 leading-relaxed">
                      {selectedItem.description}
                    </p>
                  </div>
                )}

                {/* Why Waypoint Recommends */}
                {selectedItem.reasons && selectedItem.reasons.length > 0 && (
                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-muted">
                      Why Waypoint Recommended This
                    </h3>
                    <ul className="mt-1.5 space-y-1.5">
                      {selectedItem.reasons.map((reason, rIdx) => (
                        <li key={rIdx} className="text-xs text-ink/80 flex items-start gap-2">
                          <span className="text-amber mt-0.5">✓</span>
                          <span>{reason}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Location Address */}
                {selectedItem.formattedAddress && (
                  <div className="pt-2 border-t border-border">
                    <p className="text-xs text-muted flex items-center gap-1.5">
                      <span>📍</span>
                      <span>{selectedItem.formattedAddress}</span>
                    </p>
                    <a
                      href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
                        selectedItem.name + " " + selectedItem.formattedAddress
                      )}`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber hover:underline mt-2 cursor-pointer"
                    >
                      <span>View on Google Maps</span>
                      <span>↗</span>
                    </a>
                  </div>
                )}
              </div>

              {/* Footer */}
              <div className="p-4 border-t border-border bg-surface-muted/40 flex justify-end">
                <button
                  onClick={() => setSelectedItemId(null)}
                  className="px-4 py-2 rounded-lg bg-ink text-white text-xs font-semibold hover:bg-amber transition-colors cursor-pointer border-0"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}

export default function CalendarPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-ground flex items-center justify-center">
          <div className="flex items-center gap-3 text-sm text-muted">
            <span className="w-5 h-5 rounded-full border-2 border-amber border-t-transparent animate-spin" />
            <span>Loading Calendar...</span>
          </div>
        </div>
      }
    >
      <CalendarPageContent />
    </Suspense>
  );
}
