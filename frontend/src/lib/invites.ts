import { useSyncExternalStore } from "react";

import { getMyInvites, type Invite } from "@/lib/api";

// The signed-in user's pending invites, shared by the nav badge and the My Trips inbox so both show one answer.
// Fetched when the app loads and after an invite is answered; there is no polling.

interface InviteState {
  invites: Invite[];
  /** True once a fetch has answered (even with an error), so the UI can tell "none" from "not asked yet". */
  loaded: boolean;
}

const EMPTY: InviteState = { invites: [], loaded: false };

let state: InviteState = EMPTY;
const listeners = new Set<() => void>();

function set(next: InviteState) {
  state = next;
  listeners.forEach((listener) => listener());
}

/** Fetch the pending invites again. A failure keeps what was shown: the badge is a convenience, not an error. */
export async function refreshInvites(): Promise<void> {
  try {
    set({ invites: await getMyInvites(), loaded: true });
  } catch (err) {
    console.warn("Could not load invites:", err);
    set({ ...state, loaded: true });
  }
}

/** Forget everything, for sign-out or a different user. */
export function clearInvites(): void {
  if (state !== EMPTY) set(EMPTY);
}

/** Drop one invite from the list at once, before the refetch confirms it. */
export function removeInvite(inviteId: string): void {
  set({ ...state, invites: state.invites.filter((invite) => invite.id !== inviteId) });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useInvites(): InviteState {
  return useSyncExternalStore(subscribe, () => state, () => EMPTY);
}
