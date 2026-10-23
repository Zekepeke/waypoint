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
  const watchIdRef = useRef<number | null>(null);
  const lastSentAtRef = useRef(0);
  // Latest callbacks, so the watch doesn't restart when the caller passes new functions.
  const onPositionRef = useRef(onPosition);
  const onTurnOffRef = useRef(onTurnOff);
  useEffect(() => {
    onPositionRef.current = onPosition;
    onTurnOffRef.current = onTurnOff;
  });

  const clearWatch = useCallback(() => {
    if (watchIdRef.current !== null) {
      navigator.geolocation.clearWatch(watchIdRef.current);
      watchIdRef.current = null;
    }
    lastSentAtRef.current = 0;
  }, []);

  const halt = useCallback(
    (nextStatus: LocationSharingStatus) => {
      clearWatch();
      setPosition(null);
      setStatus(nextStatus);
    },
    [clearWatch],
  );

  const turnOn = useCallback(() => {
    setEnabled(true);
    if (!geolocationSupported()) {
      setStatus("unsupported");
      return;
    }
    if (watchIdRef.current !== null) return;
    setStatus("requesting");
    watchIdRef.current = navigator.geolocation.watchPosition(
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
        if (now - lastSentAtRef.current >= minIntervalMs) {
          lastSentAtRef.current = now;
          onPositionRef.current?.(next);
        }
      },
      (err) => {
        // A timeout keeps the watch going (the next fix recovers). The rest stop watching but leave sharing
        // on: the last position stays up until the user turns it off.
        if (err.code === err.TIMEOUT && watchIdRef.current !== null) return;
        halt(err.code === err.PERMISSION_DENIED ? "denied" : "unavailable");
      },
      WATCH_OPTIONS,
    );
  }, [halt, minIntervalMs]);

  /** The user turned sharing off: the only path that calls onTurnOff. */
  const turnOff = useCallback(() => {
    setEnabled(false);
    halt("off");
    onTurnOffRef.current?.();
  }, [halt]);

  /** Stop without onTurnOff, e.g. when the backend says the user can't share here (no longer a member). */
  const reset = useCallback(() => {
    setEnabled(false);
    halt("off");
  }, [halt]);

  const toggle = useCallback(() => {
    if (enabled) turnOff();
    else turnOn();
  }, [enabled, turnOn, turnOff]);

  // Stop watching when the planner closes; sharing stays on, so the last position stays up.
  useEffect(() => clearWatch, [clearWatch]);

  return { enabled, status, position, turnOn, turnOff, reset, toggle };
}
