"use client";

import Icon from "@/components/Icon";
import React, { useState, useEffect } from "react";

export interface TripDateRangeValidation {
  valid: boolean;
  error: string | null;
  startError?: string;
  endError?: string;
  days: number | null;
}

/** Today's date in local YYYY-MM-DD format. */
export function getTodayDateString(): string {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/** Days in the trip, both ends included; null until both dates are valid and in order. */
export function getTripDayCount(start: string, end: string): number | null {
  if (!start || !end) return null;
  const startMs = Date.parse(`${start}T00:00:00Z`);
  const endMs = Date.parse(`${end}T00:00:00Z`);
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return null;
  const days = Math.round((endMs - startMs) / 86_400_000) + 1;
  return Number.isFinite(days) && days >= 1 ? days : null;
}

function isValidIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  if (isNaN(parsed.getTime())) return false;
  return parsed.toISOString().slice(0, 10) === value;
}

/**
 * Validate a trip's start and end dates using the same rules as Trip Creation:
 * - Neither date may be empty or malformed
 * - Neither date may be in the past
 * - Return date cannot be earlier than departure date
 * - Trips are limited to at most 30 days
 */
export function validateTripDateRange(
  startDate: string,
  endDate: string,
  todayOverride?: string
): TripDateRangeValidation {
  const todayDate = todayOverride ?? getTodayDateString();
  let startError: string | undefined;
  let endError: string | undefined;

  if (!startDate) {
    startError = "Departure date is required.";
  } else if (!isValidIsoDate(startDate)) {
    startError = "Please enter a valid departure date.";
  } else if (startDate < todayDate) {
    startError = "Departure date cannot be in the past.";
  }

  if (!endDate) {
    endError = "Return date is required.";
  } else if (!isValidIsoDate(endDate)) {
    endError = "Please enter a valid return date.";
  } else if (startDate && isValidIsoDate(startDate) && endDate < startDate) {
    endError = "Return date cannot be earlier than departure date.";
  } else if (endDate < todayDate) {
    endError = "Return date cannot be in the past.";
  } else if (startDate && isValidIsoDate(startDate)) {
    const days = getTripDayCount(startDate, endDate);
    if (days != null && days > 30) {
      endError = "Trips are limited to at most 30 days.";
    }
  }

  const error = startError ?? endError ?? null;
  return {
    valid: error === null,
    error,
    startError,
    endError,
    days: error === null ? getTripDayCount(startDate, endDate) : null,
  };
}

export const LATEST_TRIP_DATES_STORAGE_KEY = "waypoint_latest_trip_dates";

export interface StoredTripDatesRecord {
  tripId: string;
  startDate: string;
  endDate: string;
  updatedAt: string;
}

/** Persist updated trip dates to localStorage so Trip Creation, Trip Planning, and Calendar stay in sync. */
export function persistTripDatesToStorage(
  tripId: string | null | undefined,
  startDate: string,
  endDate: string
): void {
  if (typeof window === "undefined") return;
  try {
    const record: StoredTripDatesRecord = {
      tripId: tripId || "draft",
      startDate,
      endDate,
      updatedAt: new Date().toISOString(),
    };
    localStorage.setItem(LATEST_TRIP_DATES_STORAGE_KEY, JSON.stringify(record));

    const rawTrips = localStorage.getItem("waypoint_trips");
    if (rawTrips) {
      const parsed = JSON.parse(rawTrips);
      if (Array.isArray(parsed) && parsed.length > 0) {
        let matched = false;
        const updatedTrips = parsed.map((item: Record<string, unknown>, idx: number) => {
          if (
            (tripId && item && item.id === tripId) ||
            (!tripId && idx === 0 && item && typeof item === "object")
          ) {
            matched = true;
            return {
              ...item,
              departureDate: startDate,
              returnDate: endDate,
              startDate,
              endDate,
              updatedAt: record.updatedAt,
            };
          }
          return item;
        });
        if (!matched && !tripId && typeof parsed[0] === "object" && parsed[0] !== null) {
          updatedTrips[0] = {
            ...(parsed[0] as Record<string, unknown>),
            departureDate: startDate,
            returnDate: endDate,
            startDate,
            endDate,
            updatedAt: record.updatedAt,
          };
        }
        localStorage.setItem("waypoint_trips", JSON.stringify(updatedTrips));
      }
    }
  } catch {
    // ignore storage errors
  }
}

