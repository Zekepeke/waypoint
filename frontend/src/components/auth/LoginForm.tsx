"use client";

import { FirebaseError } from "firebase/app";
import { signInWithEmailAndPassword } from "firebase/auth";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { auth } from "@/lib/firebase";
import { routes } from "@/lib/routes";

const GENERIC_ERROR = "We couldn't sign you in. Please try again.";

function messageFor(err: unknown): string {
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

export default function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await signInWithEmailAndPassword(auth, email.trim(), password);
      router.replace(routes.myTrips);
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <p className="wp-body-sm auth-lede">Welcome back. Pick up where you left off.</p>
      {error && <p role="alert" className="wp-alert">{error}</p>}

      <div className="wp-field">
        <label htmlFor="login-email" className="wp-label">Email address</label>
        <input id="login-email" type="email" autoComplete="email" autoFocus className="wp-control" placeholder="you@example.com"
          value={email} disabled={busy} onChange={(e) => setEmail(e.target.value)} aria-invalid={error ? true : undefined} />
      </div>

      <div className="wp-field">
        <label htmlFor="login-password" className="wp-label">Password</label>
        <input id="login-password" type="password" autoComplete="current-password" className="wp-control"
          value={password} disabled={busy} onChange={(e) => setPassword(e.target.value)} aria-invalid={error ? true : undefined} />
      </div>

      <button type="submit" disabled={busy} className="wp-button wp-button--primary wp-button--lg auth-submit">
        {busy ? <><span className="wp-spinner" aria-hidden="true" />Signing in</> : "Sign in"}
      </button>
    </form>
  );
}
