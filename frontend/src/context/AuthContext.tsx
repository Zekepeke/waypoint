"use client";

import {
  createUserWithEmailAndPassword,
  GoogleAuthProvider,
  onIdTokenChanged,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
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
import { auth } from "@/lib/firebase";
import { clearSharedTripWorkspace } from "@/lib/tripPlanCache";

interface AuthState {
  firebaseUser: FirebaseUser | null;
  profile: User | null;
  /** True until both the Firebase auth state and the profile fetch have settled. */
  loading: boolean;
  /** Signed in to Firebase, but no profile doc exists yet. */
  needsProfile: boolean;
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

const INITIAL_STATE: AuthState = { firebaseUser: null, profile: null, loading: true, needsProfile: false };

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
      // Backend unreachable or erroring: treat as "no profile loaded", not as "needs a profile".
      if (fetchId === latestFetch.current) {
        setState({ firebaseUser: user, profile: null, loading: false, needsProfile: false });
      }
      return "error";
    }
    if (fetchId === latestFetch.current) {
      setState({ firebaseUser: user, profile, loading: false, needsProfile: profile === null });
    }
    return profile === null ? "needsProfile" : "ready";
  }, []);

  useEffect(() => {
    const unsubscribe = onIdTokenChanged(auth, (user) => {
      if (!user) {
        latestFetch.current++;
        profileUid.current = null;
        setState({ firebaseUser: null, profile: null, loading: false, needsProfile: false });
        return;
      }
      // This also fires on hourly token refreshes: keep the user fresh but don't refetch the profile.
      if (profileUid.current === user.uid) {
        setState((prev) => ({ ...prev, firebaseUser: user }));
        return;
      }
      profileUid.current = user.uid;
      setState((prev) => ({ ...prev, firebaseUser: user, loading: true }));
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
    const { user } = await signInWithPopup(auth, new GoogleAuthProvider());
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
    clearSharedTripWorkspace();
    setState({ firebaseUser: null, profile: null, loading: false, needsProfile: false });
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
