"use client";

import { useState, type FormEvent } from "react";
import PasswordInput from "@/components/auth/PasswordInput";
import { Button } from "@/components/ui";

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
        <Button size="lg" className="auth-submit" onClick={onBackToLogin}>Sign in</Button>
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

      <PasswordInput
        id="new-password"
        label="New password"
        hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
        autoComplete="new-password"
        autoFocus
        value={password}
        disabled={busy}
        onChange={(e) => setPassword(e.target.value)}
        aria-invalid={error ? true : undefined}
      />

      <PasswordInput
        id="confirm-new-password"
        label="Confirm new password"
        autoComplete="new-password"
        value={confirm}
        disabled={busy}
        onChange={(e) => setConfirm(e.target.value)}
        aria-invalid={error ? true : undefined}
      />

      <Button type="submit" size="lg" className="auth-submit" loading={busy}>Update password</Button>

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
