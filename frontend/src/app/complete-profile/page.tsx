"use client";

import "@/app/landing.css";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { useAuth } from "@/context/AuthContext";
import { ApiError, createProfile, isUsernameAvailable } from "@/lib/api";
import { postAuthDestination, routes } from "@/lib/routes";
import { normalizeUsername, USERNAME_HELP, USERNAME_TAKEN_MESSAGE, usernameFormatError } from "@/lib/username";

const GENERIC_ERROR = "We couldn't save your username. Please try again.";

export default function CompleteProfilePage() {
  const { firebaseUser, profile, loading, refreshProfile, logout } = useAuth();
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Signed out: back to login. Already has a profile (finished here or in another tab): move on.
  // Neither target redirects back here (AuthModal only sends profile-less users to this page), so no loop.
  useEffect(() => {
    if (loading) return;
    if (!firebaseUser) router.replace(routes.login);
    else if (profile) router.replace(postAuthDestination());
  }, [loading, firebaseUser, profile, router]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const formatError = usernameFormatError(username);
    setFieldError(formatError);
    setFormError(null);
    if (formatError) return;

    setBusy(true);
    const name = normalizeUsername(username);
    try {
      if (!(await isUsernameAvailable(name))) {
        setFieldError(USERNAME_TAKEN_MESSAGE);
        return;
      }
      await createProfile(name);
      await refreshProfile();
      router.replace(postAuthDestination());
    } catch (err) {
      if (err instanceof ApiError && (err.code === "USERNAME_TAKEN" || err.code === "INVALID_USERNAME")) {
        setFieldError(err.message);
      } else if (err instanceof ApiError && err.code === "USER_ALREADY_EXISTS") {
        // Another tab finished first: the profile exists, so just move on.
        await refreshProfile();
        router.replace(postAuthDestination());
      } else {
        setFormError(GENERIC_ERROR);
      }
    } finally {
      setBusy(false);
    }
  }

  async function useDifferentAccount() {
    await logout();
    router.replace(routes.login);
  }

  if (loading || !firebaseUser || profile) {
    return (
      <div role="status" aria-live="polite" className="wp-body-sm" style={{ padding: "4rem 1rem", textAlign: "center" }}>
        Loading...
      </div>
    );
  }

  return (
    <main style={{ display: "grid", placeItems: "center", minHeight: "calc(100vh - 4rem)", padding: "var(--space-4)" }}>
      <div className="wp-modal">
        <div className="wp-modal-body auth-body">
          <h1 className="wp-h3">Choose a username</h1>
          <form onSubmit={onSubmit} noValidate className="auth-form">
            <p className="wp-body-sm auth-lede">
              Signed in as {firebaseUser.email}.{" "}
              <button type="button" onClick={useDifferentAccount} disabled={busy} className="auth-link">Use a different account</button>
            </p>
            {formError && <p role="alert" className="wp-alert">{formError}</p>}

            <div className="wp-field">
              <label htmlFor="cp-username" className="wp-label">Username</label>
              <input id="cp-username" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus
                className="wp-control" value={username} disabled={busy} onChange={(e) => setUsername(e.target.value)}
                aria-invalid={fieldError ? true : undefined} aria-describedby={fieldError ? "cp-username-error" : "cp-username-help"} />
              {fieldError ? (
                <p id="cp-username-error" role="alert" className="wp-helper wp-helper--error">{fieldError}</p>
              ) : (
                <p id="cp-username-help" className="wp-helper">{USERNAME_HELP}</p>
              )}
            </div>

            <button type="submit" disabled={busy} className="wp-button wp-button--primary wp-button--lg auth-submit">
              {busy ? <><span className="wp-spinner" aria-hidden="true" />Saving</> : "Save username"}
            </button>
          </form>
        </div>
      </div>
    </main>
  );
}
