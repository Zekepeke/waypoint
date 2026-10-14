"use client";

import { FirebaseError } from "firebase/app";
import { useState, type FormEvent } from "react";

import { useAuth, type ActionCodeSettings } from "@/context/AuthContext";

interface ForgotPasswordFormProps {
  onBackToLogin?: () => void;
  defaultEmail?: string;
  actionCodeSettings?: ActionCodeSettings;
}

const GENERIC_ERROR = "We couldn't send the password reset email. Please try again.";

function messageFor(err: unknown): string {
  if (err instanceof FirebaseError) {
    switch (err.code) {
      case "auth/invalid-email":
        return "Enter a valid email address.";
      case "auth/user-not-found":
        return "No account found with this email address.";
      case "auth/too-many-requests":
        return "Too many attempts. Wait a moment and try again.";
      case "auth/network-request-failed":
        return "Network error. Check your connection and try again.";
    }
  }
  return GENERIC_ERROR;
}

export default function ForgotPasswordForm({
  onBackToLogin,
  defaultEmail = "",
  actionCodeSettings,
}: ForgotPasswordFormProps) {
  const { sendPasswordReset } = useAuth();
  const [email, setEmail] = useState(defaultEmail);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = email.trim();
    if (!trimmed) {
      setError("Enter your email address.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      setError("Enter a valid email address.");
      return;
    }

    setError(null);
    setBusy(true);

    try {
      await sendPasswordReset(trimmed, actionCodeSettings);
      setSubmitted(true);
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setBusy(false);
    }
  }

  if (submitted) {
    return (
      <div className="auth-card-success">
        <div className="auth-success-icon" aria-hidden="true">
          <svg
            width="24"
            height="24"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M20 6L9 17l-5-5" />
          </svg>
        </div>
        <h2 className="auth-title">Check your email</h2>
        <p className="wp-body-sm auth-lede">
          We sent a password reset link to <strong>{email.trim()}</strong>.
          Check your inbox and spam folders to finish resetting your password.
        </p>
        <button
          type="button"
          onClick={onBackToLogin}
          className="wp-button wp-button--primary wp-button--lg auth-submit"
        >
          Return to log in
        </button>
        <p className="auth-footer-text">
          Didn&apos;t receive an email?{" "}
          <button
            type="button"
            onClick={() => {
              setSubmitted(false);
              setError(null);
            }}
            className="auth-link"
          >
            Try again
          </button>
        </p>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <div>
        <h2 className="auth-title">Reset password</h2>
        <p className="wp-body-sm auth-lede" style={{ marginTop: "var(--space-1)" }}>
          Enter the email associated with your account and we&apos;ll send you a link to reset your password.
        </p>
      </div>

      {error && (
        <p role="alert" className="wp-alert">
          {error}
        </p>
      )}

      <div className="wp-field">
        <label htmlFor="forgot-email" className="wp-label">
          Email address
        </label>
        <input
          id="forgot-email"
          type="email"
          autoComplete="email"
          autoFocus
          className="wp-control"
          placeholder="you@example.com"
          value={email}
          disabled={busy}
          onChange={(e) => setEmail(e.target.value)}
          aria-invalid={error ? true : undefined}
        />
      </div>

      <button
        type="submit"
        disabled={busy}
        className="wp-button wp-button--primary wp-button--lg auth-submit"
      >
        {busy ? (
          <>
            <span className="wp-spinner" aria-hidden="true" />
            Sending link...
          </>
        ) : (
          "Send reset link"
        )}
      </button>

      {onBackToLogin && (
        <p className="auth-footer-text">
          Remember your password?{" "}
          <button type="button" onClick={onBackToLogin} className="auth-link">
            Log in
          </button>
        </p>
      )}
    </form>
  );
}
