"use client";

import { useState } from "react";

import { Button, Card } from "@/components/ui";
import { acceptInvite, ApiError, declineInvite, type Invite } from "@/lib/api";
import { refreshInvites, removeInvite, useInvites } from "@/lib/invites";

interface InviteInboxProps {
  /** An invite was accepted: the trip list should be fetched again so the new trip shows up. */
  onAccepted: () => void;
}

/** Pending trip invites, at the top of My Trips. Renders nothing when there are none. */
export default function InviteInbox({ onAccepted }: InviteInboxProps) {
  const { invites } = useInvites();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function answer(invite: Invite, action: "accept" | "decline") {
    if (busyId) return;
    setError(null);
    setBusyId(invite.id);
    try {
      await (action === "accept" ? acceptInvite(invite.id) : declineInvite(invite.id));
      removeInvite(invite.id);
      if (action === "accept") onAccepted();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : `Couldn't ${action} the invite to ${invite.tripName}. Please try again.`,
      );
    } finally {
      setBusyId(null);
      void refreshInvites(); // the badge and this list follow the server, including after a failed answer
    }
  }

  if (invites.length === 0 && !error) return null;

  return (
    <section aria-labelledby="invites-heading" style={{ marginBottom: "var(--space-8)" }}>
      <h2 id="invites-heading" className="wp-h4" style={{ marginBottom: "var(--space-3)" }}>
        Trip invites ({invites.length})
      </h2>
      {error && (
        <p className="wp-alert" role="alert" style={{ marginBottom: "var(--space-3)" }}>
          {error}
        </p>
      )}
      <ul className="flex flex-col" style={{ gap: "var(--space-3)" }}>
        {invites.map((invite) => (
          <li key={invite.id}>
            <Card padded className="flex flex-wrap items-center justify-between" style={{ gap: "var(--space-3)" }}>
              <div className="min-w-0">
                <p className="wp-h4 truncate">{invite.tripName}</p>
                <p className="wp-meta">from @{invite.fromUsername}</p>
              </div>
              <div className="flex" style={{ gap: "var(--space-2)" }}>
                <Button size="sm" loading={busyId === invite.id} onClick={() => void answer(invite, "accept")}>
                  Accept
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={busyId === invite.id}
                  onClick={() => void answer(invite, "decline")}
                >
                  Decline
                </Button>
              </div>
            </Card>
          </li>
        ))}
      </ul>
    </section>
  );
}
