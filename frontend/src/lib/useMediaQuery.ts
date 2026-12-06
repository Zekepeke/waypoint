"use client";

import { useCallback, useSyncExternalStore } from "react";

/** Phones: below the `sm` breakpoint (theme.css --breakpoint-sm, 40rem). */
export const PHONE_QUERY = "(max-width: 39.99rem)";

/**
 * Whether a media query matches, kept up to date as the window changes. False on the server and in the first
 * render after it, so the markup matches; it settles on the client right after.
 */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (notify: () => void) => {
      const list = window.matchMedia?.(query);
      list?.addEventListener("change", notify);
      return () => list?.removeEventListener("change", notify);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia?.(query).matches ?? false,
    () => false,
  );
}
