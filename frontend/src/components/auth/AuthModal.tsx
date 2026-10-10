"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import ForgotPasswordForm from "@/components/auth/ForgotPasswordForm";
import LoginForm from "@/components/auth/LoginForm";
import RegisterForm from "@/components/auth/RegisterForm";
import ResetPasswordForm from "@/components/auth/ResetPasswordForm";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, postAuthDestination, routes } from "@/lib/routes";

export type AuthMode = "login" | "register" | "forgot-password" | "reset-password";

const PATHS: Record<AuthMode, string> = {
  login: routes.login,
  register: routes.createAccount,
  "forgot-password": routes.forgotPassword,
  "reset-password": routes.resetPassword,
};

const ARIA_LABELS: Record<AuthMode, string> = {
  login: "Log in",
  register: "Create account",
  "forgot-password": "Reset password",
  "reset-password": "Set new password",
};

export default function AuthModal({ initialMode }: { initialMode: AuthMode }) {
  const router = useRouter();
  const { firebaseUser, profile, needsProfile } = useAuth();
  const [mode, setMode] = useState<AuthMode>(initialMode);

  // Already signed in with a profile: nothing to do here. Uses the same target as the forms so they never race.
  // Signed in without one goes finish signup, but only on the login tab: during email registration the
  // profile-less user is expected and RegisterForm is still creating the profile. /complete-profile never
  // redirects a signed-in user back here, so this cannot loop.
  useEffect(() => {
    if (!firebaseUser) return;
    if (profile) router.replace(postAuthDestination());
    else if (needsProfile && mode === "login") router.replace(completeProfileDestination());
  }, [firebaseUser, profile, needsProfile, mode, router]);

  function close() {
    router.push(routes.landing, { scroll: false });
  }

  function switchTo(next: AuthMode) {
    setMode(next);
    // Keep the URL shareable without remounting the page behind the modal; keep ?next= so it survives the toggle.
    window.history.replaceState(null, "", PATHS[next] + window.location.search);
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") router.push(routes.landing, { scroll: false });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [router]);

  return (
    <div
      className="wp-modal-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="wp-modal" role="dialog" aria-modal="true" aria-label={ARIA_LABELS[mode]}>
        <button type="button" className="wp-icon-button wp-modal-close" onClick={close} aria-label="Close">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
        <div className="wp-modal-body auth-body">
          {mode === "forgot-password" || mode === "reset-password" ? (
            <div className="auth-back-nav">
              <button
                type="button"
                className="auth-back-btn"
                onClick={() => switchTo("login")}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M19 12H5M12 19l-7-7 7-7" />
                </svg>
                <span>Back to log in</span>
              </button>
            </div>
          ) : (
            <div className="wp-tabs auth-tabs" role="tablist">
              <button type="button" role="tab" className="wp-tab" aria-selected={mode === "login"} onClick={() => switchTo("login")}>
                Log in
              </button>
              <button type="button" role="tab" className="wp-tab" aria-selected={mode === "register"} onClick={() => switchTo("register")}>
                Create account
              </button>
            </div>
          )}

          {mode === "login" && (
            <LoginForm
              key="login"
              onForgotPassword={() => switchTo("forgot-password")}
            />
          )}
          {mode === "register" && <RegisterForm key="register" />}
          {mode === "forgot-password" && (
            <ForgotPasswordForm
              key="forgot-password"
              onBackToLogin={() => switchTo("login")}
            />
          )}
          {mode === "reset-password" && (
            <ResetPasswordForm
              key="reset-password"
              onBackToLogin={() => switchTo("login")}
            />
          )}
        </div>
      </div>
    </div>
  );
}
