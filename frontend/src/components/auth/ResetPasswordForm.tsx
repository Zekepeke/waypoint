"use client";

import { useState, type FormEvent } from "react";
import PasswordInput from "@/components/auth/PasswordInput";

const MIN_PASSWORD_LENGTH = 6;

interface ResetPasswordFormProps {
  onBackToLogin?: () => void;
}

export default function ResetPasswordForm({ onBackToLogin }: ResetPasswordFormProps) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!password) {
      setError("Enter a new password.");
      return;
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      setError(`Password must be at least ${MIN_PASSWORD_LENGTH} characters.`);
      return;
    }
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }

    setError(null);
    setBusy(true);

    // Visual simulation of resetting password
    setTimeout(() => {
      setBusy(false);
      setSubmitted(true);
    }, 600);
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
        <h2 className="auth-title">Password updated</h2>
        <p className="wp-body-sm auth-lede">
          Your password has been successfully reset. You can now sign in with your new password.
        </p>
        <button
          type="button"
          onClick={onBackToLogin}
          className="wp-button wp-button--primary wp-button--lg auth-submit"
        >
          Sign in
        </button>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <div>
        <h2 className="auth-title">Set new password</h2>
        <p className="wp-body-sm auth-lede" style={{ marginTop: "var(--space-1)" }}>
          Choose a new password for your account.
        </p>
      </div>

      {error && (
        <p role="alert" className="wp-alert">
          {error}
        </p>
      )}

      <div className="wp-field">
        <label htmlFor="new-password" className="wp-label">
          New password
        </label>
        <PasswordInput
          id="new-password"
          autoComplete="new-password"
          autoFocus
          className="wp-control"
          value={password}
          disabled={busy}
          onChange={(e) => setPassword(e.target.value)}
          aria-invalid={error ? true : undefined}
        />
        <p className="wp-helper">At least {MIN_PASSWORD_LENGTH} characters.</p>
      </div>

      <div className="wp-field">
        <label htmlFor="confirm-new-password" className="wp-label">
          Confirm new password
        </label>
        <PasswordInput
          id="confirm-new-password"
          autoComplete="new-password"
          className="wp-control"
          value={confirm}
          disabled={busy}
          onChange={(e) => setConfirm(e.target.value)}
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
            Updating password...
          </>
        ) : (
          "Update password"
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
