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
  totalDays,
}: DayGroupSectionProps) {
  return (
    <section className="rounded-xl border border-border/70 bg-surface/30 p-2 space-y-3">
      {/* Sticky header for each day with increased height, day traversal controls, and weather below title */}
      <div
        onClick={() => {
          if (onSelectDay) {
            onSelectDay(isFiltered ? null : dayGroup.dayNumber);
          }
        }}
        className={`sticky top-0 z-10 bg-panel/95 backdrop-blur-md rounded-xl p-3.5 sm:p-4 border shadow-xs flex flex-col gap-2 min-h-[72px] justify-center transition-all ${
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
            <div>
              <div className="flex items-center gap-2">
                <h2 className="font-display text-sm font-bold text-ink leading-tight truncate">
                  {dayGroup.dayTitle}
                </h2>
                {isFiltered && (
                  <span className="text-[10px] uppercase font-bold tracking-wider text-amber bg-amber/15 px-1.5 py-0.5 rounded">
                    Active Day
                  </span>
                )}
              </div>
              {dayGroup.dayDate && (
                <p className="text-[11px] text-muted truncate mt-0.5 font-medium">
                  {dayGroup.dayDate}
                </p>
              )}
            </div>
          </div>

          {/* Right actions: day traversal buttons + stop count */}
          <div
            className="flex items-center gap-1.5 shrink-0"
            onClick={(e) => e.stopPropagation()}
          >
            {isFiltered && onSelectDay && (
              <button
                type="button"
                onClick={() => onSelectDay(null)}
                className="text-[11px] font-semibold text-amber hover:text-amber-dark bg-amber/10 hover:bg-amber/20 px-2 py-1 rounded-md transition-colors cursor-pointer border border-amber/30"
                title="View all days"
              >
                All Days
              </button>
            )}

            {onSelectDay && (
              <div className="flex items-center rounded-lg bg-surface border border-border/60 p-0.5 shadow-2xs">
                <button
                  type="button"
                  onClick={() => {
                    if (dayGroup.dayNumber > 1) {
                      onSelectDay(dayGroup.dayNumber - 1);
                    } else if (isFiltered) {
                      onSelectDay(null);
                    }
                  }}
                  disabled={dayGroup.dayNumber <= 1 && !isFiltered}
                  className="h-6 w-6 rounded flex items-center justify-center text-muted hover:text-ink hover:bg-surface-muted transition-colors cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed border-0"
                  aria-label="Previous day"
                  title={dayGroup.dayNumber > 1 ? `Day ${dayGroup.dayNumber - 1}` : "Previous day"}
                >
                  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M10 13L5 8L10 3" />
                  </svg>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (!totalDays || dayGroup.dayNumber < totalDays) {
                      onSelectDay(dayGroup.dayNumber + 1);
                    }
                  }}
                  disabled={Boolean(totalDays && dayGroup.dayNumber >= totalDays)}
                  className="h-6 w-6 rounded flex items-center justify-center text-muted hover:text-ink hover:bg-surface-muted transition-colors cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed border-0"
                  aria-label="Next day"
                  title={totalDays && dayGroup.dayNumber < totalDays ? `Day ${dayGroup.dayNumber + 1}` : "Next day"}
                >
                  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6 3L11 8L6 13" />
                  </svg>
                </button>
              </div>
            )}

            <span className="rounded-full bg-surface px-2.5 py-1 text-[11px] font-semibold text-muted shrink-0 border border-border/50">
              {dayGroup.totalStops} {dayGroup.totalStops === 1 ? "stop" : "stops"}
            </span>
          </div>
        </div>

        {/* Weather of the day sitting below the day numbering title */}
        {dayGroup.dayWeather && (
          <div className="flex items-center gap-2">
            <DayWeatherTile
              weather={dayGroup.dayWeather}
              variant="compact"
              unit={tempUnit}
            />
            {dayGroup.dayWeather.condition && (
              <span className="text-xs text-muted font-medium capitalize hidden sm:inline">
                {dayGroup.dayWeather.condition}
              </span>
            )}
          </div>
        )}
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

