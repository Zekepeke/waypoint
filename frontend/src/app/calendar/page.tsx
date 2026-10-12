"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import UserMenu from "@/components/auth/UserMenu";
import {
  getTrip,
  getTripPlan,
  generateTripPlan,
  updateTripDates,
  cancelPlacePhotoLookups,
  prefetchPlacePhotos,
  setPhotoTrip,
  type TripResponse,
  type TripPlanResponse,
  type PlanDay,
  type PlanActivity,
} from "@/lib/api";
import PlaceImage from "@/components/PlaceImage";
import { useAuth } from "@/context/AuthContext";
import TripDateRangePicker, {
  getTodayDateString,
  getTripDayCount,
  persistTripDatesToStorage,
  readPersistedTripDates,
  validateTripDateRange,
} from "@/components/planning/TripDateRangePicker";

// Types for Calendar Timeline
export type CalendarItemType = "activity" | "meal" | "transit";

export interface CalendarActivityItem {
  id: string;
  type: "activity";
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
  weather?: {
    temperature?: number | null;
    condition?: string | null;
  } | null;
}

export interface CalendarMealItem {
  id: string;
  type: "meal";
  name: string;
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
  weather?: {
    summary?: string | null;
    condition?: string | null;
    maxTemperature?: number | null;
    minTemperature?: number | null;
  } | null;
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

// Helper to extract rating & review count from reasons if top-level fields are missing
function parseRatingInfo(
  explicitRating?: number | null,
  explicitCount?: number | null,
  reasons?: string[]
): { rating: number | null; userRatingsTotal: number | null; filteredReasons: string[] } {
  let rating = (explicitRating !== undefined && explicitRating !== null && explicitRating > 0) ? explicitRating : null;
  let userRatingsTotal = (explicitCount !== undefined && explicitCount !== null && explicitCount > 0) ? explicitCount : null;
  const filteredReasons: string[] = [];

  const ratingRegex = /([\d.]+)★\s+from\s+([\d.]+[kK]?)\s+reviews/i;

  if (reasons) {
    for (const r of reasons) {
      const match = r.match(ratingRegex);
      if (match) {
        if (rating == null) {
          const parsedR = parseFloat(match[1]);
          if (!isNaN(parsedR)) rating = parsedR;
        }
        if (userRatingsTotal == null || userRatingsTotal <= 0) {
          const rawCount = match[2].toLowerCase();
          if (rawCount.endsWith("k")) {
            const countNum = parseFloat(rawCount.replace("k", ""));
            if (!isNaN(countNum)) userRatingsTotal = Math.round(countNum * 1000);
          } else {
            const countNum = parseInt(rawCount, 10);
            if (!isNaN(countNum)) userRatingsTotal = countNum;
          }
        }
        // Exclude the redundant rating bullet so it's not rendered twice
        continue;
      }
      filteredReasons.push(r);
    }
  }

  return { rating, userRatingsTotal, filteredReasons };
}

// Helper to convert real PlanDay array into structured CalendarDayData
function buildCalendarDaysFromPlan(days: PlanDay[]): CalendarDayData[] {
  if (!days || days.length === 0) return [];

  return days.map((day, dayIdx) => {
    const dayNumber = (day.dayIndex ?? dayIdx) + 1;
    let formattedDate = `Day ${dayNumber}`;
    let weekday = `Day ${dayNumber}`;

    if (day.date) {
      try {
        const parts = day.date.split("-");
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

    const items: CalendarTimelineItem[] = [];
    let prevActivity: PlanActivity | null = null;
    let totalActivities = 0;
    let totalMeals = 0;
    let totalTransitMinutes = 0;

    const rawActivities = day.activities || [];

    rawActivities.forEach((act, actIdx) => {
      const isMeal = Boolean(act.isMeal || act.category?.toLowerCase() === "meal" || act.category?.toLowerCase() === "food");
      const startTime = act.startTime || (actIdx === 0 ? "09:00" : "13:00");
      const endTime = act.endTime || (actIdx === 0 ? "11:30" : "15:30");
      const startMin = timeToMinutes(startTime);
      const endMin = timeToMinutes(endTime);
      const durationMinutes = Math.max(30, endMin > startMin ? endMin - startMin : 90);

      // Extract real rating/count and deduplicate reasons
      const { rating, userRatingsTotal, filteredReasons } = parseRatingInfo(
        act.rating,
        act.userRatingCount ?? act.user_rating_count,
        act.reasons
      );

      // 1. Check for Travel Time before this activity
      let transitMin = act.travelMinutesFromPrevious;
      if ((transitMin === undefined || transitMin === null) && prevActivity) {
        const prevEnd = timeToMinutes(prevActivity.endTime);
        const currStart = timeToMinutes(startTime);
        if (currStart > prevEnd) {
          transitMin = Math.min(120, currStart - prevEnd);
        } else {
          transitMin = 15; // default reasonable transit buffer
        }
      }

      const transitMode = determineTransitMode(
        prevActivity?.location,
        act.location,
        transitMin
      );

      if (prevActivity && transitMin && transitMin > 0) {
        items.push({
          id: `transit-${dayNumber}-${actIdx}`,
          type: "transit",
          fromName: prevActivity.name,
          toName: act.name,
          durationMinutes: transitMin,
          mode: transitMode,
        });
        totalTransitMinutes += transitMin;
      }

      // 2. Add as Meal or Activity
      if (isMeal) {
        totalMeals++;
        const mealType = getMealTypeFromTime(startTime);
        items.push({
          id: act.placeId || `meal-${dayNumber}-${actIdx}`,
          type: "meal",
          name: act.name || `${mealType} Break`,
          mealType,
          startTime,
          endTime,
          durationMinutes,
          placeId: act.placeId,
          formattedAddress: act.location ? `${act.name}, ${day.stopName}` : day.stopName,
          description: filteredReasons.length > 0 ? filteredReasons.join(" • ") : `Recommended ${mealType.toLowerCase()} stop in ${day.stopName}.`,
          imageUrl: act.imageUrl || null, // PlaceImage finds a photo of the place itself, or maps it
          stored: { placeId: act.placeId, imageCredit: act.imageCredit, imageCreditUrl: act.imageCreditUrl, photoChecked: act.photoChecked },
          latitude: act.location?.lat,
          longitude: act.location?.lng,
          rating,
          userRatingsTotal,
          travelMinutesFromPrevious: transitMin,
          travelMode: transitMode,
          reasons: filteredReasons,
        });
      } else {
        totalActivities++;
        items.push({
          id: act.placeId || `act-${dayNumber}-${actIdx}`,
          type: "activity",
          name: act.name,
          category: act.category || "Sightseeing",
          startTime,
          endTime,
          durationMinutes,
          placeId: act.placeId,
          formattedAddress: act.location ? `${act.name}, ${day.stopName}` : day.stopName,
          description:
            filteredReasons.length > 0
              ? filteredReasons.join(" • ")
              : `Highlights and curated sights in ${day.stopName}.`,
          reasons: filteredReasons,
          imageUrl: act.imageUrl || null,
          stored: { placeId: act.placeId, imageCredit: act.imageCredit, imageCreditUrl: act.imageCreditUrl, photoChecked: act.photoChecked },
          rating,
          userRatingsTotal,
          travelMinutesFromPrevious: transitMin,
          travelMode: transitMode,
          latitude: act.location?.lat,
          longitude: act.location?.lng,
          weather: act.weather
            ? {
                temperature: act.weather.temperature,
                condition: act.weather.condition,
              }
            : null,
        });
      }

      prevActivity = act;
    });

    // If day has activities but no meal was planned, inject a realistic midday lunch break
    if (totalMeals === 0 && totalActivities >= 2) {
      // Insert lunch around middle
      const midIndex = Math.max(1, Math.floor(items.length / 2));
      const lunchItem: CalendarMealItem = {
        id: `synth-lunch-${dayNumber}`,
        type: "meal",
        name: `Lunch Break in ${day.stopName}`,
        mealType: "Lunch",
        startTime: "12:30",
        endTime: "13:45",
        durationMinutes: 75,
        formattedAddress: day.stopName,
        description: `Local dining and cuisine break in ${day.stopName}.`,
        imageUrl: null, // not a real place yet: no picture rather than someone else's restaurant
      };
      items.splice(midIndex, 0, lunchItem);
      totalMeals++;
    }

    return {
      dayNumber,
      dayIndex: day.dayIndex ?? dayIdx,
      dateStr: day.date || `2026-10-${10 + dayIdx}`,
      formattedDate,
      weekday,
      stopName: day.stopName || `Stop ${dayNumber}`,
      weather: day.weather
        ? {
            summary: day.weather.condition ?? null,
            condition: day.weather.condition ?? null,
            maxTemperature: day.weather.maxTemperature,
            minTemperature: day.weather.minTemperature,
          }
        : null,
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

  const [trip, setTrip] = useState<TripResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(tripId));
  const [error, setError] = useState<string | null>(null);
  const [isUpdatingDates, setIsUpdatingDates] = useState(false);
  const [customDates, setCustomDates] = useState<{ startDate: string; endDate: string } | null>(() =>
    readPersistedTripDates(tripId)
  );

  // View state: 'day' (detailed daily timeline), 'full' (all days multi-column overview), 'month' (classic monthly calendar grid)
  const [viewMode, setViewMode] = useState<"day" | "full" | "month">("day");
  const [selectedDayNumber, setSelectedDayNumber] = useState<number>(1);
  const [selectedItem, setSelectedItem] = useState<
    CalendarActivityItem | CalendarMealItem | null
  >(null);

  // Month grid view state: year and month index (0-11)
  const [gridMonthDate, setGridMonthDate] = useState<Date>(() => new Date());

  const [calendarDays, setCalendarDays] = useState<CalendarDayData[]>([]);

  function adjustCalendarDaysForRange(
    days: CalendarDayData[],
    nextStartDate: string,
    nextEndDate: string
  ): CalendarDayData[] {
    const count = getTripDayCount(nextStartDate, nextEndDate) ?? Math.max(1, days.length);
    const addDays = (iso: string, offset: number) => {
      const [y, m, d] = iso.split("-").map(Number);
      const dt = new Date(Date.UTC(y, m - 1, d + offset));
      return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(
        dt.getUTCDate()
      ).padStart(2, "0")}`;
    };

    const nextDays: CalendarDayData[] = [];
    for (let idx = 0; idx < count; idx++) {
      const dayNumber = idx + 1;
      const dateStr = addDays(nextStartDate, idx);
      const [y, m, d] = dateStr.split("-").map(Number);
      const dt = new Date(y, m - 1, d);
      const formattedDate = dt.toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
      });
      const weekday = dt.toLocaleDateString("en-US", { weekday: "long" });
      const existing = days[idx];
      if (existing) {
        nextDays.push({
          ...existing,
          dayNumber,
          dayIndex: idx,
          dateStr,
          formattedDate,
          weekday,
        });
      } else {
        const fallbackStop = days[days.length - 1]?.stopName || trip?.destinationSummary || `Day ${dayNumber}`;
        nextDays.push({
          dayNumber,
          dayIndex: idx,
          dateStr,
          formattedDate,
          weekday,
          stopName: fallbackStop,
          weather: null,
          items: [],
          totalActivities: 0,
          totalMeals: 0,
          totalTransitMinutes: 0,
        });
      }
    }
    return nextDays;
  }

  async function handleCalendarDatesChange(nextStartDate: string, nextEndDate: string) {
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

    setCalendarDays((prev) => adjustCalendarDaysForRange(prev, nextStartDate, nextEndDate));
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
        const structured = buildCalendarDaysFromPlan(plan.days);
        setCalendarDays(structured);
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

  // Load real trip and itinerary if ?id= is given
  useEffect(() => {
    if (!tripId) {
      return;
    }

    let isMounted = true;
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        let loadedTripObj: TripResponse | null = null;
        try {
          loadedTripObj = await getTrip(tripId!);
        } catch (fetchErr) {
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
          setTrip(loadedTripObj);
          if (loadedTripObj.startDate && loadedTripObj.endDate) {
            setCustomDates({ startDate: loadedTripObj.startDate, endDate: loadedTripObj.endDate });
            persistTripDatesToStorage(tripId, loadedTripObj.startDate, loadedTripObj.endDate);
          }
        }

        // Fetch plan
        let plan: TripPlanResponse | null = null;
        try {
          plan = await getTripPlan(tripId!);
          if (
            plan.status === "not_generated" ||
            !plan.days ||
            plan.days.length === 0
          ) {
            try {
              await generateTripPlan(tripId!);
              plan = await getTripPlan(tripId!);
            } catch {
              // ignore generation failure
            }
          }
        } catch (planErr) {
          console.warn("Could not load plan:", planErr);
        }

        if (plan?.days && plan.days.length > 0) {
          const structured = buildCalendarDaysFromPlan(plan.days);
          setCalendarDays(structured);
          // Sync gridMonthDate to the trip's starting month if valid
          if (structured[0]?.dateStr) {
            const dateParts = structured[0].dateStr.split("-");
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
          setCalendarDays([]);
        }
      } catch (err: unknown) {
        if (!isMounted) return;
        console.error("Calendar load error:", err);
        setError(err instanceof Error ? err.message : "Failed to load itinerary");
        setCalendarDays([]);
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    loadData();
    return () => {
      isMounted = false;
    };
  }, [tripId]);

  // Active day object for Day View
  const activeDay = useMemo(() => {
    return (
      calendarDays.find((d) => d.dayNumber === selectedDayNumber) ||
      calendarDays[0] ||
      null
    );
  }, [calendarDays, selectedDayNumber]);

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

  const tripTitle = trip?.name || (loading ? "Loading Trip..." : "Trip Itinerary");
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

  return (
    <div className="min-h-screen bg-ground font-body text-ink flex flex-col antialiased selection:bg-amber/20 selection:text-ink">
      {/* Top Application Header */}
      <header className="sticky top-0 z-30 min-h-16 py-2 shrink-0 border-b border-border bg-panel/95 backdrop-blur-md px-4 sm:px-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => {
              if (tripId) {
                router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
              } else {
                router.push("/trips");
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
            isSaving={isUpdatingDates}
            onConfirmDates={handleCalendarDatesChange}
            onValidationError={(err) => setError(err)}
          />
        </div>

        {/* View Mode Switcher: Day View vs Full Trip View */}
        <div className="flex items-center gap-3">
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

            {/* ---------------- DAY VIEW ---------------- */}
            {viewMode === "day" && activeDay && (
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

            {/* Selected Day Header Banner */}
            <div className="bg-panel rounded-xl border border-border p-5 md:p-6 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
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
                  <p className="text-xs text-muted mt-1 flex items-center gap-3">
                    <span>📍 {activeDay.totalActivities} Planned Stops</span>
                    <span>•</span>
                    <span>🍽️ {activeDay.totalMeals} Meal Breaks</span>
                    <span>•</span>
                    <span>🚗 {formatDuration(activeDay.totalTransitMinutes)} Travel Time</span>
                  </p>
                </div>
              </div>

              {/* Day Weather Indicator */}
              {activeDay.weather && (
                <div className="flex items-center gap-3 bg-surface-muted/60 border border-border/80 px-4 py-2.5 rounded-xl self-start md:self-auto">
                  <div className="text-2xl">
                    {activeDay.weather.condition?.toLowerCase().includes("rain")
                      ? "🌧️"
                      : activeDay.weather.condition?.toLowerCase().includes("cloud")
                      ? "⛅"
                      : "☀️"}
                  </div>
                  <div>
                    <p className="text-xs font-bold text-ink leading-tight">
                      {activeDay.weather.condition || "Pleasant"}
                    </p>
                    <p className="text-[11px] text-muted leading-tight mt-0.5">
                      {activeDay.weather.maxTemperature
                        ? `${activeDay.weather.maxTemperature}°F High`
                        : "Ideal travel conditions"}
                    </p>
                  </div>
                </div>
              )}
            </div>

            {/* Single Day Chronological Timeline */}
            <div className="bg-panel rounded-xl border border-border p-4 sm:p-6 shadow-xs">
              <div className="relative pl-4 sm:pl-8 before:absolute before:left-6 sm:before:left-10 before:top-4 before:bottom-4 before:w-0.5 before:bg-border/80">
                <div className="space-y-4">
                  {activeDay.items.map((item, itemIdx) => {
                    // 1. TRAVEL TIME BLOCK
                    if (item.type === "transit") {
                      return (
                        <div
                          key={`transit-${itemIdx}`}
                          className="relative flex items-center gap-3 pl-8 sm:pl-10 my-2"
                        >
                          {/* Transit icon dot on vertical axis */}
                          <div className="absolute left-[3px] sm:left-[7px] w-5 h-5 rounded-full bg-surface-muted border border-border text-muted flex items-center justify-center text-[10px] shadow-xs">
                            {item.mode === "walk" ? "🚶" : "🚗"}
                          </div>

                          {/* Transit Block Card */}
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

                    // 2. MEAL BREAK BLOCK
                    if (item.type === "meal") {
                      return (
                        <div
                          key={item.id}
                          onClick={() => setSelectedItem(item)}
                          className="relative pl-8 sm:pl-10 group cursor-pointer"
                        >
                          {/* Dot on timeline */}
                          <div className="absolute left-[2px] sm:left-[6px] top-4 w-5 h-5 rounded-full bg-amber text-white flex items-center justify-center text-[10px] shadow-xs font-bold ring-4 ring-panel">
                            🍽️
                          </div>

                          {/* Meal Block Card */}
                          <div className="rounded-xl border border-amber/30 bg-amber/5 hover:bg-amber/10 hover:border-amber/60 p-4 transition-all shadow-xs group-hover:shadow-md">
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2 border-b border-amber/20">
                              <div className="flex items-center gap-2">
                                <span className="px-2 py-0.5 rounded-md bg-amber text-white text-[10px] font-bold tracking-wide uppercase">
                                  {item.mealType}
                                </span>
                                <span className="text-xs font-semibold text-amber">
                                  Meal Break • {formatDuration(item.durationMinutes)}
                                </span>
                              </div>
                              <span className="text-xs font-mono font-medium text-muted bg-panel px-2.5 py-1 rounded-md border border-border/60">
                                {formatTime(item.startTime)} – {formatTime(item.endTime)}
                              </span>
                            </div>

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
                              <div className="min-w-0">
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
                        onClick={() => setSelectedItem(item)}
                        className="relative pl-8 sm:pl-10 group cursor-pointer"
                      >
                        {/* Dot on timeline */}
                        <div className="absolute left-[3px] sm:left-[7px] top-4 w-4 h-4 rounded-full bg-ink text-white flex items-center justify-center text-[9px] shadow-xs ring-4 ring-panel">
                          •
                        </div>

                        {/* Activity Card */}
                        <div className="rounded-xl border border-border bg-panel hover:border-amber hover:shadow-md p-4 transition-all">
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2 border-b border-border/70">
                            <div className="flex items-center gap-2">
                              <span className="px-2 py-0.5 rounded-md bg-surface-muted text-ink text-[10px] font-semibold border border-border/80 uppercase tracking-wide">
                                {item.category}
                              </span>
                              <span className="text-xs text-muted">
                                {formatDuration(item.durationMinutes)}
                              </span>
                            </div>
                            <span className="text-xs font-mono font-medium text-muted bg-surface-muted px-2.5 py-1 rounded-md border border-border/60">
                              {formatTime(item.startTime)} – {formatTime(item.endTime)}
                            </span>
                          </div>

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
                </div>
              </div>
            </div>
          </div>
        )}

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
                  Click any activity to view details or click a day header to jump to Day View.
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
                  <div className="bg-surface-muted/80 border-b border-border p-4 flex items-center justify-between">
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

                  {/* Day Content Timeline */}
                  <div className="p-4 space-y-3 flex-1">
                    {day.items.map((item, idx) => {
                      // Transit Block
                      if (item.type === "transit") {
                        return (
                          <div
                            key={`col-transit-${idx}`}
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
                            onClick={() => setSelectedItem(item)}
                            className="rounded-lg border border-amber/30 bg-amber/5 hover:bg-amber/10 p-3 cursor-pointer transition-all hover:shadow-xs"
                          >
                            <div className="flex items-center justify-between text-[11px]">
                              <span className="font-bold text-amber flex items-center gap-1">
                                <span>🍽️</span> {item.mealType}
                              </span>
                              <span className="font-mono text-muted text-[10px]">
                                {formatTime(item.startTime)}
                              </span>
                            </div>
                            <p className="text-xs font-semibold text-ink mt-1 truncate">
                              {item.name}
                            </p>
                          </div>
                        );
                      }

                      // Activity Block
                      return (
                        <div
                          key={item.id}
                          onClick={() => setSelectedItem(item)}
                          className="rounded-lg border border-border bg-surface-muted/20 hover:bg-surface-muted/60 hover:border-amber/80 p-3 cursor-pointer transition-all hover:shadow-xs"
                        >
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="px-1.5 py-0.5 rounded bg-surface-muted text-muted font-medium text-[10px] uppercase">
                              {item.category}
                            </span>
                            <span className="font-mono text-muted text-[10px]">
                              {formatTime(item.startTime)}
                            </span>
                          </div>
                          <p className="text-xs font-bold text-ink mt-1 truncate">
                            {item.name}
                          </p>
                          {item.rating && (
                            <p className="text-[11px] text-amber mt-0.5 font-medium">
                              ★ {item.rating.toFixed(1)}
                            </p>
                          )}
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
                      Select any scheduled day to open its timeline or click an activity directly.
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
                                    setSelectedItem(item);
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

      {/* ---------------- ACTIVITY / MEAL DETAILS MODAL ---------------- */}
      {selectedItem && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/50 backdrop-blur-xs"
          onClick={() => setSelectedItem(null)}
        >
          <div
            className="bg-panel rounded-2xl border border-border shadow-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto overflow-x-hidden relative animate-fade-in"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Close button */}
            <button
              onClick={() => setSelectedItem(null)}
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

            {/* Details Content */}
            <div className="p-6 space-y-4">
              {/* Timing and Duration bar */}
              <div className="flex items-center justify-between p-3 rounded-xl bg-surface-muted border border-border/80 text-xs">
                <div>
                  <p className="text-[10px] uppercase tracking-wider text-muted font-semibold">
                    Scheduled Window
                  </p>
                  <p className="font-mono font-bold text-ink mt-0.5">
                    {formatTime(selectedItem.startTime)} – {formatTime(selectedItem.endTime)}
                  </p>
                </div>
                <div className="text-right">
                  <p className="text-[10px] uppercase tracking-wider text-muted font-semibold">
                    Duration
                  </p>
                  <p className="font-bold text-ink mt-0.5">
                    {formatDuration(selectedItem.durationMinutes)}
                  </p>
                </div>
              </div>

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
                onClick={() => setSelectedItem(null)}
                className="px-4 py-2 rounded-lg bg-ink text-white text-xs font-semibold hover:bg-amber transition-colors cursor-pointer border-0"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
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