/** Read the most recently saved trip dates from localStorage (matching tripId if provided). */
export function readPersistedTripDates(
  tripId?: string | null
): { startDate: string; endDate: string } | null {
  if (typeof window === "undefined") return null;
  try {
    const rawLatest = localStorage.getItem(LATEST_TRIP_DATES_STORAGE_KEY);
    if (rawLatest) {
      const latest = JSON.parse(rawLatest) as Partial<StoredTripDatesRecord>;
      if (
        latest &&
        typeof latest.startDate === "string" &&
        typeof latest.endDate === "string" &&
        latest.startDate &&
        latest.endDate &&
        (!tripId || latest.tripId === tripId || latest.tripId === "draft")
      ) {
        return { startDate: latest.startDate, endDate: latest.endDate };
      }
    }
    const rawTrips = localStorage.getItem("waypoint_trips");
    if (rawTrips) {
      const parsed = JSON.parse(rawTrips);
      if (Array.isArray(parsed)) {
        const match = tripId
          ? parsed.find((item: { id?: string }) => item && item.id === tripId)
          : parsed[0];
        if (match && typeof match === "object") {
          const s = (match.startDate as string) || (match.departureDate as string) || "";
          const e = (match.endDate as string) || (match.returnDate as string) || "";
          if (s && e) return { startDate: s, endDate: e };
        }
      }
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

export interface TripDateRangePickerProps {
  startDate?: string | null;
  endDate?: string | null;
  disabled?: boolean;
  isSaving?: boolean;
  onConfirmDates?: (startDate: string, endDate: string) => Promise<void> | void;
  onValidationError?: (error: string | null) => void;
}

export default function TripDateRangePicker({
  startDate = "",
  endDate = "",
  disabled = false,
  isSaving = false,
  onConfirmDates,
  onValidationError,
}: TripDateRangePickerProps) {
  const normalizedStart = startDate ? startDate.slice(0, 10) : "";
  const normalizedEnd = endDate ? endDate.slice(0, 10) : "";

  const [draftStart, setDraftStart] = useState<string>(normalizedStart);
  const [draftEnd, setDraftEnd] = useState<string>(normalizedEnd);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDraftStart(normalizedStart);
    setDraftEnd(normalizedEnd);
    setError(null);
  }, [normalizedStart, normalizedEnd]);

  const isDirty = draftStart !== normalizedStart || draftEnd !== normalizedEnd;

  const handleStartChange = (nextStart: string) => {
    setDraftStart(nextStart);
    if (!nextStart || (draftEnd && nextStart)) {
      const check = validateTripDateRange(nextStart, draftEnd);
      const nextErr = check.startError ?? check.endError ?? null;
      setError(nextErr);
      onValidationError?.(nextErr);
    } else {
      setError(null);
      onValidationError?.(null);
    }
  };

  const handleEndChange = (nextEnd: string) => {
    setDraftEnd(nextEnd);
    if (!nextEnd || (draftStart && nextEnd)) {
      const check = validateTripDateRange(draftStart, nextEnd);
      const nextErr = check.endError ?? check.startError ?? null;
      setError(nextErr);
      onValidationError?.(nextErr);
    } else {
      setError(null);
      onValidationError?.(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (disabled || isSaving) return;

    const check = validateTripDateRange(draftStart, draftEnd);
    if (!check.valid) {
      setError(check.error);
      onValidationError?.(check.error);
      return;
    }

    setError(null);
    onValidationError?.(null);
    await onConfirmDates?.(draftStart, draftEnd);
  };

  const handleReset = () => {
    setDraftStart(normalizedStart);
    setDraftEnd(normalizedEnd);
    setError(null);
    onValidationError?.(null);
  };

  return (
    <div className="relative flex flex-col">
      <form
        onSubmit={handleSubmit}
        aria-label="Trip date range"
        className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 bg-surface text-xs transition-colors ${
          error ? "border-red-500 ring-1 ring-red-500/20" : isDirty ? "border-amber" : "border-border/80"
        }`}
      >
        <svg
          width="13"
          height="13"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          className="text-amber shrink-0"
          aria-hidden="true"
        >
          <rect x="2" y="3" width="12" height="11" rx="2" />
          <path d="M2 6.5h12M5.5 1.8v2.4M10.5 1.8v2.4" strokeLinecap="round" />
        </svg>

        <label className="sr-only" htmlFor="header-trip-start-date">
          Departure Date
        </label>
        <input
          id="header-trip-start-date"
          type="date"
          aria-label="Departure Date"
          disabled={disabled || isSaving}
          value={draftStart}
          onChange={(e) => handleStartChange(e.target.value)}
          className="bg-transparent border-0 text-xs font-medium text-ink focus:outline-none cursor-pointer disabled:cursor-default disabled:opacity-60 px-1 py-0.5 rounded hover:bg-panel/80"
        />

        <span className="text-muted text-[11px] select-none" aria-hidden="true">
          →
        </span>

        <label className="sr-only" htmlFor="header-trip-end-date">
          Return Date
        </label>
        <input
          id="header-trip-end-date"
          type="date"
          aria-label="Return Date"
          disabled={disabled || isSaving}
          value={draftEnd}
          onChange={(e) => handleEndChange(e.target.value)}
          className="bg-transparent border-0 text-xs font-medium text-ink focus:outline-none cursor-pointer disabled:cursor-default disabled:opacity-60 px-1 py-0.5 rounded hover:bg-panel/80"
        />

        {!disabled && (
          <div className="flex items-center gap-1 pl-1 border-l border-border/70">
            <button
              type="submit"
              disabled={isSaving}
              aria-label="Confirm trip dates"
              title="Confirm and update trip dates"
              className={`rounded-md px-2 py-0.5 text-[11px] font-semibold border-0 transition-colors cursor-pointer disabled:opacity-50 ${
                isDirty || error
                  ? "bg-amber text-white hover:bg-amber/90 shadow-2xs"
                  : "bg-amber/15 text-amber hover:bg-amber hover:text-white"
              }`}
            >
              {isSaving ? "Updating…" : "Confirm"}
            </button>
            {isDirty && !isSaving && (
              <button
                type="button"
                onClick={handleReset}
                aria-label="Reset trip dates"
                title="Reset to saved dates"
                className="rounded-md bg-transparent text-muted hover:text-ink px-1 py-0.5 text-[11px] border-0 cursor-pointer leading-none"
              >
                ✕
              </button>
            )}
          </div>
        )}
      </form>

      {error && (
        <div
          role="alert"
          className="mt-1 rounded-md border border-red-400/50 bg-red-50 px-2.5 py-1 text-[11px] font-medium text-red-700 shadow-sm flex items-center justify-between gap-2 z-30"
        >
          <span><Icon name="triangle-alert" size={14} className="mr-1" />{error}</span>
          <button
            type="button"
            onClick={() => {
              setError(null);
              onValidationError?.(null);
            }}
            aria-label="Dismiss date error"
            className="text-red-700/70 hover:text-red-800 bg-transparent border-0 p-0 cursor-pointer text-[11px] leading-none"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}

