"use client";

import Icon from "@/components/Icon";
import React, { useRef, useState } from "react";
import type { PlanDaySummary } from "@/lib/tripAdapter";
import {
  formatIsoDateDisplay,
  resolveIsoDateForDay,
  validateActivityDateInTrip,
} from "@/lib/itineraryEdits";

export interface TimeRangeEditorProps {
  /** "HH:MM" */
  start: string;
  /** "HH:MM" */
  end: string;
  /** Current ISO date ("YYYY-MM-DD") for the activity, if known */
  date?: string | null;
  /** Current 1-based day number for the activity */
  dayNumber?: number;
  /** All days in the trip plan */
  days?: PlanDaySummary[];
  /** Trip start date ("YYYY-MM-DD") */
  tripStartDate?: string | null;
  /** Trip end date ("YYYY-MM-DD") */
  tripEndDate?: string | null;
  /** Activity name for clear validation messages */
  activityName?: string;
  /** Which input to focus when opening ("date" | "time") */
  focusField?: "date" | "time";
  /** External schedule error message (e.g., closed hours) */
  error?: string | null;
  /** Callback fired immediately when the user selects a date outside the trip range */
  onDateWarning?: (message: string | null) => void;
  /** Called with updated start time, end time, and optional target dayNumber / ISO date */
  onSave: (start: string, end: string, targetDayNumber?: number, targetDate?: string) => void;
  onCancel: () => void;
}

/**
 * Modular Activity Date & Time Schedule Editor (`TimeRangeEditor` / `ActivityScheduleEditor`).
 * Lets a user change an activity's date (via a calendar date input or day selector) and start/end times,
 * and prevents & warns the user if a selected date is outside the trip's planned date range.
 * Designed to be reusable across both `/trip-planning` and `/calendar`.
 */
