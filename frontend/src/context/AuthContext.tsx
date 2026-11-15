"use client";

import {
  createUserWithEmailAndPassword,
  GoogleAuthProvider,
  onIdTokenChanged,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  browserPopupRedirectResolver,
  signInWithPopup,
  signOut,
  type ActionCodeSettings,
  type User as FirebaseUser,
} from "firebase/auth";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { getMe, type User } from "@/lib/api";
import { clearCachedProfile, readCachedProfile, saveCachedProfile } from "@/lib/authHint";
import { clearCachedTripLists } from "@/lib/myTripsCache";
import { auth } from "@/lib/firebase";

interface AuthState {
  firebaseUser: FirebaseUser | null;
  profile: User | null;
  /**
   * True until both the Firebase auth state and the profile fetch have settled. A returning user whose profile this
   * browser saved (lib/authHint) settles as soon as Firebase reports them; the profile then refreshes in the background.
   */
  loading: boolean;
  /** Signed in to Firebase, but no profile doc exists yet. */
  needsProfile: boolean;
  /**
   * False while `profile` is this browser's saved copy and the backend hasn't confirmed it yet. Fine for showing
   * who's signed in; code that copies the profile into a form (the profile editor, Create Trip's auto-fill) waits
   * for true, so a copy saved before a change made on another device never seeds it.
   */
  profileConfirmed: boolean;
}

/** Outcome of a profile fetch: "error" means the backend could not say either way. */
export type ProfileStatus = "ready" | "needsProfile" | "error";

export type { ActionCodeSettings };

interface AuthContextValue extends AuthState {
  getIdToken: () => Promise<string | null>;
  login: (email: string, password: string) => Promise<void>;
  /** Google popup sign-in. Resolves once the profile lookup settles, so callers can route on it. */
  loginWithGoogle: () => Promise<ProfileStatus>;
  /** Creates only the Firebase Auth account. The profile comes from createProfile() + refreshProfile(). */
  createAccount: (email: string, password: string) => Promise<void>;
  /** Deletes the signed-in Firebase account (best effort: signs out if deletion fails). */
  discardAccount: () => Promise<void>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  /** Sends a password reset email using Firebase Auth sendPasswordResetEmail. */
  sendPasswordReset: (email: string, actionCodeSettings?: ActionCodeSettings) => Promise<void>;
  sendPasswordResetEmail: (email: string, actionCodeSettings?: ActionCodeSettings) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const INITIAL_STATE: AuthState = {
  firebaseUser: null,
  profile: null,
  loading: true,
  needsProfile: false,
  profileConfirmed: false,
};
const SIGNED_OUT: AuthState = { firebaseUser: null, profile: null, loading: false, needsProfile: false, profileConfirmed: true };

/** Same contents (the saved copy confirmed): keep the object already shown, so nothing re-renders for it. */
function sameProfile(a: User | null, b: User | null): boolean {
  return a === b || (a !== null && b !== null && JSON.stringify(a) === JSON.stringify(b));
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(INITIAL_STATE);
  // Only the most recent profile fetch may write state, so a slow response never overwrites a newer one.
  const latestFetch = useRef(0);
  const profileUid = useRef<string | null>(null);

  const loadProfile = useCallback(async (user: FirebaseUser): Promise<ProfileStatus> => {
    const fetchId = ++latestFetch.current;
    let profile: User | null = null;
    try {
      profile = await getMe();
    } catch {
      // Backend unreachable or erroring: treat as "no profile loaded", not as "needs a profile". A profile already
      // shown from this browser's copy stays, since the backend couldn't say it changed.
      if (fetchId === latestFetch.current) {
        setState((prev) =>
          prev.profile && prev.firebaseUser?.uid === user.uid
            ? { ...prev, firebaseUser: user, loading: false }
            : { firebaseUser: user, profile: null, loading: false, needsProfile: false, profileConfirmed: true },
        );
      }
      return "error";
    }
    if (fetchId === latestFetch.current) {
      if (profile) saveCachedProfile(user.uid, profile);
      else clearCachedProfile();
      setState((prev) => ({
        firebaseUser: user,
        profile: prev.firebaseUser?.uid === user.uid && sameProfile(prev.profile, profile) ? prev.profile : profile,
        loading: false,
        needsProfile: profile === null,
        profileConfirmed: true,
      }));
    }
    return profile === null ? "needsProfile" : "ready";
  }, []);

  useEffect(() => {
    const unsubscribe = onIdTokenChanged(auth, (user) => {
      if (!user) {
        latestFetch.current++;
        profileUid.current = null;
        clearCachedProfile();
        clearCachedTripLists();
        setState(SIGNED_OUT);
        return;
      }
      // This also fires on hourly token refreshes: keep the user fresh but don't refetch the profile.
      if (profileUid.current === user.uid) {
        setState((prev) => ({ ...prev, firebaseUser: user }));
        return;
      }
      profileUid.current = user.uid;
      // The same user as last time: show their saved profile now, and refresh it without holding the page.
      const cached = readCachedProfile(user.uid);
      if (cached) {
        setState({ firebaseUser: user, profile: cached, loading: false, needsProfile: false, profileConfirmed: false });
      } else {
        setState((prev) => ({ ...prev, firebaseUser: user, loading: true, profileConfirmed: false }));
      }
      void loadProfile(user);
    });
    return unsubscribe;
  }, [loadProfile]);

  const getIdToken = useCallback(async () => {
    try {
      return (await auth.currentUser?.getIdToken()) ?? null;
    } catch {
      return null;
    }
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    await signInWithEmailAndPassword(auth, email, password);
  }, []);

  const loginWithGoogle = useCallback(async () => {
    // The resolver is passed here, not set on auth at startup (see createAuth in lib/firebase).
    const { user } = await signInWithPopup(auth, new GoogleAuthProvider(), browserPopupRedirectResolver);
    // The token listener also fetches the profile; loadProfile's latest-wins guard keeps the two consistent.
    profileUid.current = user.uid;
    return loadProfile(user);
  }, [loadProfile]);

  const createAccount = useCallback(async (email: string, password: string) => {
    await createUserWithEmailAndPassword(auth, email, password);
  }, []);

  const discardAccount = useCallback(async () => {
    const user = auth.currentUser;
    if (!user) return;
    try {
      await user.delete();
    } catch {
      // Best effort. An Auth user without a profile is inert and can finish signup at next login.
      await signOut(auth).catch(() => undefined);
    }
  }, []);

  const logout = useCallback(async () => {
    await signOut(auth);
    latestFetch.current++;
    profileUid.current = null;
    clearCachedProfile();
    clearCachedTripLists();
    setState(SIGNED_OUT);
  }, []);

  const refreshProfile = useCallback(async () => {
    const user = auth.currentUser;
    if (user) await loadProfile(user);
  }, [loadProfile]);

  const sendPasswordReset = useCallback(
    async (email: string, actionCodeSettings?: ActionCodeSettings) => {
      await sendPasswordResetEmail(auth, email, actionCodeSettings);
    },
    [],
  );

  const value = useMemo(
    () => ({
      ...state,
      getIdToken,
      login,
      loginWithGoogle,
      createAccount,
      discardAccount,
      logout,
      refreshProfile,
      sendPasswordReset,
      sendPasswordResetEmail: sendPasswordReset,
    }),
    [
      state,
      getIdToken,
      login,
      loginWithGoogle,
      createAccount,
      discardAccount,
      logout,
      refreshProfile,
      sendPasswordReset,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>.");
  return ctx;
}
