import { FirebaseError } from "firebase/app";
import {
  EmailAuthProvider,
  GoogleAuthProvider,
  reauthenticateWithCredential,
  reauthenticateWithPopup,
  type User as FirebaseUser,
} from "firebase/auth";

import { googleErrorMessage } from "@/components/auth/GoogleSignIn";
import { messageFor as passwordErrorMessage } from "@/components/auth/LoginForm";
import type { AuthProvider } from "@/lib/api";

/**
 * Proves the signed-in user is still them, then forces a fresh ID token so the backend sees the new
 * auth_time (a cached token still carries the old one).
 */
export async function reauthenticate(user: FirebaseUser, provider: AuthProvider, password?: string): Promise<void> {
  if (provider === "google.com") {
    await reauthenticateWithPopup(user, new GoogleAuthProvider());
  } else {
    if (!user.email || !password) throw new FirebaseError("auth/invalid-credential", "Password required.");
    await reauthenticateWithCredential(user, EmailAuthProvider.credential(user.email, password));
  }
  await user.getIdToken(true);
}

/** Same wording as the login screens for a wrong password or a cancelled/blocked Google popup. */
export function reauthErrorMessage(err: unknown, provider: AuthProvider): string {
  return provider === "google.com" ? googleErrorMessage(err) : passwordErrorMessage(err);
}
