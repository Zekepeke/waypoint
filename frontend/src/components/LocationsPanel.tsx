"use client";

import React, { useEffect, useState } from "react";
import type { MemberLocation } from "@/lib/api";
import {
  SELF_COLOR,
  formatAccuracy,
  formatAgo,
  isStale,
  memberColor,
  memberInitial,
} from "@/lib/memberDisplay";

export interface LocationsPanelProps {
  /** Your live position while sharing; null when you aren't sharing or the browser has no fix. */
  self: { lat: number; lng: number; accuracy: number } | null;
  /** Other members' last shared positions. */
  members: MemberLocation[];
  /** Center the map on someone: `userId` null is you. */
  onFocus: (userId: string | null) => void;
}

/** Everyone sharing their location in this trip (stories 38-39), you first. Clicking a row centers the map
 * on them. */
export default function LocationsPanel({ self, members, onFocus }: LocationsPanelProps) {
  const [open, setOpen] = useState(true);
  // "Updated 3 min ago" has to keep counting between polls (a member who stopped sending stays put).
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const count = (self ? 1 : 0) + members.length;
  if (count === 0) return null;

  return (
    <div className="w-60 max-w-[calc(100vw-2rem)] rounded-xl border border-border bg-panel/95 backdrop-blur-md shadow-md overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="w-full flex items-center justify-between gap-2 px-3.5 py-2 text-left cursor-pointer bg-transparent border-0"
      >
        <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
            strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
            <circle cx="12" cy="10" r="3" />
          </svg>
          Locations
          <span className="rounded-full bg-surface px-1.5 text-[10px] font-bold text-muted">{count}</span>
        </span>
        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8"
          className={`text-muted transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true">
          <path d="m4 6 4 4 4-4" />
        </svg>
      </button>

      {open && (
        <ul className="border-t border-border max-h-64 overflow-y-auto py-1">
          {self && (
            <Row
              color={SELF_COLOR}
              initial="•"
              name="You"
              detail={`Live · ${formatAccuracy(self.accuracy)}`}
              onClick={() => onFocus(null)}
            />
          )}
          {members.map((m) => {
            const name = m.username || "Trip member";
            return (
              <Row
                key={m.userId}
                color={memberColor(m.userId)}
                initial={memberInitial(name)}
                name={name}
                detail={`Updated ${formatAgo(m.updatedAt, now)}`}
                faded={isStale(m.updatedAt, now)}
                onClick={() => onFocus(m.userId)}
              />
            );
          })}
        </ul>
      )}
    </div>
  );
}

function Row({
  color,
  initial,
  name,
  detail,
  faded = false,
  onClick,
}: {
  color: string;
  initial: string;
  name: string;
  detail: string;
  faded?: boolean;
  onClick: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        title={`Center the map on ${name === "You" ? "your location" : name}`}
        className="w-full flex items-center gap-2.5 px-3 py-1.5 text-left cursor-pointer bg-transparent border-0 hover:bg-surface transition-colors"
      >
        <span
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-2 border-white text-[11px] font-bold text-white shadow-sm ${faded ? "opacity-55" : ""}`}
          style={{ background: color }}
          aria-hidden="true"
        >
          {initial}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-xs font-medium text-ink">{name}</span>
          <span className="block truncate text-[11px] text-muted">{detail}</span>
        </span>
      </button>
    </li>
  );
}
