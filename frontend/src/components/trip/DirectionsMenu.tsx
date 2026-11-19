"use client";

import { useEffect, useRef, useState } from "react";

import type { TripLocation } from "@/components/planning/types";
import { getNormalizedCoords } from "@/lib/mapCache";

/** The maps apps and sites a place's directions can open in: each opens its app on a phone, its website elsewhere. */
export function directionApps(loc: Pick<TripLocation, "name"> & Parameters<typeof getNormalizedCoords>[0]):
  { name: string; href: string }[] {
  const at = getNormalizedCoords(loc);
  if (!at) return [];
  const ll = `${at.lat.toFixed(6)},${at.lng.toFixed(6)}`;
  const name = encodeURIComponent(loc.name);
  return [
    { name: "Google Maps", href: `https://www.google.com/maps/dir/?api=1&destination=${ll}` },
    { name: "Apple Maps", href: `https://maps.apple.com/?daddr=${ll}&q=${name}` },
    { name: "Waze", href: `https://waze.com/ul?ll=${ll}&navigate=yes` },
    { name: "OpenStreetMap", href: `https://www.openstreetmap.org/directions?to=${at.lat.toFixed(6)}%2C${at.lng.toFixed(6)}` },
  ];
}

/**
 * Directions to a place, in the maps app or site the traveler picks. A small menu under the button; Escape or a
 * click elsewhere closes it. Nothing at all for a place without a location.
 */
export default function DirectionsMenu({ place, label = "Directions", className = "" }: {
  place: Pick<TripLocation, "name"> & Parameters<typeof getNormalizedCoords>[0];
  label?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  const apps = directionApps(place);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (apps.length === 0) return null;
  return (
    <span ref={box} className={`wp-directions ${className}`} onClick={(e) => e.stopPropagation()}>
      <button type="button" className="wp-companion-go" aria-haspopup="menu" aria-expanded={open}
        aria-label={`${label} to ${place.name}`} onClick={() => setOpen((o) => !o)}>
        {label}
        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
      </button>
      {open && (
        <span className="wp-directions-menu" role="menu" aria-label={`Open directions to ${place.name} in`}>
          {apps.map((app) => (
            <a key={app.name} role="menuitem" href={app.href} target="_blank" rel="noopener noreferrer"
              className="wp-directions-item" onClick={() => setOpen(false)}>
              {app.name}
            </a>
          ))}
        </span>
      )}
    </span>
  );
}

/** A small mark for each maps app, so its button can be told apart at a glance (a sketch of each, not its logo). */
function AppIcon({ app }: { app: string }) {
  const box = { width: 16, height: 16, viewBox: "0 0 24 24", "aria-hidden": true } as const;
  switch (app) {
    case "Google Maps":
      return (
        <svg {...box}>
          <path d="M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7z" fill="#ea4335" />
          <circle cx="12" cy="9" r="2.6" fill="#fff" />
        </svg>
      );
    case "Apple Maps":
      return (
        <svg {...box}>
          <rect x="2" y="2" width="20" height="20" rx="5.5" fill="#0a84ff" />
          <path d="M16.8 7.2 7.5 11.3l4 1.2 1.2 4z" fill="#fff" />
        </svg>
      );
    case "Waze":
      return (
        <svg {...box}>
          <path d="M12 3c5 0 9 3.4 9 7.7 0 3-2 5.3-4.6 6.5.2 1.6-.9 2.8-2.3 2.8-1.1 0-2-.7-2.3-1.7H9.6A2.4 2.4 0 0 1 5 18c-1.7-1.3-2-3.3-2-5.3C3 7 7 3 12 3z" fill="#33ccff" />
          <circle cx="9.5" cy="10" r="1.1" fill="#16323d" />
          <circle cx="14.5" cy="10" r="1.1" fill="#16323d" />
          <path d="M9.3 13c1.6 1.4 3.8 1.4 5.4 0" stroke="#16323d" strokeWidth="1.3" fill="none" strokeLinecap="round" />
        </svg>
      );
    default:
      return (
        <svg {...box}>
          <path d="M3 6.5 8.5 4l7 2.5L21 4v13.5L15.5 20l-7-2.5L3 20z" fill="#7ebc6f" />
          <path d="M8.5 4v13.5M15.5 6.5V20" stroke="#fff" strokeWidth="1.4" />
        </svg>
      );
  }
}

/**
 * Directions to a place as a row of buttons, one per maps app (with its mark), for a picked pin's card where there's
 * room to show them all. Nothing at all for a place without a location.
 */
export function DirectionsButtons({ place }: {
  place: Pick<TripLocation, "name"> & Parameters<typeof getNormalizedCoords>[0];
}) {
  const apps = directionApps(place);
  if (apps.length === 0) return null;
  return (
    <div className="wp-directions-apps" role="group" aria-label={`Directions to ${place.name}`}
      onClick={(e) => e.stopPropagation()}>
      {apps.map((app) => (
        <a key={app.name} href={app.href} target="_blank" rel="noopener noreferrer" className="wp-directions-app"
          aria-label={`Directions in ${app.name}`}>
          <AppIcon app={app.name} />
          {app.name}
        </a>
      ))}
    </div>
  );
}
