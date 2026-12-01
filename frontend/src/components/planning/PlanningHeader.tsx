"use client";

import Icon from "@/components/Icon";
import React from "react";
import EditableTripTitle from "@/components/EditableTripTitle";
import Link from "next/link";
import LocationSharingToggle from "./LocationSharingToggle";
import ViewingNow, { type Viewer } from "./ViewingNow";
import type { LocationSharingStatus } from "@/lib/useLocationSharing";
import type { DayNavItem } from "./DayNavigationRow";
import type { TripMember, BudgetSummary } from "@/lib/api";
import { hiddenDayLabel } from "@/lib/hiddenDates";

export interface PlanningHeaderProps {
  tripTitle?: string | null;
  /** Owners and editors can rename the trip: click the title to edit it. */
  canEditTitle?: boolean;
  /** Save a new name (already trimmed and non-empty); throw to keep the editor open with the error. */
  onRenameTrip?: (name: string) => Promise<void> | void;
  tripType?: string | null;
  stopCount: number;
  saveStatus?: string | null;
  onFlushSave?: () => Promise<void> | void;
  isLoading?: boolean;
  startDate?: string | null;
  endDate?: string | null;
  canEditDates?: boolean;
  isUpdatingDates?: boolean;
  onConfirmDates?: (startDate: string, endDate: string) => Promise<void> | void;
  onDateValidationError?: (error: string | null) => void;
  tempUnit?: "F" | "C";
  onTempUnitChange?: (unit: "F" | "C") => void;
  onBack?: () => void;
  onShare: () => void;
  /** Copies the trip into the viewer's own trips (CopyTripDialog). Omitted where there's no saved trip to copy. */
  onCopy?: () => void;
  /** Opens the members panel. Omitted for anyone who isn't a member of the trip. */
  onMembers?: () => void;
  /** Opens the trip's packing list. Omitted for anyone who isn't a member. Shown below lg, where the sidebar's own
   * Packing List button (beside View Calendar) is hidden. */
  onPacking?: () => void;
  /** Start the trip (owners and editors, Story 5): it opens day by day, with its photo album, from then on. */
  onStart?: () => void;
  /** Opens the trip's version history. Omitted for anyone who can't restore a version (only owners and editors can). */
  onVersionHistory?: () => void;
  /** Opens Import booking (a confirmation read into the plan). Omitted for anyone who can't edit the plan. */
  onImportBooking?: () => void;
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
  /** Horizontal day items across the top bar (matching user design) */
  dayItems?: DayNavItem[];
  selectedDay?: number | null;
  onSelectDay?: (dayNumber: number | null) => void;
  /** Destination trips: a pseudo-day after All Days for each flight, picking one highlights its path on the map. */
  flightLegs?: { id: string; label: string; beforeDayIndex?: number }[];
  activeFlightLeg?: number | null;
  onSelectFlightLeg?: (index: number) => void;
  members?: TripMember[];
  /** Trip budget summary displayed simply in the middle of header */
  budgetSummary?: BudgetSummary | null;
  /** The trip's full cost as the budget tracker counts it (every flight and stay, the traveler's picks); the plan's
   * own total when not given. */
  totalUsd?: number | null;
  onOpenBudget?: () => void;
  /** Whether the budget breakdown is open: it drops down from the budget button, like the site's other menus. */
  budgetOpen?: boolean;
  /** The breakdown shown in that dropdown (the planning page builds it: it holds the trip's flights and hotels). */
  budgetPanel?: React.ReactNode;
  /** The trip's Budget page (group total, expenses, settling up), linked under the breakdown for members. */
  budgetHref?: string | null;
  /** Close the breakdown: a click outside it, or Escape. */
  onCloseBudget?: () => void;
  /** Leave out how many travelers are on it (and the cost per person): a community trip opened from Browse Trips. */
  hideTravelers?: boolean;
}

function formatDateRangeLabel(start?: string | null, end?: string | null): string {
  if (!start) return "";
  // A shared trip without its dates: its length instead ("Day 1 – Day 5" would say the same, less plainly).
  if (hiddenDayLabel(start)) {
    const days = Number((end ? hiddenDayLabel(end) : "Day 1")?.slice(4) ?? 1);
    return `${days} ${days === 1 ? "day" : "days"}`;
  }
  const formatPart = (iso: string) => {
    const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    return isNaN(dt.getTime()) ? iso : dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  };
  const startStr = formatPart(start);
  if (!end || end === start) return startStr;
  const [sy, sm] = start.slice(0, 10).split("-").map(Number);
  const [ey, em, ed] = end.slice(0, 10).split("-").map(Number);
  if (sy === ey && sm === em) {
    return `${startStr} – ${ed}`;
  }
  return `${startStr} – ${formatPart(end)}`;
}

