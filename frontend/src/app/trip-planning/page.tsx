"use client";

import React, { useState, useEffect, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  getTrip,
  getTripPlan,
  generateTripPlan,
  getTripRoute,
  type TripRouteResult,
  type TripResponse,
  type TripType,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";
import {
  groupLocationsByDayAndTime,
  PlanningHeader,
  DayNavigationRow,
  DayGroupSection,
  SelectedStopCard,
  SuggestedSwapsList,
  PlanningMapArea,
  SuggestedStopsDrawer,
  RouteBreadcrumb,
  type GooglePlacesGeometry,
  type SwapSuggestion,
  type TripLocation,
  type DayGroupedLocations,
  type DayNavItem,
  type TripMapRenderProps,
  type TripPlanningPageProps,
} from "@/components/planning";

export type {
  GooglePlacesGeometry,
  SwapSuggestion,
  TripLocation,
  DayGroupedLocations,
  TripMapRenderProps,
  TripPlanningPageProps,
};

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

  // Temperature unit preference (Fahrenheit / Celsius)
  const [internalTempUnit, setInternalTempUnit] = useState<"F" | "C">(() => {
    if (incomingTempUnit) return incomingTempUnit;
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("waypoint_temp_unit");
      if (saved === "C" || saved === "F") return saved;
    }
    return "F";
  });
  const activeTempUnit = incomingTempUnit ?? internalTempUnit;

  const handleTempUnitChange = (unit: "F" | "C") => {
    setInternalTempUnit(unit);
    if (typeof window !== "undefined") {
      localStorage.setItem("waypoint_temp_unit", unit);
    }
    incomingOnTempUnitChange?.(unit);
  };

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

        // Only fetch driving route from backend Google Routes API for road trips with multiple stops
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
      router.push("/trips");
    });

  const [selectedDayFilter, setSelectedDayFilter] = useState<number | null>(null);

  const dayGroups = React.useMemo(() => groupLocationsByDayAndTime(locations), [locations]);

  const tripStartDate = loadedTrip?.startDate;

  // Extract calendar dates for the navigation bar
  const dayNavItems: DayNavItem[] = React.useMemo(() => {
    return dayGroups.map((group) => {
      let displayDate = "";
      if (group.dayDate && !group.dayDate.toLowerCase().startsWith("day ")) {
        // e.g. "Mon, Oct 12, 2026" or "Oct 12, 2026" -> extract "Oct 12"
        const match = group.dayDate.match(/([A-Za-z]{3}\s+\d{1,2})/);
        displayDate = match ? match[1] : group.dayDate;
      } else if (tripStartDate) {
        try {
          const base = new Date(tripStartDate);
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

  const handleEditLocation =
    onEditLocation ??
    ((location: TripLocation) => {
      setNotice(`Editing details for ${location.name} (API modal coming soon)`);
      window.setTimeout(() => setNotice(""), 2800);
    });

  async function selectLocation(location: TripLocation) {
    setSelectedId(location.id);
    setShowDetails(true);
    setSuggestions(location.suggestions ?? []);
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
        type: selectedLocation.type,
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
    };

    const nextLocations = [...locations, newStop];
    setLocations(nextLocations);
    onLocationsChange?.(nextLocations);
    onAddSuggestedStop?.(suggestion);
    setNotice(`Added ${suggestion.name} as Stop ${nextLocations.length}.`);
    window.setTimeout(() => setNotice(""), 2800);
  }

  const handleSelectDay = (dayNum: number | null) => {
    setSelectedDayFilter(dayNum);
    if (showDetails && selectedLocation && dayNum !== null && selectedLocation.dayNumber !== dayNum) {
      setShowDetails(false);
    }
  };

  return (
    <div className="h-screen min-h-screen bg-ground font-body text-ink flex flex-col overflow-hidden">
      {/* Top Navigation Header */}
      <PlanningHeader
        tripTitle={currentTripTitle}
        stopCount={locations.length}
        saveStatus={currentSaveStatus}
        isLoading={activeLoading}
        tempUnit={activeTempUnit}
        onTempUnitChange={handleTempUnitChange}
        onBack={handleBack}
        onShare={handleShare}
      />

      {/* Main Workspace */}
      <main className="flex-1 min-h-0 flex flex-col lg:flex-row">
        {/* Left Stops & Suggestions Sidebar */}
        <aside className="order-2 lg:order-1 w-full lg:w-96 h-1/2 lg:h-full shrink-0 bg-panel border-t lg:border-t-0 lg:border-r border-border flex flex-col z-10">
          {/* Calendar Dates Navigation Row at top of sidebar */}
          <DayNavigationRow
            dayItems={dayNavItems}
            selectedDay={activeDayFilter}
            onSelectDay={handleSelectDay}
          />

          {showDetails && (
            <div className="px-5 py-3 border-b border-border shrink-0">
              <button
                onClick={() => setShowDetails(false)}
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
                  visibleDayGroups.map((dayGroup) => (
                    <DayGroupSection
                      key={`day-${dayGroup.dayNumber}`}
                      dayGroup={dayGroup}
                      allLocations={locations}
                      onSelectLocation={selectLocation}
                      onEditLocation={handleEditLocation}
                      tempUnit={activeTempUnit}
                      onSelectDay={handleSelectDay}
                      isFiltered={activeDayFilter === dayGroup.dayNumber}
                      totalDays={dayGroups.length}
                    />
                  ))
                )}
              </div>
            ) : selectedLocation ? (
              <div className="space-y-4">
                <SelectedStopCard
                  location={selectedLocation}
                  stopIndex={selectedIndex >= 0 ? selectedIndex : 0}
                  onEdit={handleEditLocation}
                  tempUnit={activeTempUnit}
                />

                <SuggestedSwapsList
                  suggestions={suggestions}
                  loading={suggestionsLoading}
                  error={suggestionsError}
                  swappingId={swappingId}
                  onSwap={replaceLocation}
                />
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
          locations={visibleLocations}
          selectedLocation={selectedLocation}
          onSelectLocation={selectLocation}
          selectedDay={activeDayFilter}
          tripId={tripId}
          routeData={routeData}
          tripType={tripType}
          startCityName={loadedTrip?.startingCity}
          destinationCityName={loadedTrip?.primaryDestination}
          preferredAirline={loadedTrip?.preferences?.preferredAirline}
          isLoading={activeLoading}
          renderMap={renderMap}
        >
          {/* Right-Side Collapsible Additional Suggested Stops Tile */}
          <SuggestedStopsDrawer
            suggestions={additionalStops}
            locations={visibleLocations}
            isOpen={isAddStopsOpen}
            onToggleOpen={setIsAddStopsOpen}
            onAddSuggestedStop={handleAddSuggestedStop}
          />

          {/* Bottom Floating Route Breadcrumb */}
          <RouteBreadcrumb
            locations={visibleLocations}
            selectedId={selectedId}
            onSelectLocation={selectLocation}
            onDeselect={() => {
              setSelectedId(null);
              setShowDetails(false);
            }}
          />
        </PlanningMapArea>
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
