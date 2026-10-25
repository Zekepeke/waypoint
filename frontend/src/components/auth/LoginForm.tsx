"use client";

import { FirebaseError } from "firebase/app";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import GoogleSignInButton, { GOOGLE_GENERIC_ERROR, googleErrorMessage } from "@/components/auth/GoogleSignIn";
import PasswordInput from "@/components/auth/PasswordInput";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, postAuthDestination, routes } from "@/lib/routes";

const GENERIC_ERROR = "We couldn't sign you in. Please try again.";

export function messageFor(err: unknown): string {
  if (err instanceof FirebaseError) {
    switch (err.code) {
      case "auth/invalid-credential":
      case "auth/user-not-found":
      case "auth/wrong-password":
        return "Incorrect email or password.";
      case "auth/invalid-email":
        return "Enter a valid email address.";
      case "auth/too-many-requests":
        return "Too many attempts. Wait a moment and try again.";
    }
  }
  return GENERIC_ERROR;
}

interface LoginFormProps {
  onForgotPassword?: () => void;
}

export default function LoginForm({ onForgotPassword }: LoginFormProps = {}) {
  const router = useRouter();
  const { login, loginWithGoogle } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Separate from busy so the popup never drives the email form's "Signing in" state.
  const [googleBusy, setGoogleBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      router.replace(postAuthDestination());
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setBusy(false);
    }
  }

  async function onGoogle() {
    setGoogleBusy(true);
    setError(null);
    try {
      const status = await loginWithGoogle();
      if (status === "error") setError(GOOGLE_GENERIC_ERROR);
      else router.replace(status === "needsProfile" ? completeProfileDestination() : postAuthDestination());
    } catch (err) {
      setError(googleErrorMessage(err));
    } finally {
      setGoogleBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <p className="wp-body-sm auth-lede">Welcome back. Pick up where you left off.</p>
      {error && <p role="alert" className="wp-alert">{error}</p>}

      <GoogleSignInButton onClick={onGoogle} disabled={busy || googleBusy} loading={googleBusy} />

      <div className="wp-field">
        <label htmlFor="login-email" className="wp-label">Email address</label>
        <input id="login-email" type="email" autoComplete="email" autoFocus className="wp-control" placeholder="you@example.com"
          value={email} disabled={busy || googleBusy} onChange={(e) => setEmail(e.target.value)} aria-invalid={error ? true : undefined} />
      </div>

      <div className="wp-field">
        <div className="auth-label-row">
          <label htmlFor="login-password" className="wp-label">Password</label>
          <button
            type="button"
            className="auth-link auth-forgot-link"
            onClick={() => {
              if (onForgotPassword) onForgotPassword();
              else router.push(routes.forgotPassword);
            }}
          >
            Forgot password?
          </button>
        </div>
        <PasswordInput id="login-password" autoComplete="current-password" className="wp-control"
          value={password} disabled={busy || googleBusy} onChange={(e) => setPassword(e.target.value)} aria-invalid={error ? true : undefined} />
      </div>

      <button type="submit" disabled={busy || googleBusy} className="wp-button wp-button--primary wp-button--lg auth-submit">
        {busy ? <><span className="wp-spinner" aria-hidden="true" />Signing in</> : "Sign in"}
      </button>
    </form>
  );
}
