/**
 * Stand-in for `firebase/auth`, for testing the real AuthProvider. In a test file:
 *
 *   vi.mock("firebase/auth", () => import("@/test/firebaseAuth"));
 *
 * then call `emitUser(...)` to play the part of Firebase reporting a user (or null for signed out).
 */
import type { User as FirebaseUser } from "firebase/auth";
import { vi } from "vitest";

type Listener = (user: FirebaseUser | null) => void;

let listeners: Listener[] = [];
export const unsubscribe = vi.fn();

export function firebaseUser(uid = "uid-1"): FirebaseUser {
  return { uid, getIdToken: async () => "token" } as FirebaseUser;
}

/** Delivers an auth state change to every listener the provider registered. */
export function emitUser(user: FirebaseUser | null) {
  listeners.forEach((listener) => listener(user));
}

export const listenerCount = () => listeners.length;

export function resetFirebaseAuth() {
  listeners = [];
}

export const onIdTokenChanged = vi.fn((_auth: unknown, listener: Listener) => {
  listeners.push(listener);
  return () => {
    unsubscribe();
    listeners = listeners.filter((l) => l !== listener);
  };
});

export const signInWithEmailAndPassword = vi.fn(async () => ({}));
export const createUserWithEmailAndPassword = vi.fn(async () => ({}));
export const signInWithPopup = vi.fn(async () => ({ user: firebaseUser() }));
export const sendPasswordResetEmail = vi.fn(async () => {});
export const signOut = vi.fn(async () => {});
export class GoogleAuthProvider {}
export const browserPopupRedirectResolver = {};
