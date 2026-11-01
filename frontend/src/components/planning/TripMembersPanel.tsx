"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Button, Input } from "@/components/ui";
import {
  ApiError,
  getTripMembers,
  inviteUser,
  removeMember,
  searchUsers,
  type TripMembersResponse,
  type UserSearchResult,
} from "@/lib/api";

const MIN_QUERY_LENGTH = 2;
const SEARCH_DEBOUNCE_MS = 300;

interface TripMembersPanelProps {
  tripId: string;
  currentUserId?: string;
  /** A member was removed (or you left): the trip page's own copy of its members is out of date. */
  onChanged?: () => void;
  /** The signed-in user just left the trip, so this page is no longer theirs. */
  onLeft?: () => void;
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function Person({ username, children }: { username: string | null; children?: React.ReactNode }) {
  return (
    <li
      className="flex items-center justify-between"
      style={{ gap: "var(--space-3)", padding: "var(--space-2) 0", borderBottom: "var(--border-hairline) solid var(--color-border)" }}
    >
      <span className="flex items-center min-w-0" style={{ gap: "var(--space-3)" }}>
        <span className="wp-avatar" aria-hidden="true">
          {(username ?? "?").slice(0, 1).toUpperCase()}
        </span>
        <span className="truncate" style={{ color: username ? undefined : "var(--color-text-secondary)" }}>
          {username ? `@${username}` : "Unknown user"}
        </span>
      </span>
      <span className="flex items-center shrink-0" style={{ gap: "var(--space-2)" }}>
        {children}
      </span>
    </li>
  );
}

/** Who is on a trip, who has been invited, and (for the owner) searching people to invite. */
export default function TripMembersPanel({ tripId, currentUserId, onChanged, onLeft }: TripMembersPanelProps) {
  const [data, setData] = useState<TripMembersResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyUid, setBusyUid] = useState<string | null>(null);
  const [confirmUid, setConfirmUid] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [results, setResults] = useState<UserSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const searchSeq = useRef(0);

