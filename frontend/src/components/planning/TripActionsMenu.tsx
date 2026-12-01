"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import type { LocationSharingStatus } from "@/lib/useLocationSharing";

/** One entry in the trip menu: a page of the trip to go to, or something to do with it. Unset handlers are left out. */
export interface TripMenuAction {
  label: string;
  /** A short line under the label, saying what it opens. */
  hint?: string;
  onSelect?: () => void;
  href?: string | null;
}

export interface TripActionsMenuProps {
  /** The trip's other pages (calendar, packing list, budget). */
  pages: TripMenuAction[];
  /** Working on the trip (members, version history, importing a booking, regenerating). */
  actions: TripMenuAction[];
  /** Live location sharing with the trip's members (story 38), as a switch at the bottom of the menu. */
  locationSharing?: { enabled: boolean; status: LocationSharingStatus; onToggle: () => void } | null;
  /** The menu is opening (or about to: pointed at): the page can start loading where its links go. */
  onOpen?: () => void;
}

const SHARING_TEXT: Record<LocationSharingStatus, string> = {
  off: "Members see where you are while it's on",
  requesting: "Waiting for your browser's permission…",
  sharing: "Members can see where you are",
  denied: "Blocked: allow location for this site in your browser",
  unavailable: "Couldn't get your location",
  unsupported: "This browser can't share its location",
};

/**
 * The planner's "Trip tools" menu: everything that used to be a row of buttons across its header and the bottom of the
 * itinerary (calendar, packing list, budget, members, version history, import booking, regenerate, location sharing),
 * in one dropdown in the site's own style (.wp-dropdown). Closes on a pick, Escape or a click outside it.
 */
export default function TripActionsMenu({ pages, actions, locationSharing, onOpen }: TripActionsMenuProps) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
        return;
      }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const items = Array.from(rootRef.current?.querySelectorAll<HTMLElement>("[role^=menuitem]") ?? []);
      if (items.length === 0) return;
      e.preventDefault();
      const i = items.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "ArrowDown" ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
      items[next]?.focus();
    };
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  const shownPages = pages.filter((a) => a.onSelect || a.href);
  const shownActions = actions.filter((a) => a.onSelect || a.href);
  if (shownPages.length === 0 && shownActions.length === 0 && !locationSharing) return null;
  const sharing = locationSharing?.status === "sharing";

  const item = (action: TripMenuAction) => {
    const body = (
      <>
        <span className="block text-sm font-semibold text-ink">{action.label}</span>
        {action.hint && <span className="wp-meta block mt-0.5">{action.hint}</span>}
      </>
    );
    const pick = () => {
      setOpen(false);
      action.onSelect?.();
    };
    return action.href ? (
      <Link key={action.label} role="menuitem" href={action.href} className="wp-dropdown-item no-underline" onClick={pick}>
        {body}
      </Link>
    ) : (
      <button key={action.label} type="button" role="menuitem" className="wp-dropdown-item" onClick={pick}>
        {body}
      </button>
    );
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        className="wp-button wp-button--secondary wp-button--sm relative"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        onPointerEnter={onOpen}
        onFocus={onOpen}
        onClick={() => {
          if (!open) onOpen?.();
          setOpen((prev) => !prev);
        }}
      >
        Trip tools
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
          className={`transition-transform ${open ? "rotate-180" : ""}`}>
          <path d="M6 9l6 6 6-6" />
        </svg>
        {/* Sharing your location is on: say so from outside the menu too. */}
        {sharing && (
          <span className="absolute -top-0.5 -right-0.5 flex h-2.5 w-2.5" aria-hidden="true">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber opacity-60" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-amber border border-panel" />
          </span>
        )}
      </button>

      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label="Trip tools"
          className="wp-dropdown wp-dropdown-in absolute right-0 top-full mt-2 z-50 !w-72 whitespace-normal max-h-[calc(100dvh-var(--nav-height)-6rem)] overflow-y-auto overflow-x-hidden"
        >
          {shownPages.length > 0 && (
            <div role="group" aria-label="Trip pages">
              <span className="wp-label block px-3 pt-1 pb-1.5 text-muted">Trip pages</span>
              {shownPages.map(item)}
            </div>
          )}
          {shownActions.length > 0 && (
            <div role="group" aria-label="Plan" className={shownPages.length > 0 ? "mt-2 pt-2 border-t border-border" : ""}>
              <span className="wp-label block px-3 pt-1 pb-1.5 text-muted">Plan</span>
              {shownActions.map(item)}
            </div>
          )}
          {locationSharing && (
            <div className="mt-2 pt-2 border-t border-border">
              <div className="flex items-center justify-between gap-3 px-3 py-2">
                <span className="block min-w-0 flex-1">
                  <span className="block text-sm font-semibold text-ink">Share my location</span>
                  <span className="wp-meta block mt-0.5" aria-live="polite">{SHARING_TEXT[locationSharing.status]}</span>
                </span>
                <button
                  type="button"
                  role="menuitemcheckbox"
                  aria-checked={locationSharing.enabled}
                  aria-label="Share my location with trip members"
                  disabled={locationSharing.status === "unsupported" && !locationSharing.enabled}
                  onClick={locationSharing.onToggle}
                  className="wp-switch shrink-0"
                />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
