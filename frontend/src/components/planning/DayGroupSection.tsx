"use client";

import React from "react";
import type { DayGroupedLocations, TripLocation } from "./types";
import LocationTile from "./LocationTile";
import { DayWeatherTile } from "@/components/WeatherTile";

export interface DayGroupSectionProps {
  dayGroup: DayGroupedLocations;
  allLocations: TripLocation[];
  onSelectLocation: (location: TripLocation) => void;
  onEditLocation: (location: TripLocation) => void;
  tempUnit?: "F" | "C";
  onSelectDay?: (dayNumber: number | null) => void;
  isFiltered?: boolean;
  totalDays?: number;
}

export default function DayGroupSection({
  dayGroup,
  allLocations,
  onSelectLocation,
  onEditLocation,
  tempUnit = "F",
  onSelectDay,
  isFiltered = false,
}: DayGroupSectionProps) {
  return (
    <section className="rounded-xl border border-border/70 bg-surface/30 p-2 space-y-3 min-w-0 overflow-hidden">
      {/* Sticky header for each day with increased height, day traversal controls, and weather below title */}
      <div
        onClick={() => {
          if (onSelectDay) {
            onSelectDay(isFiltered ? null : dayGroup.dayNumber);
          }
        }}
        className={`sticky top-0 z-10 bg-panel/95 backdrop-blur-md rounded-xl p-3.5 sm:p-4 border shadow-xs flex flex-col gap-2 min-h-[72px] justify-center transition-all w-full min-w-0 overflow-hidden ${
          onSelectDay ? "cursor-pointer hover:border-amber/50" : ""
        } ${
          isFiltered
            ? "border-amber/60 bg-amber/[0.04] ring-1 ring-amber/20"
            : "border-border/80"
        }`}
        role={onSelectDay ? "button" : undefined}
        tabIndex={onSelectDay ? 0 : undefined}
        onKeyDown={(e) => {
          if (onSelectDay && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            onSelectDay(isFiltered ? null : dayGroup.dayNumber);
          }
        }}
        aria-label={
          onSelectDay
            ? `${dayGroup.dayTitle}: ${isFiltered ? "Click to view all days" : "Click to focus Day " + dayGroup.dayNumber}`
            : dayGroup.dayTitle
        }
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
            unit={tempUnit}
          />
          {!isFiltered && dayGroup.dayWeather?.condition && (
            <span className="text-xs text-muted font-medium capitalize hidden sm:inline">
              {dayGroup.dayWeather.condition}
            </span>
          )}
        </div>
      </div>

      {/* Activity tiles for this day */}
      <div className="space-y-3">
        {dayGroup.locations.map((location) => {
          const stopIndex = allLocations.findIndex((loc) => loc.id === location.id);
          return (
            <LocationTile
              key={location.id}
              location={location}
              stopIndex={stopIndex >= 0 ? stopIndex : 0}
              onSelect={onSelectLocation}
              onEdit={onEditLocation}
              tempUnit={tempUnit}
            />
          );
        })}
      </div>
    </section>
  );
}

