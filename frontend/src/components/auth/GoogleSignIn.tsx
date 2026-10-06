"use client";

import { FirebaseError } from "firebase/app";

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

export default function GoogleSignInButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return (
    <>
      <button type="button" onClick={onClick} disabled={disabled} className="wp-button wp-button--google wp-button--lg auth-submit">
        <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
          <path fill="var(--color-google-blue)" d="M22.5 12.2c0-.8-.1-1.5-.2-2.2H12v4.2h5.9a5 5 0 0 1-2.2 3.3v2.7h3.5c2.1-1.9 3.3-4.7 3.3-8z" />
          <path fill="var(--color-google-green)" d="M12 23c3 0 5.5-1 7.3-2.7l-3.5-2.7c-1 .7-2.3 1.1-3.8 1.1-2.9 0-5.4-2-6.3-4.6H2.1v2.8A11 11 0 0 0 12 23z" />
          <path fill="var(--color-google-yellow)" d="M5.7 13.9a6.6 6.6 0 0 1 0-4.2V6.9H2.1a11 11 0 0 0 0 10z" />
          <path fill="var(--color-google-red)" d="M12 5.4c1.6 0 3.1.6 4.3 1.7l3.1-3.1A11 11 0 0 0 2.1 6.9l3.6 2.8C6.6 7.4 9.1 5.4 12 5.4z" />
        </svg>
        Continue with Google
      </button>
      <p className="auth-or" aria-hidden="true"><span>or</span></p>
    </>
  );
}
