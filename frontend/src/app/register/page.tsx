"use client";

import { FirebaseError } from "firebase/app";
import { createUserWithEmailAndPassword, signOut, type User } from "firebase/auth";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { ApiError, createProfile, isUsernameAvailable } from "@/lib/api";
import { auth } from "@/lib/firebase";
import { normalizeUsername, USERNAME_HELP, USERNAME_PATTERN } from "@/lib/username";

type Field = "email" | "username" | "password" | "confirm";
type Errors = Partial<Record<Field | "form", string>>;

const MIN_PASSWORD_LENGTH = 6;
const GENERIC_ERROR = "We couldn't create your account. Please try again.";

const inputClass =
  "w-full rounded-lg border border-black/20 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/30 disabled:opacity-60 aria-[invalid=true]:border-red-600 dark:border-white/25";

export default function RegisterPage() {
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
      router.replace("/trips");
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
        return router.replace("/trips");
      }
    }

    // Server failure or anything unexpected: leave no partial account behind.
    await discardPendingUser();
    setErrors({ form: GENERIC_ERROR });
  }

  const fieldProps = (field: Field) => ({
    "aria-invalid": errors[field] ? true : undefined,
    "aria-describedby": errors[field] ? `${field}-error` : undefined,
  });

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4 py-12">
      <h1 className="text-2xl font-semibold">Create your Waypoint account</h1>
      <p className="mt-1 text-sm opacity-70">Plan your next trip in minutes.</p>

      <form onSubmit={onSubmit} noValidate className="mt-8 space-y-5">
        {errors.form && (
          <p role="alert" className="rounded-lg border border-red-600/40 bg-red-600/10 px-3 py-2 text-sm text-red-700 dark:text-red-400">
            {errors.form}
          </p>
        )}

        {awaitingUsername && (
          <p role="status" className="rounded-lg border border-blue-600/40 bg-blue-600/10 px-3 py-2 text-sm">
            Your email and password are set. Choose a different username to finish.{" "}
            <button type="button" onClick={discardPendingUser} className="underline">
              Use a different email
            </button>
          </p>
        )}

        <div>
          <label htmlFor="email" className="mb-1 block text-sm font-medium">Email</label>
          <input id="email" type="email" autoComplete="email" value={email} disabled={awaitingUsername || busy}
            onChange={(e) => setEmail(e.target.value)} className={inputClass} {...fieldProps("email")} />
          {errors.email && <p id="email-error" role="alert" className="mt-1 text-sm text-red-700 dark:text-red-400">{errors.email}</p>}
        </div>

        <div>
          <label htmlFor="username" className="mb-1 block text-sm font-medium">Username</label>
          <input id="username" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false}
            value={username} disabled={busy} onChange={(e) => setUsername(e.target.value)}
            className={inputClass} aria-describedby={errors.username ? "username-error" : "username-help"}
            aria-invalid={errors.username ? true : undefined} />
          {errors.username ? (
            <p id="username-error" role="alert" className="mt-1 text-sm text-red-700 dark:text-red-400">{errors.username}</p>
          ) : (
            <p id="username-help" className="mt-1 text-xs opacity-60">{USERNAME_HELP}</p>
          )}
        </div>

        <div>
          <label htmlFor="password" className="mb-1 block text-sm font-medium">Password</label>
          <input id="password" type="password" autoComplete="new-password" value={password} disabled={awaitingUsername || busy}
            onChange={(e) => setPassword(e.target.value)} className={inputClass} {...fieldProps("password")} />
          {errors.password && <p id="password-error" role="alert" className="mt-1 text-sm text-red-700 dark:text-red-400">{errors.password}</p>}
        </div>

        <div>
          <label htmlFor="confirm" className="mb-1 block text-sm font-medium">Confirm password</label>
          <input id="confirm" type="password" autoComplete="new-password" value={confirm} disabled={awaitingUsername || busy}
            onChange={(e) => setConfirm(e.target.value)} className={inputClass} {...fieldProps("confirm")} />
          {errors.confirm && <p id="confirm-error" role="alert" className="mt-1 text-sm text-red-700 dark:text-red-400">{errors.confirm}</p>}
        </div>

        <button type="submit" disabled={busy}
          className="w-full rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60">
          {busy ? "Creating account..." : awaitingUsername ? "Save username" : "Create account"}
        </button>
      </form>
    </main>
  );
}