  const load = useCallback(async () => {
    try {
      setData(await getTripMembers(tripId));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, "Couldn't load the members. Please try again."));
    }
  }, [tripId]);

  // First load when the panel opens (later refreshes call load() from the handlers).
  useEffect(() => {
    let cancelled = false;
    getTripMembers(tripId)
      .then((listing) => {
        if (!cancelled) setData(listing);
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(errorMessage(err, "Couldn't load the members. Please try again."));
      });
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  const trimmed = query.trim();
  const canSearch = trimmed.length >= MIN_QUERY_LENGTH;

  // Debounced search. A newer query makes older answers stale, whatever order they come back in.
  useEffect(() => {
    const seq = ++searchSeq.current;
    if (!canSearch) return;
    const timer = setTimeout(async () => {
      try {
        const found = await searchUsers(trimmed, tripId);
        if (seq === searchSeq.current) setResults(found);
      } catch (err) {
        if (seq === searchSeq.current) setSearchError(errorMessage(err, "Couldn't search right now. Please try again."));
      } finally {
        if (seq === searchSeq.current) setSearching(false);
      }
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [trimmed, canSearch, tripId]);

  // The spinner and the old error are reset here, in the event, not in the effect above.
  function handleQueryChange(value: string) {
    setQuery(value);
    const willSearch = value.trim().length >= MIN_QUERY_LENGTH;
    setSearching(willSearch);
    setSearchError(null);
    if (!willSearch) setResults([]);
  }

  const me = data?.members.find((m) => m.uid === currentUserId);
  const isOwner = me?.role === "owner";

  async function handleInvite(user: UserSearchResult) {
    if (busyUid) return;
    setActionError(null);
    setBusyUid(user.uid);
    try {
      await inviteUser(tripId, user.uid);
      setResults((current) => current.map((r) => (r.uid === user.uid ? { ...r, invited: true } : r)));
      await load();
    } catch (err) {
      setActionError(errorMessage(err, `Couldn't invite @${user.username}. Please try again.`));
    } finally {
      setBusyUid(null);
    }
  }

  async function handleRemove(uid: string, isSelf: boolean) {
    if (busyUid) return;
    setActionError(null);
    setBusyUid(uid);
    try {
      await removeMember(tripId, uid);
      setConfirmUid(null);
      if (isSelf) {
        onLeft?.();
        return;
      }
      await load();
      onChanged?.();
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't remove that person. Please try again."));
    } finally {
      setBusyUid(null);
    }
  }

  async function handleCancelInvite(uid: string) {
    if (busyUid) return;
    setActionError(null);
    setBusyUid(uid);
    try {
      await removeMember(tripId, uid); // for someone who isn't a member this just deletes their invite
      setResults((current) => current.map((r) => (r.uid === uid ? { ...r, invited: false } : r)));
      await load();
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't cancel that invite. Please try again."));
    } finally {
      setBusyUid(null);
    }
  }

  if (!data && !loadError) {
    return (
      <div role="status" aria-label="Loading members" className="flex flex-col" style={{ gap: "var(--space-3)" }}>
        {[0, 1, 2].map((i) => (
          <div key={i} className="wp-skeleton" style={{ height: "2.25rem" }} />
        ))}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="wp-state" role="alert">
        <p style={{ marginBottom: "var(--space-4)" }}>{loadError}</p>
        <Button variant="secondary" size="sm" onClick={() => void load()}>
          Try again
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col" style={{ gap: "var(--space-6)" }}>
      {actionError && (
        <p className="wp-alert" role="alert">
          {actionError}
        </p>
      )}

      {isOwner && (
        <section aria-label="Invite people">
          <Input
            label="Invite people"
            type="search"
            placeholder="Search by username"
            autoComplete="off"
            value={query}
            onChange={(e) => handleQueryChange(e.target.value)}
            hint={canSearch ? undefined : `Type at least ${MIN_QUERY_LENGTH} characters. Invited people join as editors.`}
            error={searchError}
          />
          {canSearch && (
            <div aria-live="polite" style={{ marginTop: "var(--space-3)" }}>
              {searching ? (
                <p className="wp-meta">Searching...</p>
              ) : !searchError && results.length === 0 ? (
                <p className="wp-meta">No users found</p>
              ) : (
                <ul>
                  {results.map((user) => (
                    <Person key={user.uid} username={user.username}>
                      {user.invited ? (
                        <Button variant="secondary" size="sm" disabled>
                          Invited
                        </Button>
                      ) : (
                        <Button size="sm" loading={busyUid === user.uid} onClick={() => void handleInvite(user)}>
                          Invite
                        </Button>
                      )}
                    </Person>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      <section aria-labelledby="members-heading">
        <h3 id="members-heading" className="wp-label" style={{ marginBottom: "var(--space-2)" }}>
          Members ({data.members.length})
        </h3>
        <ul>
          {data.members.map((member) => {
            const isSelf = member.uid === currentUserId;
            const canRemove = member.role !== "owner" && (isOwner || isSelf);
            const confirming = confirmUid === member.uid;
            return (
              <Person key={member.uid} username={member.username}>
                {isSelf && <span className="wp-meta">You</span>}
                <span className={member.role === "owner" ? "wp-tag wp-tag--solid" : "wp-tag"}>
                  {member.role === "owner" ? "Owner" : "Editor"}
                </span>
                {canRemove &&
                  (confirming ? (
                    <>
                      <Button
                        variant="danger"
                        size="sm"
                        loading={busyUid === member.uid}
                        onClick={() => void handleRemove(member.uid, isSelf)}
                      >
                        {isSelf ? "Leave" : "Remove"}
                      </Button>
                      <Button variant="secondary" size="sm" onClick={() => setConfirmUid(null)} disabled={busyUid === member.uid}>
                        Keep
                      </Button>
                    </>
                  ) : (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setConfirmUid(member.uid)}
                      aria-label={isSelf ? "Leave trip" : `Remove ${member.username ? `@${member.username}` : "member"}`}
                    >
                      {isSelf ? "Leave trip" : "Remove"}
                    </Button>
                  ))}
              </Person>
            );
          })}
        </ul>
      </section>

      {data.pendingInvites.length > 0 && (
        <section aria-labelledby="pending-heading">
          <h3 id="pending-heading" className="wp-label" style={{ marginBottom: "var(--space-2)" }}>
            Pending ({data.pendingInvites.length})
          </h3>
          <ul>
            {data.pendingInvites.map((invite) => (
              <Person key={invite.uid} username={invite.username}>
                <span className="wp-tag">Invited</span>
                {isOwner && (
                  <Button
                    variant="ghost"
                    size="sm"
                    loading={busyUid === invite.uid}
                    onClick={() => void handleCancelInvite(invite.uid)}
                    aria-label={`Cancel invite for ${invite.username ? `@${invite.username}` : "this person"}`}
                  >
                    Cancel
                  </Button>
                )}
              </Person>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
