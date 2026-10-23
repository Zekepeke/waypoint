"use client";

import { useCallback, useEffect, useRef, useState } from "react";

// Live location sharing with the trip's members (stories 38-39). This hook only owns the browser side:
// asking for permission and watching the position while sharing is on. Sending it to the backend is the
// caller's job, through onPosition.

export type LocationSharingStatus =
  | "off"
  | "requesting" // waiting on the browser's permission prompt or first fix
  | "sharing"
  | "denied" // the user blocked location for this site
  | "unavailable" // permission granted but no fix (no GPS/Wi-Fi signal, timeout)
  | "unsupported"; // no Geolocation API, or not a secure context

export type SharedPosition = {
  lat: number;
  lng: number;
  /** Accuracy radius in meters. */
  accuracy: number;
  /** When the browser took the fix (ms since epoch). */
  timestamp: number;
};

type Options = {
  /** Called with a new fix while sharing: the first one right away, then at most once per minIntervalMs. */
  onPosition?: (position: SharedPosition) => void;
  /** Called only when the user turns sharing off. Every other way watching ends (location blocked or
   * unavailable, the planner closing) keeps sharing on, so members still see the last position and when it
   * was taken. */
  onTurnOff?: () => void;
  minIntervalMs?: number;
};

const WATCH_OPTIONS: PositionOptions = { enableHighAccuracy: true, maximumAge: 15_000, timeout: 20_000 };

function geolocationSupported(): boolean {
  return typeof window !== "undefined" && window.isSecureContext && "geolocation" in navigator;
}

export function useLocationSharing({ onPosition, onTurnOff, minIntervalMs = 0 }: Options = {}) {
  // `enabled` is the user's choice (stored with the trip); `status` is whether the browser is delivering fixes.
  const [enabled, setEnabled] = useState(false);
  const [status, setStatus] = useState<LocationSharingStatus>("off");
  const [position, setPosition] = useState<SharedPosition | null>(null);
  // Latest callbacks, so the watch doesn't restart when the caller passes new functions.
  const onPositionRef = useRef(onPosition);
  const onTurnOffRef = useRef(onTurnOff);
  useEffect(() => {
    onPositionRef.current = onPosition;
    onTurnOffRef.current = onTurnOff;
  });

  // The browser watch lives in an effect, not in turnOn: it is cleared whenever the effect is (the planner
  // closing, or React Strict Mode's remount in dev) and started again whenever it re-runs, so it can't be
  // left cleared with the status stuck on "requesting".
  const watching = enabled && (status === "requesting" || status === "sharing");
  useEffect(() => {
    if (!watching) return;
    let lastSentAt = 0;
    const watchId = navigator.geolocation.watchPosition(
      (pos) => {
        const next: SharedPosition = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy: pos.coords.accuracy,
          timestamp: pos.timestamp,
        };
        setPosition(next);
        setStatus("sharing");
        const now = Date.now();
        if (now - lastSentAt >= minIntervalMs) {
          lastSentAt = now;
          onPositionRef.current?.(next);
        }
      },
      (err) => {
        // A timeout keeps the watch going (the next fix recovers). The rest stop watching but leave sharing
        // on: the last position stays up until the user turns it off.
        if (err.code === err.TIMEOUT) return;
        setPosition(null);
        setStatus(err.code === err.PERMISSION_DENIED ? "denied" : "unavailable");
      },
      WATCH_OPTIONS,
    );
    // Closing the planner only stops watching; sharing stays on, so the last position stays up.
    return () => navigator.geolocation.clearWatch(watchId);
  }, [watching, minIntervalMs]);

  const turnOn = useCallback(() => {
    setEnabled(true);
    setStatus(geolocationSupported() ? "requesting" : "unsupported");
  }, []);

  const stop = useCallback(() => {
    setEnabled(false);
    setStatus("off");
    setPosition(null);
  }, []);

  /** The user turned sharing off: the only path that calls onTurnOff. */
  const turnOff = useCallback(() => {
    stop();
    onTurnOffRef.current?.();
  }, [stop]);

  /** Stop without onTurnOff, e.g. when the backend says the user can't share here (no longer a member). */
  const reset = stop;

  const toggle = useCallback(() => {
    if (enabled) turnOff();
    else turnOn();
  }, [enabled, turnOn, turnOff]);

  return { enabled, status, position, turnOn, turnOff, reset, toggle };
}
