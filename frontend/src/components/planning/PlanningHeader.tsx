"use client";

import React from "react";
import TripDateRangePicker from "./TripDateRangePicker";

export interface PlanningHeaderProps {
  tripTitle?: string | null;
  tripType?: string | null;
  stopCount: number;
  saveStatus?: string | null;
  isLoading?: boolean;
  startDate?: string | null;
  endDate?: string | null;
  canEditDates?: boolean;
  isUpdatingDates?: boolean;
  onConfirmDates?: (startDate: string, endDate: string) => Promise<void> | void;
  onDateValidationError?: (error: string | null) => void;
  tempUnit?: "F" | "C";
  onTempUnitChange?: (unit: "F" | "C") => void;
  onBack: () => void;
  onShare: () => void;
}

export default function PlanningHeader({
  tripTitle,
  tripType = "road_trip",
  stopCount,
  saveStatus,
  isLoading = false,
  startDate,
  endDate,
  canEditDates = true,
  isUpdatingDates = false,
  onConfirmDates,
  onDateValidationError,
  tempUnit = "F",
  onTempUnitChange,
  onBack,
  onShare,
}: PlanningHeaderProps) {
  const tripTypeLabel = tripType === "destination" ? "Destination Trip" : "Road Trip";

  return (
    <header className="min-h-16 py-1.5 shrink-0 border-b border-border bg-panel flex flex-wrap items-center px-4 md:px-6 gap-3 sm:gap-4 z-20">
      <button
        onClick={onBack}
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
            {tripTitle || "Waypoint"}
          </p>
          <span className="mt-1 inline-flex items-center rounded-md bg-amber/15 text-amber border border-amber/30 px-2 py-0.5 text-[11px] font-semibold leading-none">
            {tripTypeLabel}
          </span>
        </div>
      </div>

      {/* Top Bar Calendar Date Range Picker */}
      <div className="flex items-center">
        <TripDateRangePicker
          startDate={startDate}
          endDate={endDate}
          disabled={!canEditDates}
          isSaving={isUpdatingDates}
          onConfirmDates={onConfirmDates}
          onValidationError={onDateValidationError}
        />
      </div>

      <div className="ml-auto flex items-center gap-2 sm:gap-3">
        {/* Fahrenheit / Celsius toggle */}
        <div
          className="inline-flex items-center p-0.5 rounded-lg bg-surface border border-border/80 text-xs shadow-2xs"
          role="group"
          aria-label="Temperature unit toggle"
        >
          <button
            type="button"
            onClick={() => onTempUnitChange?.("F")}
            className={`px-2.5 py-1 rounded-md text-xs font-semibold transition-all cursor-pointer ${
              tempUnit === "F"
                ? "bg-amber text-white font-bold shadow-xs"
                : "text-muted hover:text-ink hover:bg-surface-muted"
            }`}
            aria-pressed={tempUnit === "F"}
            title="Display in Fahrenheit (°F)"
          >
            °F
          </button>
          <button
            type="button"
            onClick={() => onTempUnitChange?.("C")}
            className={`px-2.5 py-1 rounded-md text-xs font-semibold transition-all cursor-pointer ${
              tempUnit === "C"
                ? "bg-amber text-white font-bold shadow-xs"
                : "text-muted hover:text-ink hover:bg-surface-muted"
            }`}
            aria-pressed={tempUnit === "C"}
            title="Display in Celsius (°C)"
          >
            °C
          </button>
        </div>

        <div className="hidden md:flex items-center gap-2 text-xs text-muted">
          {!isLoading && (
            <span className="rounded-full bg-surface px-3 py-1.5 font-medium border border-border/40">
              {stopCount} {stopCount === 1 ? "stop" : "stops"}
            </span>
          )}
          {saveStatus && (
            <span className="rounded-full bg-amber/10 text-amber font-medium px-3 py-1.5 border border-amber/20">
              {saveStatus}
            </span>
          )}
        </div>

        <button
          onClick={onShare}
          className="rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
        >
          Share
        </button>
      </div>
    </header>
  );
}


