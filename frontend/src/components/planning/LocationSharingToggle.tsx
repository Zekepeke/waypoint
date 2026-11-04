"use client";

import React from "react";
import type { LocationSharingStatus } from "@/lib/useLocationSharing";

export interface LocationSharingToggleProps {
  /** Sharing is turned on for this trip (members see the last position sent, even while status is a problem). */
  enabled: boolean;
  status: LocationSharingStatus;
  onToggle: () => void;
}

const STATUS_TEXT: Record<LocationSharingStatus, string> = {
  off: "Location off",
  requesting: "Locating…",
  sharing: "Sharing location",
  denied: "Location blocked",
  unavailable: "Location unavailable",
  unsupported: "Location not supported",
};

const STATUS_HINT: Record<LocationSharingStatus, string> = {
  off: "Share your live location with this trip's members while the planner is open",
  requesting: "Waiting for your browser's location permission",
  sharing: "Trip members can see where you are. Turn off to stop sharing.",
  denied: "Allow location for this site in your browser settings to keep it updated",
  unavailable: "Couldn't get your location. Reopen the trip to try again",
  unsupported: "This browser can't share its location",
};

const LAST_POSITION_NOTE = " Members still see your last shared location until you turn sharing off.";

/** Header switch for live location sharing with the trip's members (story 38). */
export default function LocationSharingToggle({ enabled, status, onToggle }: LocationSharingToggleProps) {
  const on = enabled;
  const problem = status === "denied" || status === "unavailable" || status === "unsupported";
  const hint = STATUS_HINT[status] + (enabled && problem ? "." + LAST_POSITION_NOTE : "");

  return (
    <div className="flex items-center gap-2" title={hint}>
      <span
        className={`hidden lg:inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium ${
          status === "sharing" ? "text-amber" : problem ? "text-red-600" : "text-muted"
        }`}
        aria-live="polite"
      >
        {status === "sharing" && (
          <span className="relative flex h-2 w-2" aria-hidden="true">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber opacity-60" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-amber" />
          </span>
        )}
        {STATUS_TEXT[status]}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label="Share my location with trip members"
        disabled={status === "unsupported" && !enabled}
        onClick={onToggle}
        className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus-visible:ring-2 focus-visible:ring-amber/50 disabled:cursor-not-allowed disabled:opacity-50 ${
          on ? "bg-amber" : "bg-border"
        }`}
      >
        <span
          className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-xs transition duration-200 ease-in-out ${
            on ? "translate-x-4" : "translate-x-0"
          } ${status === "requesting" ? "animate-pulse" : ""}`}
        />
      </button>
    </div>
  );
}
