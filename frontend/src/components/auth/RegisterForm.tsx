"use client";

import { FirebaseError } from "firebase/app";
import { createUserWithEmailAndPassword, signOut, type User } from "firebase/auth";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { ApiError, createProfile, isUsernameAvailable } from "@/lib/api";
import { auth } from "@/lib/firebase";
import { routes } from "@/lib/routes";
import { normalizeUsername, USERNAME_HELP, USERNAME_PATTERN } from "@/lib/username";

type Field = "email" | "username" | "password" | "confirm";
type Errors = Partial<Record<Field | "form", string>>;

const MIN_PASSWORD_LENGTH = 6;
const GENERIC_ERROR = "We couldn't create your account. Please try again.";

export default function RegisterForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);
  // Set once the Firebase Auth user exists but the profile is not saved yet
  // (e.g. the username was taken). A retry must reuse this user, not create another.
  const pendingUser = useRef<User | null>(null);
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
    if (!USERNAME_PATTERN.test(normalizeUsername(username))) {
      next.username = USERNAME_HELP;
    }
    return next;
  }

  async function discardPendingUser() {
    const user = pendingUser.current;
    pendingUser.current = null;
    setAwaitingUsername(false);
    if (!user) return;
    try {
      await user.delete();
    } catch {
      // Best effort. An Auth user without a profile is inert and can finish signup at next login.
      await signOut(auth).catch(() => undefined);
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    setBusy(true);
    const name = normalizeUsername(username);
    try {
      let user = pendingUser.current;
      if (!user) {
        // Advisory pre-check so a taken name never creates an Auth user.
        if (!(await isUsernameAvailable(name))) {
          setErrors({ username: "That username is taken. Choose a different username." });
          return;
        }
        const credential = await createUserWithEmailAndPassword(auth, email.trim(), password);
        user = credential.user;
        pendingUser.current = user;
        setAwaitingUsername(false);
      }

      await createProfile(name, await user.getIdToken());
      pendingUser.current = null;
      router.replace(routes.myTrips);
    } catch (err) {
      await handleError(err);
    } finally {
      setBusy(false);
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
        setAwaitingUsername(pendingUser.current !== null);
        return setErrors({ username: err.message });
      }
      // The profile already exists for this account, so registration is effectively done.
      if (err.code === "USER_ALREADY_EXISTS") {
        pendingUser.current = null;
        return router.replace(routes.myTrips);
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

      {awaitingUsername && (
        <p role="status" className="wp-alert wp-alert--info">
          Your email and password are set. Choose a different username to finish.{" "}
          <button type="button" onClick={discardPendingUser} className="auth-link">Use a different email</button>
        </p>
      )}

      <div className="wp-field">
        <label htmlFor="reg-email" className="wp-label">Email address</label>
        <input id="reg-email" type="email" autoComplete="email" autoFocus className="wp-control" placeholder="you@example.com"
          value={email} disabled={awaitingUsername || busy} onChange={(e) => setEmail(e.target.value)}
          aria-invalid={invalid("email")} aria-describedby={describedBy("email")} />
        {errors.email && <p id="email-error" role="alert" className="wp-helper wp-helper--error">{errors.email}</p>}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-username" className="wp-label">Username</label>
        <input id="reg-username" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} className="wp-control"
          value={username} disabled={busy} onChange={(e) => setUsername(e.target.value)}
          aria-invalid={invalid("username")} aria-describedby={errors.username ? "username-error" : "username-help"} />
        {errors.username ? (
          <p id="username-error" role="alert" className="wp-helper wp-helper--error">{errors.username}</p>
        ) : (
          <p id="username-help" className="wp-helper">{USERNAME_HELP}</p>
        )}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-password" className="wp-label">Password</label>
        <input id="reg-password" type="password" autoComplete="new-password" className="wp-control"
          value={password} disabled={awaitingUsername || busy} onChange={(e) => setPassword(e.target.value)}
          aria-invalid={invalid("password")} aria-describedby={describedBy("password")} />
        {errors.password && <p id="password-error" role="alert" className="wp-helper wp-helper--error">{errors.password}</p>}
      </div>

      <div className="wp-field">
        <label htmlFor="reg-confirm" className="wp-label">Confirm password</label>
        <input id="reg-confirm" type="password" autoComplete="new-password" className="wp-control"
          value={confirm} disabled={awaitingUsername || busy} onChange={(e) => setConfirm(e.target.value)}
          aria-invalid={invalid("confirm")} aria-describedby={describedBy("confirm")} />
        {errors.confirm && <p id="confirm-error" role="alert" className="wp-helper wp-helper--error">{errors.confirm}</p>}
      </div>

      <button type="submit" disabled={busy} className="wp-button wp-button--primary wp-button--lg auth-submit">
        {busy ? <><span className="wp-spinner" aria-hidden="true" />Creating account</> : awaitingUsername ? "Save username" : "Create account"}
      </button>
    </form>
  );
}
