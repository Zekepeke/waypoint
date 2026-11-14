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
