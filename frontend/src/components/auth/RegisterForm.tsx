"use client";

import { FirebaseError } from "firebase/app";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { ApiError, createProfile, isUsernameAvailable } from "@/lib/api";
import GoogleSignInButton, { GOOGLE_GENERIC_ERROR, googleErrorMessage } from "@/components/auth/GoogleSignIn";
import PasswordInput from "@/components/auth/PasswordInput";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, postAuthDestination } from "@/lib/routes";
import { normalizeUsername, USERNAME_HELP, USERNAME_TAKEN_MESSAGE, usernameFormatError } from "@/lib/username";

type Field = "email" | "username" | "password" | "confirm";
type Errors = Partial<Record<Field | "form", string>>;

const MIN_PASSWORD_LENGTH = 6;
const GENERIC_ERROR = "We couldn't create your account. Please try again.";

export default function RegisterForm() {
  const router = useRouter();
  const { createAccount, discardAccount, loginWithGoogle, refreshProfile } = useAuth();
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);
  // Separate from busy so the popup never drives the email form's "Creating account" state.
  const [googleBusy, setGoogleBusy] = useState(false);
  // Set once the Firebase Auth user exists but the profile is not saved yet
  // (e.g. the username was taken). A retry must reuse this user, not create another.
  const hasPendingUser = useRef(false);
  const [awaitingUsername, setAwaitingUsername] = useState(false);

  function validate(): Errors {
    const next: Errors = {};
    if (!awaitingUsername) {
      if (password.length < MIN_PASSWORD_LENGTH) {
        next.password = `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
      } else if (password !== confirm) {
        next.confirm = "Passwords do not match.";
      }
    }
    const usernameError = usernameFormatError(username);
    if (usernameError) next.username = usernameError;
    return next;
  }

  async function discardPendingUser() {
    const pending = hasPendingUser.current;
    hasPendingUser.current = false;
    setAwaitingUsername(false);
    if (pending) await discardAccount();
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    setBusy(true);
    const name = normalizeUsername(username);
    try {
      if (!hasPendingUser.current) {
        // Advisory pre-check so a taken name never creates an Auth user.
        if (!(await isUsernameAvailable(name))) {
          setErrors({ username: USERNAME_TAKEN_MESSAGE });
          return;
        }
        await createAccount(email.trim(), password);
        hasPendingUser.current = true;
        setAwaitingUsername(false);
      }

      await createProfile(name);
      hasPendingUser.current = false;
      await refreshProfile();
      router.replace(postAuthDestination());
    } catch (err) {
      await handleError(err);
    } finally {
      setBusy(false);
    }
  }

  async function onGoogle() {
    setGoogleBusy(true);
    setErrors({});
    try {
      const status = await loginWithGoogle();
      if (status === "error") setErrors({ form: GOOGLE_GENERIC_ERROR });
      else router.replace(status === "needsProfile" ? completeProfileDestination() : postAuthDestination());
    } catch (err) {
      setErrors({ form: googleErrorMessage(err) });
    } finally {
      setGoogleBusy(false);
    }
  }

  async function handleError(err: unknown) {
    if (err instanceof FirebaseError) {
      switch (err.code) {
        case "auth/email-already-in-use":
          return setErrors({ email: "This email is already in use." });
        case "auth/invalid-email":
          return setErrors({ email: "Enter a valid email address." });
        case "auth/weak-password":
          return setErrors({
            password: `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`,
          });
        default:
          return setErrors({ form: GENERIC_ERROR });
      }
    }

    if (err instanceof ApiError) {
      // Taken (race) or invalid username: keep the Auth user and let them pick another name.
      if (err.code === "USERNAME_TAKEN" || err.code === "INVALID_USERNAME") {
        setAwaitingUsername(hasPendingUser.current);
        return setErrors({ username: err.message });
      }
      // The profile already exists for this account, so registration is effectively done.
      if (err.code === "USER_ALREADY_EXISTS") {
        hasPendingUser.current = false;
        await refreshProfile();
        return router.replace(postAuthDestination());
      }
    }

    // Server failure or anything unexpected: leave no partial account behind.
    await discardPendingUser();
    setErrors({ form: GENERIC_ERROR });
  }

  const invalid = (field: Field) => (errors[field] ? true : undefined);
  const describedBy = (field: Field) => (errors[field] ? `${field}-error` : undefined);

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <p className="wp-body-sm auth-lede">Plan your next trip in minutes.</p>

      {errors.form && <p role="alert" className="wp-alert">{errors.form}</p>}

      {!awaitingUsername && <GoogleSignInButton onClick={onGoogle} disabled={busy || googleBusy} loading={googleBusy} />}

      {awaitingUsername && (
        <p role="status" className="wp-alert wp-alert--info">
          Your email and password are set. Choose a different username to finish.{" "}
          <button type="button" onClick={discardPendingUser} className="auth-link">Use a different email</button>
        </p>
      )}

      <div className="wp-field">
        <label htmlFor="reg-email" className="wp-label">Email address</label>
        <input id="reg-email" type="email" autoComplete="email" autoFocus className="wp-control" placeholder="you@example.com"
          value={email} disabled={awaitingUsername || busy || googleBusy} onChange={(e) => setEmail(e.target.value)}
          aria-invalid={invalid("email")} aria-describedby={describedBy("email")} />
        {errors.email && <p id="email-error" role="alert" className="wp-helper wp-helper--error">{errors.email}</p>}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-username" className="wp-label">Username</label>
        <input id="reg-username" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} className="wp-control"
          value={username} disabled={busy || googleBusy} onChange={(e) => setUsername(e.target.value)}
          aria-invalid={invalid("username")} aria-describedby={errors.username ? "username-error" : "username-help"} />
        {errors.username ? (
          <p id="username-error" role="alert" className="wp-helper wp-helper--error">{errors.username}</p>
        ) : (
          <p id="username-help" className="wp-helper">{USERNAME_HELP}</p>
        )}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-password" className="wp-label">Password</label>
        <PasswordInput id="reg-password" autoComplete="new-password" className="wp-control"
          value={password} disabled={awaitingUsername || busy || googleBusy} onChange={(e) => setPassword(e.target.value)}
          aria-invalid={invalid("password")} aria-describedby={describedBy("password")} />
        {errors.password && <p id="password-error" role="alert" className="wp-helper wp-helper--error">{errors.password}</p>}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-confirm" className="wp-label">Confirm password</label>
        <PasswordInput id="reg-confirm" autoComplete="new-password" className="wp-control"
          value={confirm} disabled={awaitingUsername || busy || googleBusy} onChange={(e) => setConfirm(e.target.value)}
          aria-invalid={invalid("confirm")} aria-describedby={describedBy("confirm")} />
        {errors.confirm && <p id="confirm-error" role="alert" className="wp-helper wp-helper--error">{errors.confirm}</p>}
      </div>

      <button type="submit" disabled={busy || googleBusy} className="wp-button wp-button--primary wp-button--lg auth-submit">
        {busy ? <><span className="wp-spinner" aria-hidden="true" />Creating account</> : awaitingUsername ? "Save username" : "Create account"}
      </button>
    </form>
  );
}
