"use client";

import { signOut } from "firebase/auth";
import { useRef, useState, type FormEvent } from "react";

import { Button, Input, Modal } from "@/components/ui";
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
  const usernameRef = useRef<HTMLInputElement>(null);

  if (!firebaseUser || !profile) return null;
  const user = firebaseUser;
  // Decided by Firebase's live providers, not profile.authProvider, which can be stale.
  const methods = reauthMethods(user);
  const hasBoth = methods.length > 1;
  const method: ReauthMethod = hasBoth ? (usePassword ? "password" : "google") : methods[0];
  const isPassword = method === "password";
  const ready = typed === profile.username && (!isPassword || password.length > 0);
  const canDelete = ready && !busy;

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
    <section className="bg-(color:--color-surface) rounded-3xl border border-(color:--color-error) shadow-xs p-6 sm:p-8">
      <h2 className="text-lg sm:text-xl font-display text-(color:--color-error) font-semibold">Danger zone</h2>
      <p className="mt-2 text-sm text-(color:--color-text-secondary)">
        Permanently delete your account and everything tied to it. This cannot be undone.
      </p>
      <button
        type="button"
        onClick={openModal}
        className="mt-5 px-5 py-2.5 rounded-xl border border-(color:--color-error) text-(color:--color-error) hover:bg-(color:--color-error-subtle) text-xs sm:text-sm font-medium transition-colors"
      >
        Delete account
      </button>

      <Modal
        open={open}
        onClose={closeModal}
        busy={busy}
        title="Delete your account?"
        initialFocusRef={usernameRef}
        footer={
          <>
            <Button variant="secondary" onClick={closeModal} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" form="delete-account-form" variant="danger" disabled={!ready} loading={busy}>
              Delete my account
            </Button>
          </>
        }
      >
        <ul className="list-disc pl-5 space-y-1.5 text-sm text-muted">
          <li>Trips that only you belong to are deleted, with all their plans.</li>
          <li>You are removed from trips you share with others.</li>
          <li>If you own a shared trip, ownership passes to another member (an editor first).</li>
          <li>Your username becomes available to others.</li>
        </ul>
        <p className="mt-3 text-sm font-semibold text-(--color-error)">This cannot be undone.</p>

        <form id="delete-account-form" onSubmit={onSubmit} className="mt-5 space-y-4" noValidate>
          <Input
            ref={usernameRef}
            label="Confirm username"
            hint={
              <>
                Type <strong>{profile.username}</strong> to confirm.
              </>
            }
            type="text"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            disabled={busy}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
          />

          {isPassword ? (
            <Input
              label="Your password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={busy}
              autoComplete="current-password"
            />
          ) : (
            <p className="wp-helper">You will be asked to confirm with Google.</p>
          )}

          {hasBoth && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setUsePassword(!usePassword);
                setPassword("");
                setError(null);
              }}
              disabled={busy}
            >
              {usePassword ? "Use Google instead" : "Use password instead"}
            </Button>
          )}

          {error && (
            <p role="alert" className="wp-alert">
              {error}
            </p>
          )}
        </form>
      </Modal>
    </section>
  );
}
