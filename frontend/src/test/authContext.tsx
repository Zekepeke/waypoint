/**
 * Stand-in for `@/context/AuthContext`, for components that call `useAuth()`. In a test file:
 *
 *   vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
 *
 * then `import { signedIn, signedOut, authLoading, auth } from "@/test/authContext"` and call one before rendering.
 * `auth` holds the action mocks (login, logout, ...), so assert on `auth.login` directly.
 * To test the real AuthProvider instead, use `@/test/firebaseAuth`.
 */
import type { User as FirebaseUser } from "firebase/auth";
import { vi } from "vitest";

import type { User } from "@/lib/api";

const profile: User = {
  userId: "uid-1",
  username: "traveler",
  email: "traveler@example.com",
  profilePictureUrl: null,
  authProvider: "password",
};

const base = {
  firebaseUser: null as FirebaseUser | null,
  profile: null as User | null,
  loading: false,
  needsProfile: false,
  profileConfirmed: true,
};

let state = { ...base };

export const auth = {
  getIdToken: vi.fn(async () => "token"),
  login: vi.fn(async () => {}),
  loginWithGoogle: vi.fn(async () => "ready" as "ready" | "needsProfile" | "error"),
  createAccount: vi.fn(async () => {}),
  discardAccount: vi.fn(async () => {}),
  logout: vi.fn(async () => {}),
  refreshProfile: vi.fn(async () => {}),
  sendPasswordReset: vi.fn(async () => {}),
  sendPasswordResetEmail: vi.fn(async () => {}),
};

/** Firebase has answered: a user with a profile. */
export function signedIn(overrides: Partial<User> = {}) {
  state = { ...base, firebaseUser: { uid: "uid-1", providerData: [], getIdToken: auth.getIdToken } as unknown as FirebaseUser,
            profile: { ...profile, ...overrides } };
}

/** Firebase has answered: nobody is signed in. */
export function signedOut() {
  state = { ...base };
}

/** Firebase has not answered yet. */
export function authLoading() {
  state = { ...base, loading: true };
}

/** Signed in to Firebase, but no profile doc yet. */
export function needsProfile() {
  state = { ...base, firebaseUser: { uid: "uid-1" } as FirebaseUser, needsProfile: true };
}

/** Signed in to Firebase, but the profile fetch failed (backend unreachable). */
export function profileFailed() {
  state = { ...base, firebaseUser: { uid: "uid-1" } as FirebaseUser };
}

export function resetAuth() {
  state = { ...base };
}

export const useAuth = () => ({ ...state, ...auth });