export default function PlanningHeader({
  tripTitle,
  canEditTitle = false,
  onRenameTrip,
  tripType = "road_trip",
  stopCount,
  saveStatus,
  onFlushSave,
  isLoading = false,
  startDate,
  endDate,
  canEditDates = true,
  isUpdatingDates = false,
  onConfirmDates,
  onDateValidationError,
  onBack,
  onShare,
  onCopy,
  onMembers,
  onPacking,
  onStart,
  onVersionHistory,
  onImportBooking,
  role = null,
  viewers = [],
  onSettings,
  regenerateHref,
  locationSharing,
  dayItems,
  selectedDay = null,
  onSelectDay,
  flightLegs,
  activeFlightLeg = null,
  onSelectFlightLeg,
  members,
  budgetSummary,
  totalUsd,
  onOpenBudget,
  budgetOpen = false,
  budgetPanel,
  budgetHref,
  onCloseBudget,
  hideTravelers = false,
}: PlanningHeaderProps) {
  const tripTypeLabel = tripType === "destination" ? "Destination Trip" : "Road Trip";
  const dateRangeStr = formatDateRangeLabel(startDate, endDate);
  // Who's on the trip; the plan's budget counts them too (it's per traveler, a room's price split among its people).
  const travelerCount = members && members.length > 0 ? members.length : Math.max(1, budgetSummary?.travelers ?? 1);
  const travelersLabel = hideTravelers ? "" : `${travelerCount} traveler${travelerCount > 1 ? "s" : ""}`;
  const subtitleLabel = [dateRangeStr, travelersLabel].filter(Boolean).join(" · ");

  // Avatar list for top right matching user image
  const memberList = members && members.length > 0
    ? members.map((m) => {
        const name = m.username || "Traveler";
        const parts = name.trim().split(/\s+/);
        const initials = parts.length > 1
          ? (parts[0][0] + parts[1][0]).toUpperCase()
          : name.slice(0, 2).toUpperCase();
        return { id: m.userId || name, initials, name };
      })
    : [
        { id: "1", initials: "AM", name: "Alex" },
        { id: "2", initials: "JK", name: "Jianing" },
        { id: "3", initials: "LT", name: "Lin" },
        { id: "4", initials: "RS", name: "Ryan" },
      ];

  const budgetRef = React.useRef<HTMLDivElement>(null);
  const showBudgetPanel = budgetOpen && Boolean(budgetPanel);
  React.useEffect(() => {
    if (!showBudgetPanel || !onCloseBudget) return;
    const onPointerDown = (event: PointerEvent) => {
      if (budgetRef.current && !budgetRef.current.contains(event.target as Node)) onCloseBudget();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseBudget();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [showBudgetPanel, onCloseBudget]);

  return (
    // relative z-40: the budget dropdown hangs below the header, over the map and its pills.
    <header className="relative shrink-0 border-b border-border bg-panel flex flex-col z-40">
      {/* Row 1: Trip Title, Subtitle, Date Picker, Member Avatars, Share Button */}
      <div className="min-h-16 py-2 px-3 sm:px-6 lg:px-8 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {/* Left: back to My Trips (the planner has no site nav over it), then the title and subtitle */}
        <div className="min-w-[min(100%,14rem)] flex-1 basis-56 flex items-center gap-3">
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              aria-label="Back to My Trips"
              title="Back to My Trips"
              className="shrink-0 flex items-center justify-center w-9 h-9 rounded-full border border-border/80 bg-surface/80 text-muted hover:text-ink hover:border-amber transition-colors cursor-pointer shadow-2xs"
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2"
                strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M10 3L5 8l5 5" />
              </svg>
            </button>
          )}
          <div className="min-w-0 flex-1">
          <EditableTripTitle title={tripTitle || "Waypoint"} canEdit={canEditTitle} onRename={onRenameTrip} />
          <p className="text-xs text-muted font-medium mt-0.5 truncate">
            {subtitleLabel}
            {tripTypeLabel && (
              <span className="ml-2 inline-flex items-center rounded-md bg-amber/10 text-amber border border-amber/25 px-1.5 py-0.2 text-[10px] font-semibold">
                {tripTypeLabel}
              </span>
            )}
            {role && (
              <span
                className={`ml-1.5 align-middle ${role === "owner" ? "wp-tag wp-tag--solid" : "wp-tag"}`}
                style={{ fontSize: "0.6875rem", lineHeight: 1, padding: "0.125rem var(--space-2)" }}
              >
                {role === "owner" ? "Owner" : "Editor"}
              </span>
            )}
          </p>
          </div>
        </div>

        {/* Center: a failed save (saving is automatic, so nothing shows while it works) & Simplified Budget Pill */}
        <div className="flex items-center gap-2 shrink-0">
          {saveStatus === "Not saved" && (
            <button
              type="button"
              onClick={() => onFlushSave?.()}
              className="flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-surface/80 text-ink hover:text-amber dark:bg-stone-900 dark:text-stone-100 border border-border/80 hover:border-amber/60 shadow-xs backdrop-blur-md transition-all cursor-pointer shrink-0"
              title="Your last change wasn't saved. Click to try again."
            >
              <span className="w-2 h-2 rounded-full bg-amber animate-pulse shrink-0" />
              <span className="whitespace-nowrap">Not saved · Retry</span>
            </button>
          )}

          {budgetSummary && (
            <div ref={budgetRef} className="relative hidden md:block shrink-0">
            <button
              type="button"
              onClick={onOpenBudget}
              aria-expanded={showBudgetPanel}
              aria-haspopup="dialog"
              className={`flex items-center gap-2 px-4 py-1.5 rounded-full border transition-all cursor-pointer shadow-xs group ${
                showBudgetPanel
                  ? "border-amber bg-surface"
                  : "border-border/80 bg-surface/80 hover:bg-surface hover:border-amber/50"
              }`}
              title={showBudgetPanel ? "Hide the budget breakdown" : "Click to view full trip budget breakdown"}
              aria-label={showBudgetPanel ? "Hide budget breakdown" : "View budget breakdown"}
            >
              <svg className="w-3.5 h-3.5 shrink-0 text-amber" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" />
                <path d="M3 5v14a2 2 0 0 0 2 2h16v-5" />
                <path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
              </svg>
              {/* Per traveler, like the budget itself (their share of a room included); the group's total beside it. */}
              <span className="text-xs sm:text-sm font-semibold text-ink">
                {budgetSummary.budgetUsd != null ? (
                  <>
                    <span className="text-muted font-normal">Budget: </span>
                    ${Math.round(totalUsd ?? budgetSummary.totalUsd).toLocaleString()}
                    <span className="text-muted font-normal"> / ${Math.round(budgetSummary.budgetUsd).toLocaleString()}</span>
                  </>
                ) : (
                  <>
                    <span className="text-muted font-normal">Est. Total: </span>
                    ${Math.round(totalUsd ?? budgetSummary.totalUsd).toLocaleString()}
                  </>
                )}
                {travelerCount > 1 && <span className="text-muted font-normal"> each</span>}
              </span>
              {!hideTravelers && travelerCount > 1 && (
                <span className="text-[10px] text-muted font-normal hidden lg:inline">
                  (${Math.round((totalUsd ?? budgetSummary.totalUsd) * travelerCount).toLocaleString()} for the group)
                </span>
              )}
              <svg
                className={`w-3.5 h-3.5 transition-all ml-0.5 ${
                  showBudgetPanel ? "rotate-180 text-amber" : "text-muted group-hover:text-amber"
                }`}
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
              >
                <path
                  fillRule="evenodd"
                  d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z"
                  clipRule="evenodd"
                />
              </svg>
            </button>
            {showBudgetPanel && (
              <div
                role="dialog"
                aria-label="Trip budget"
                className="absolute top-full left-1/2 -translate-x-1/2 mt-2 z-50 w-[420px] max-w-[calc(100vw-2rem)] max-h-[min(78vh,calc(100vh-9rem))] flex flex-col bg-panel border border-border rounded-2xl shadow-xl overflow-hidden wp-dropdown-in"
              >
                {budgetPanel}
                {budgetHref && (
                  <a href={budgetHref}
                    className="shrink-0 border-t border-border px-4 py-3 text-sm font-semibold text-amber hover:bg-surface flex items-center justify-between">
                    <span>Open group budget: expenses, splits and paying back</span>
                    <span aria-hidden="true">→</span>
                  </a>
                )}
              </div>
            )}
            </div>
          )}
        </div>

        {/* Center/Right: Share & Controls */}
        <div className="flex flex-wrap items-center justify-end gap-2 sm:gap-3 [&>*]:whitespace-nowrap">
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
              className="hidden md:inline-flex rounded-full border border-amber bg-amber/10 px-4 py-1.5 text-xs sm:text-sm font-semibold text-amber hover:bg-amber hover:text-white transition-colors items-center gap-1.5 shadow-2xs"
              title="Change trip style/pace and regenerate"
            >
              <span>Regenerate</span>
            </Link>
          )}

          {onVersionHistory && (
            <button
              type="button"
              onClick={onVersionHistory}
              className="rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
            >
              Version history
            </button>
          )}

          {onImportBooking && (
            <button
              type="button"
              onClick={onImportBooking}
              className="rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
            >
              Import booking
            </button>
          )}

          {onMembers && (
            <button
              type="button"
              onClick={onMembers}
              className="rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
            >
              Members
            </button>
          )}

          {onPacking && (
            <button
              type="button"
              onClick={onPacking}
              className="lg:hidden rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
            >
              Packing
            </button>
          )}

          {onCopy && (
            <button
              type="button"
              onClick={onCopy}
              className="rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
            >
              Copy to My Trips
            </button>
          )}

          {/* Share Button */}
          <button
            type="button"
            onClick={onShare}
            className="rounded-full border border-stone-800 bg-transparent px-4 py-1.5 text-xs sm:text-sm font-semibold text-stone-900 hover:border-amber hover:text-amber transition-colors cursor-pointer shadow-2xs"
          >
            Share
          </button>

          {/* Start trip: the next step once the plan's ready, last in the row (the far right) */}
          {onStart && (
            <button
              type="button"
              onClick={onStart}
              className="rounded-full border border-stone-800 bg-stone-900 px-4 py-1.5 text-xs sm:text-sm font-semibold text-white hover:bg-amber hover:border-amber transition-colors cursor-pointer shadow-2xs"
            >
              Start trip
            </button>
          )}
        </div>
      </div>

      {/* Row 2: Top Bar Horizontal Day Navigation Bar. Fixed height: if picking a day changed it, the map below would
          resize, and each resize blanks the map until it redraws (the day-switch flicker). */}
      {dayItems && dayItems.length > 0 && (
        <div className="w-full h-10 shrink-0 border-t border-border/60 px-4 md:px-6 flex items-center gap-6 overflow-x-auto [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden scroll-smooth select-none bg-panel">
          <button
            type="button"
            onClick={() => onSelectDay?.(null)}
            className={`text-xs uppercase tracking-wider font-mono transition-colors shrink-0 cursor-pointer border-b-2 pb-0.5 ${
              selectedDay === null && activeFlightLeg === null
                ? "text-stone-900 font-bold border-stone-900"
                : "text-stone-400 font-medium hover:text-stone-700 border-transparent"
            }`}
          >
            All Days
          </button>


          {[...dayItems, null].map((item, dayIndex) => {
            // Flights sit in the bar where they happen: just before the day they come ahead of, the last ones after it.
            const flightsHere = (flightLegs ?? [])
              .map((leg, i) => ({ leg, i }))
              .filter(({ leg }) => Math.min(leg.beforeDayIndex ?? dayItems.length, dayItems.length) === dayIndex);
            const flightButtons = flightsHere.map(({ leg, i }) => {
              const isFlightActive = activeFlightLeg === i;
              return (
                <button
                  key={leg.id}
                  type="button"
                  onClick={() => onSelectFlightLeg?.(i)}
                  aria-pressed={isFlightActive}
                  className={`text-xs uppercase tracking-wider font-mono transition-colors shrink-0 cursor-pointer flex items-center gap-1.5 border-b-2 pb-0.5 ${
                    isFlightActive
                      ? "text-stone-900 font-bold border-stone-900"
                      : "text-stone-400 font-medium hover:text-stone-700 border-transparent"
                  }`}
                >
                  <Icon name="plane" size={14} />
                  {leg.label}
                </button>
              );
            });
            if (!item) return <React.Fragment key="flights-end">{flightButtons}</React.Fragment>;
            const isActive = selectedDay === item.dayNumber;
            const subtitleMatch = item.dayTitle.match(/(?:·|:|-)\s*([^·:-]+)$/);
            const destinationLabel = subtitleMatch && subtitleMatch[1]
              ? subtitleMatch[1].trim()
              : item.dayTitle.replace(/^Day\s*\d+\s*(?:·|:|-)?\s*/i, "").trim();

            return (
              <React.Fragment key={item.dayNumber}>
              {flightButtons}
              <button
                type="button"
                onClick={() => onSelectDay?.(isActive ? null : item.dayNumber)}
                className={`text-xs tracking-wide transition-colors shrink-0 cursor-pointer flex items-baseline gap-1.5 border-b-2 pb-0.5 ${
                  isActive
                    ? "text-stone-900 font-bold border-stone-900"
                    : "text-stone-400 font-medium hover:text-stone-700 border-transparent"
                }`}
              >
                <span className="font-mono text-[11px] uppercase tracking-wider">
                  DAY {item.dayNumber}
                </span>
                {destinationLabel && (
                  <span className={isActive ? "text-stone-900 font-bold" : "text-stone-500 font-normal"}>
                    {destinationLabel}
                  </span>
                )}
              </button>
              </React.Fragment>
            );
          })}
        </div>
      )}
    </header>
  );
}


