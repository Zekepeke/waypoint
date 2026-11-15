import { FirebaseError } from "firebase/app";
import {
  browserPopupRedirectResolver,
  EmailAuthProvider,
  GoogleAuthProvider,
  reauthenticateWithCredential,
  reauthenticateWithPopup,
  type User as FirebaseUser,
} from "firebase/auth";

import { googleErrorMessage } from "@/components/auth/GoogleSignIn";
import { messageFor as passwordErrorMessage } from "@/components/auth/LoginForm";

export type ReauthMethod = "google" | "password";

/**
 * Which ways the signed-in user can prove themselves, read from Firebase's live provider list. The Firestore
 * authProvider field can be stale (Firebase drops an unverified password provider when the same email signs in
 * with Google), so it must not decide this. Google comes first because it is the default when both are linked.
 */
export function reauthMethods(user: FirebaseUser): ReauthMethod[] {
  const ids = user.providerData.map((p) => p.providerId);
  const methods: ReauthMethod[] = [];
  if (ids.includes("google.com")) methods.push("google");
  if (ids.includes("password")) methods.push("password");
  return methods.length > 0 ? methods : ["password"];
}

/**
 * Proves the signed-in user is still them, then forces a fresh ID token so the backend sees the new
 * auth_time (a cached token still carries the old one).
 */
export async function reauthenticate(user: FirebaseUser, method: ReauthMethod, password?: string): Promise<void> {
  if (method === "google") {
    // The resolver is passed here, not set on auth at startup (see createAuth in lib/firebase).
    await reauthenticateWithPopup(user, new GoogleAuthProvider(), browserPopupRedirectResolver);
  } else {
    if (!user.email || !password) throw new FirebaseError("auth/invalid-credential", "Password required.");
    await reauthenticateWithCredential(user, EmailAuthProvider.credential(user.email, password));
  }
  await user.getIdToken(true);
}

/** Cancelled/blocked popups read like the login screen; a wrong password gets re-auth wording, not "Incorrect email or password." */
export function reauthErrorMessage(err: unknown, method: ReauthMethod): string {
  if (method === "google") return googleErrorMessage(err);
  if (err instanceof FirebaseError) {
    switch (err.code) {
      case "auth/invalid-credential":
      case "auth/wrong-password":
        return "That password isn't right";
    }
  }
  return passwordErrorMessage(err);
}
