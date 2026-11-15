import { useSyncExternalStore } from "react";

import type { User } from "@/lib/api";
import { AUTH_HINT_KEY } from "@/lib/authHintScript";

/**
 * The last signed-in user's profile, kept in this browser so a returning visitor's page doesn't wait on the network
 * to know who they are:
 * - before React loads, the inline script in the root layout reads it and sets <html data-auth="in">, so the nav's
 *   signed-in buttons are on screen at first paint (the CSS for data-auth is in styles/theme.css);
 * - once Firebase confirms the same user, AuthProvider uses the saved profile at once and refreshes it in the
 *   background, instead of holding every signed-in page until GET /user/me answers.
 *
 * Saved only for a user with a profile, and removed on sign-out, so it never claims someone is signed in for long.
 * The server stays the authority: every API call still carries the Firebase token.
 */
interface StoredHint {
  uid: string;
  profile: User;
}

const listeners = new Set<() => void>();
// Parsed once per stored string, so useSyncExternalStore sees a stable snapshot.
let lastRaw: string | null = null;
let lastParsed: StoredHint | null = null;

function readRaw(): string | null {
  try {
    return localStorage.getItem(AUTH_HINT_KEY);
  } catch {
    return null;
  }
}

function parse(raw: string | null): StoredHint | null {
  if (raw === lastRaw) return lastParsed;
  lastRaw = raw;
  lastParsed = null;
  if (raw) {
    try {
      const value = JSON.parse(raw) as Partial<StoredHint> | null;
      if (value && typeof value.uid === "string" && value.profile && typeof value.profile.username === "string") {
        lastParsed = { uid: value.uid, profile: value.profile };
      }
    } catch {
      // A corrupt entry is the same as none.
    }
  }
  return lastParsed;
}

function setAuthAttribute(signedIn: boolean): void {
  if (typeof document === "undefined") return;
  if (signedIn) document.documentElement.dataset.auth = "in";
  else delete document.documentElement.dataset.auth;
}

function notify(): void {
  listeners.forEach((listener) => listener());
}

/** The saved profile for this user, or null if the last user saved was someone else (or nobody). */
export function readCachedProfile(uid: string): User | null {
  const hint = parse(readRaw());
  return hint && hint.uid === uid ? hint.profile : null;
}

/** Remember the signed-in user's profile for the next page load. */
export function saveCachedProfile(uid: string, profile: User): void {
  try {
    localStorage.setItem(AUTH_HINT_KEY, JSON.stringify({ uid, profile } satisfies StoredHint));
  } catch {
    // Storage full or blocked: the next load just waits on the network, as before.
  }
  setAuthAttribute(true);
  notify();
}

/** Forget the saved profile (signed out, a different user, or no profile yet). */
export function clearCachedProfile(): void {
  try {
    localStorage.removeItem(AUTH_HINT_KEY);
  } catch {
    // Nothing to clear.
  }
  setAuthAttribute(false);
  notify();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/**
 * The saved profile, for showing the signed-in nav before Firebase has answered. Null on the server and during
 * hydration (so the markup matches), then the stored value.
 */
export function useCachedProfile(): User | null {
  return useSyncExternalStore(
    subscribe,
    () => parse(readRaw())?.profile ?? null,
    () => null,
  );
}
