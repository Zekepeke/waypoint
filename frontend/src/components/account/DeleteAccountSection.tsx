"use client";

import { signOut } from "firebase/auth";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAuth } from "@/context/AuthContext";
import { deleteAccount, RecentLoginRequiredError } from "@/lib/api";
import { clearLocalAccountData } from "@/lib/accountCleanup";
import { auth } from "@/lib/firebase";
import { reauthenticate, reauthErrorMessage, reauthMethods, type ReauthMethod } from "@/lib/reauth";

export const ACCOUNT_DELETED_PARAM = "accountDeleted";

const DELETE_FAILED = "We couldn't delete your account. You are still signed in, so please try again.";
const STILL_STALE = "We couldn't confirm your sign-in. Sign out, sign back in, and try again.";

/** Danger zone at the bottom of /profile: type your username, re-authenticate, then delete everything. */
export default function DeleteAccountSection() {
  const { firebaseUser, profile } = useAuth();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [usePassword, setUsePassword] = useState(false);
  const submitting = useRef(false);

  // Escape closes the modal, but never while a deletion is in flight.
  useEffect(() => {
    if (!open || busy) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy]);

  if (!firebaseUser || !profile) return null;
  const user = firebaseUser;
  // Decided by Firebase's live providers, not profile.authProvider, which can be stale.
  const methods = reauthMethods(user);
  const hasBoth = methods.length > 1;
  const method: ReauthMethod = hasBoth ? (usePassword ? "password" : "google") : methods[0];
  const isPassword = method === "password";
  const canDelete = typed === profile.username && (!isPassword || password.length > 0) && !busy;

  function openModal() {
    setTyped("");
    setPassword("");
    setError(null);
    setUsePassword(false);
    setOpen(true);
  }

  function closeModal() {
    if (busy) return;
    setOpen(false);
    setPassword("");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!canDelete || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError(null);

    // Re-authenticate, then delete. If the backend still says the sign-in is too old, do it once more.
    let attempt = 0;
    for (;;) {
      try {
        await reauthenticate(user, method, password);
      } catch (err) {
        setError(reauthErrorMessage(err, method));
        break;
      }
      try {
        await deleteAccount();
      } catch (err) {
        if (err instanceof RecentLoginRequiredError && attempt === 0) {
          attempt++;
          continue;
        }
        setError(err instanceof RecentLoginRequiredError ? STILL_STALE : DELETE_FAILED);
        break;
      }

      // Deleted. Clear this browser's copy of the account, then end the session.
      clearLocalAccountData(user.uid);
      try {
        await signOut(auth);
      } catch {
        // The account is gone; the stale session dies on its next token refresh.
      }
      // A full navigation, not router.replace: signing out makes /profile's own guard redirect to login,
      // and a reload also drops every in-memory cache.
      window.location.replace(`/?${ACCOUNT_DELETED_PARAM}=1`);
      return;
    }

    setPassword("");
    setBusy(false);
    submitting.current = false;
  }

  return (
    <section className="bg-white rounded-3xl border border-red-200 shadow-xs p-6 sm:p-8">
      <h2 className="text-lg sm:text-xl font-serif text-red-800 font-semibold">Danger zone</h2>
      <p className="mt-2 text-sm text-stone-600">
        Permanently delete your account and everything tied to it. This cannot be undone.
      </p>
      <button
        type="button"
        onClick={openModal}
        className="mt-5 px-5 py-2.5 rounded-xl border border-red-300 text-red-700 hover:bg-red-50 text-xs sm:text-sm font-medium transition-colors"
      >
        Delete account
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/50 p-4"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) closeModal();
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-account-title"
            className="w-full max-w-md rounded-3xl bg-white p-6 sm:p-8 shadow-xl"
          >
            <h3 id="delete-account-title" className="text-lg font-serif font-semibold text-stone-900">
              Delete your account?
            </h3>
            <ul className="mt-3 list-disc pl-5 space-y-1.5 text-sm text-stone-600">
              <li>Trips that only you belong to are deleted, with all their plans.</li>
              <li>You are removed from trips you share with others.</li>
              <li>If you own a shared trip, ownership passes to another member (an editor first).</li>
              <li>Your username becomes available to others.</li>
            </ul>
            <p className="mt-3 text-sm font-medium text-red-700">This cannot be undone.</p>

            <form onSubmit={onSubmit} className="mt-5 space-y-4" noValidate>
              <div>
                <label htmlFor="delete-confirm-username" className="block text-sm text-stone-700 mb-1.5">
                  Type <span className="font-semibold">{profile.username}</span> to confirm
                </label>
                <input
                  id="delete-confirm-username"
                  type="text"
                  value={typed}
                  onChange={(e) => setTyped(e.target.value)}
                  disabled={busy}
                  autoFocus
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="w-full px-4 py-2.5 rounded-xl border border-stone-200 bg-stone-50/50 text-stone-900 text-sm focus:outline-none focus:ring-2 focus:ring-red-400 focus:border-transparent"
                />
              </div>

              {isPassword ? (
                <div>
                  <label htmlFor="delete-confirm-password" className="block text-sm text-stone-700 mb-1.5">
                    Your password
                  </label>
                  <input
                    id="delete-confirm-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    disabled={busy}
                    autoComplete="current-password"
                    className="w-full px-4 py-2.5 rounded-xl border border-stone-200 bg-stone-50/50 text-stone-900 text-sm focus:outline-none focus:ring-2 focus:ring-red-400 focus:border-transparent"
                  />
                </div>
              ) : (
                <p className="text-xs text-stone-500">You will be asked to confirm with Google.</p>
              )}

              {hasBoth && (
                <button
                  type="button"
                  onClick={() => {
                    setUsePassword(!usePassword);
                    setPassword("");
                    setError(null);
                  }}
                  disabled={busy}
                  className="text-xs text-stone-600 underline hover:text-stone-900 disabled:opacity-50"
                >
                  {usePassword ? "Use Google instead" : "Use password instead"}
                </button>
              )}

              {error && (
                <p role="alert" className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-xl px-3 py-2">
                  {error}
                </p>
              )}

              <div className="flex justify-end gap-3 pt-1">
                <button
                  type="button"
                  onClick={closeModal}
                  disabled={busy}
                  className="px-4 py-2.5 rounded-xl text-sm font-medium text-stone-700 hover:bg-stone-100 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!canDelete}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {busy && <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" aria-hidden="true" />}
                  {busy ? "Deleting..." : "Delete my account"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}
