"use client";

import React from "react";
import EditableTripTitle from "@/components/EditableTripTitle";
import Link from "next/link";
import { routes } from "@/lib/routes";
import TripDateRangePicker from "./TripDateRangePicker";
import LocationSharingToggle from "./LocationSharingToggle";
import ViewingNow, { type Viewer } from "./ViewingNow";
import type { LocationSharingStatus } from "@/lib/useLocationSharing";

export interface PlanningHeaderProps {
  tripTitle?: string | null;
  /** Owners and editors can rename the trip: click the title to edit it. */
  canEditTitle?: boolean;
  /** Save a new name (already trimmed and non-empty); throw to keep the editor open with the error. */
  onRenameTrip?: (name: string) => Promise<void> | void;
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
  /** Opens the members panel. Omitted for anyone who isn't a member of the trip. */
  onMembers?: () => void;
  /** The signed-in user's role on this trip, shown as a badge by the title. */
  role?: "owner" | "editor" | null;
  /** Other members with the trip open right now. */
  viewers?: Viewer[];
  onSettings?: () => void;
  /** Where Regenerate goes: the trip's creation form, filled in, to change its preferences and plan it again.
   * Omitted for travelers who can't edit the trip. */
  regenerateHref?: string | null;
  /** Live location sharing (story 38). Omitted for anyone who isn't a member of the trip. */
  locationSharing?: { enabled: boolean; status: LocationSharingStatus; onToggle: () => void } | null;
}

export default function PlanningHeader({
  tripTitle,
  canEditTitle = false,
  onRenameTrip,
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
  onBack,
  onShare,
  onMembers,
  role = null,
  viewers = [],
  onSettings,
  regenerateHref,
  locationSharing,
}: PlanningHeaderProps) {
  const tripTypeLabel = tripType === "destination" ? "Destination Trip" : "Road Trip";

  return (
    <header className="min-h-16 py-1.5 shrink-0 border-b border-border bg-panel flex flex-wrap items-center px-4 md:px-6 gap-3 sm:gap-4 z-20">
      <button
        onClick={onBack}
        className="flex items-center gap-2 text-sm text-muted hover:text-ink transition-colors cursor-pointer bg-transparent border-0 p-0"
        aria-label="Back to trips list"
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
          <EditableTripTitle title={tripTitle || "Waypoint"} canEdit={canEditTitle} onRename={onRenameTrip} />
          <div className="mt-1 flex items-center gap-1.5">
            <span className="inline-flex items-center rounded-md bg-amber/15 text-amber border border-amber/30 px-2 py-0.5 text-[11px] font-semibold leading-none">
              {tripTypeLabel}
            </span>
            {role && (
              <span className={role === "owner" ? "wp-tag wp-tag--solid" : "wp-tag"} style={{ fontSize: "0.6875rem", lineHeight: 1, padding: "0.125rem var(--space-2)" }}>
                {role === "owner" ? "Owner" : "Editor"}
              </span>
            )}
          </div>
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

        <ViewingNow viewers={viewers} />

        {locationSharing && (
          <LocationSharingToggle
            enabled={locationSharing.enabled}
            status={locationSharing.status}
            onToggle={locationSharing.onToggle}
          />
        )}

        {regenerateHref && (
          <Link
            href={regenerateHref}
            className="rounded border border-amber bg-amber/10 px-3 py-1.5 text-sm font-medium text-amber hover:bg-amber hover:text-white transition-colors inline-flex items-center gap-1.5"
            title="Change this trip's style, pace, off-path distance and more, then generate its itinerary again"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 12a9 9 0 1 1-2.64-6.36" />
              <path d="M21 3v6h-6" />
            </svg>
            Regenerate
          </Link>
        )}

        {onMembers && (
          <button
            onClick={onMembers}
            className="rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
          >
            Members
          </button>
        )}

        <button
          onClick={onShare}
          className="rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
        >
          Share
        </button>

        {onSettings ? (
          <button
            type="button"
            onClick={onSettings}
            className="rounded border border-border bg-panel p-2 text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer inline-flex items-center justify-center"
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
        ) : (
          <Link
            href={routes.preferences}
            className="rounded border border-border bg-panel p-2 text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer inline-flex items-center justify-center"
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
          </Link>
        )}
      </div>
    </header>
  );
}


