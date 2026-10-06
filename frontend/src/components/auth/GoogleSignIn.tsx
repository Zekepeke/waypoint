"use client";

import { FirebaseError } from "firebase/app";

import GoogleLogo from "@/components/auth/GoogleLogo";

export const GOOGLE_GENERIC_ERROR = "We couldn't sign you in with Google. Please try again.";

export function googleErrorMessage(err: unknown): string {
  if (err instanceof FirebaseError) {
    switch (err.code) {
      case "auth/popup-closed-by-user":
      case "auth/cancelled-popup-request":
        return "Sign-in canceled.";
      case "auth/popup-blocked":
        return "Your browser blocked the sign-in popup. Allow popups for this site and try again.";
    }
  }
  return GOOGLE_GENERIC_ERROR;
}

export default function GoogleSignInButton({ onClick, disabled, loading }: { onClick: () => void; disabled?: boolean; loading?: boolean }) {
  return (
    <>
      <button type="button" onClick={onClick} disabled={disabled} className="wp-button wp-button--google wp-button--lg auth-submit">
        {loading ? <span className="wp-spinner" aria-hidden="true" /> : <GoogleLogo />}
        {loading ? "Waiting for Google" : "Continue with Google"}
      </button>
      <p className="auth-or" aria-hidden="true"><span>or</span></p>
    </>
  );
}