export default function TimeRangeEditor({
  start,
  end,
  date,
  dayNumber = 1,
  days = [],
  tripStartDate,
  tripEndDate,
  activityName,
  focusField = "time",
  error,
  onDateWarning,
  onSave,
  onCancel,
}: TimeRangeEditorProps) {
  const dateInputRef = useRef<HTMLInputElement | null>(null);

  const initialIsoDate =
    (date && /^\d{4}-\d{2}-\d{2}$/.test(date.slice(0, 10)) ? date.slice(0, 10) : null) ||
    resolveIsoDateForDay(dayNumber, days, tripStartDate) ||
    "";

  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(end);
  const [selectedDate, setSelectedDate] = useState<string>(initialIsoDate);
  const [dateError, setDateError] = useState<string | null>(null);

  const hasDateSupport = Boolean(initialIsoDate || tripStartDate || days.length > 0);
  const validTime = /^\d{2}:\d{2}$/.test(from) && /^\d{2}:\d{2}$/.test(to) && to > from;

  // Validate selected date against the trip's date range
  const dateValidation =
    hasDateSupport && selectedDate
      ? validateActivityDateInTrip(selectedDate, days, tripStartDate, tripEndDate, activityName)
      : { valid: true, dayNumber, isoDate: selectedDate || null, error: null };

  const activeDateError = dateError || dateValidation.error;
  const canSave = validTime && (!hasDateSupport || !selectedDate || dateValidation.valid);

  function handleDateInputChange(nextDate: string) {
    setSelectedDate(nextDate);
    if (!nextDate) {
      const msg = `Please select a valid date for ${activityName || "this activity"}.`;
      setDateError(msg);
      onDateWarning?.(msg);
      return;
    }
    const check = validateActivityDateInTrip(
      nextDate,
      days,
      tripStartDate,
      tripEndDate,
      activityName
    );
    if (!check.valid) {
      setDateError(check.error);
      onDateWarning?.(check.error);
    } else {
      setDateError(null);
      onDateWarning?.(null);
    }
  }

  function handleOpenCalendarPicker() {
    const input = dateInputRef.current;
    if (!input) return;
    input.focus();
    const pickerInput = input as HTMLInputElement & { showPicker?: () => void };
    if (typeof pickerInput.showPicker === "function") {
      try {
        pickerInput.showPicker();
      } catch {
        // Fallback to standard focus if browser blocks programmatic showPicker
      }
    }
  }

  const resolvedTargetDay = dateValidation.valid
    ? (dateValidation.dayNumber ?? dayNumber)
    : null;

  return (
    <form
      className="w-full rounded-lg border border-border bg-surface/60 p-2.5 flex flex-col gap-2"
      onClick={(event) => event.stopPropagation()}
      onSubmit={(event) => {
        event.preventDefault();
        if (hasDateSupport && selectedDate) {
          const check = validateActivityDateInTrip(
            selectedDate,
            days,
            tripStartDate,
            tripEndDate,
            activityName
          );
          if (!check.valid) {
            setDateError(check.error);
            onDateWarning?.(check.error);
            return;
          }
          if (validTime) {
            onSave(from, to, check.dayNumber ?? dayNumber, check.isoDate ?? selectedDate);
          }
          return;
        }
        if (validTime) {
          onSave(from, to, dayNumber);
        }
      }}
      onKeyDown={(event) => event.key === "Escape" && onCancel()}
    >
      {/* Calendar Date Selector Row */}
      {hasDateSupport && (
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-muted shrink-0">
            Date
          </span>
          <div className="flex items-center gap-1 flex-wrap">
            <button
              type="button"
              onClick={handleOpenCalendarPicker}
              title="Open calendar to choose activity date"
              aria-label="Open calendar to choose activity date"
              className="inline-flex items-center justify-center rounded-md border border-border bg-panel p-1 text-amber hover:border-amber hover:bg-amber/10 transition-colors cursor-pointer"
            >
              <svg
                width="13"
                height="13"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <rect x="2" y="3" width="12" height="11" rx="2" />
                <path d="M2 6.5h12M5.5 1.5v3M10.5 1.5v3" />
              </svg>
            </button>
            <input
              ref={dateInputRef}
              type="date"
              value={selectedDate}
              autoFocus={focusField === "date"}
              onChange={(e) => handleDateInputChange(e.target.value)}
              aria-label={`Activity date for ${activityName || "stop"}`}
              aria-invalid={Boolean(activeDateError)}
              className={`rounded-md border bg-panel px-2 py-0.5 text-[11px] font-medium text-ink focus:outline-none cursor-pointer ${
                activeDateError
                  ? "border-red-500 ring-1 ring-red-500/20"
                  : "border-border focus:border-amber"
              }`}
            />
            {resolvedTargetDay != null ? (
              <span className="rounded bg-amber/10 border border-amber/25 px-1.5 py-0.5 text-[10px] font-semibold text-amber">
                Day {resolvedTargetDay}
                {resolvedTargetDay !== dayNumber ? ` (was Day ${dayNumber})` : ""}
              </span>
            ) : (
              <span className="rounded bg-amber-50 border border-amber-300 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                Outside trip dates
              </span>
            )}
          </div>
          {tripStartDate && tripEndDate && (
            <span className="text-[10px] text-muted ml-auto">
              Trip: {formatIsoDateDisplay(tripStartDate)} – {formatIsoDateDisplay(tripEndDate)}
            </span>
          )}
        </div>
      )}

      {/* Time Range Selector Row */}
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="text-[10px] font-semibold uppercase tracking-wider text-muted shrink-0">
          Time
        </span>
        <input
          type="time"
          value={from}
          autoFocus={focusField === "time"}
          step={300}
          onChange={(e) => setFrom(e.target.value)}
          aria-label="Start time"
          className="rounded-md border border-border bg-panel px-1.5 py-0.5 text-[11px] text-ink focus:outline-none focus:border-amber"
        />
        <span className="text-[11px] text-muted">to</span>
        <input
          type="time"
          value={to}
          step={300}
          onChange={(e) => setTo(e.target.value)}
          aria-label="End time"
          aria-invalid={!validTime || Boolean(error)}
          className={`rounded-md border bg-panel px-1.5 py-0.5 text-[11px] text-ink focus:outline-none ${
            validTime && !error ? "border-border focus:border-amber" : "border-red-500"
          }`}
        />
        <div className="flex items-center gap-1 ml-auto">
          <button
            type="submit"
            disabled={!canSave}
            className="rounded-md bg-amber text-white px-2.5 py-0.5 text-[11px] font-semibold border-0 cursor-pointer disabled:opacity-50"
          >
            Save
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-md bg-transparent text-muted px-1.5 py-0.5 text-[11px] font-semibold border-0 cursor-pointer hover:text-ink"
          >
            Cancel
          </button>
        </div>
      </div>

      {/* Validation Warnings & Errors */}
      {activeDateError && (
        <div
          role="alert"
          className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-900 leading-snug flex items-start gap-1.5"
        >
          <Icon name="triangle-alert" size={14} className="shrink-0" />
          <span>{activeDateError}</span>
        </div>
      )}
      {!validTime && (
        <div
          role="alert"
          className="rounded-md border border-red-300 bg-red-50 px-2.5 py-1.5 text-[11px] font-medium text-red-700 leading-snug"
        >
          The end time must be after the start time.
        </div>
      )}
      {validTime && !activeDateError && error && (
        <div
          role="alert"
          className="rounded-md border border-red-300 bg-red-50 px-2.5 py-1.5 text-[11px] font-medium text-red-700 leading-snug"
        >
          {error}
        </div>
      )}
    </form>
  );
}

export { TimeRangeEditor as ActivityScheduleEditor };
