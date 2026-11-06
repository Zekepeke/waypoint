"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { voteOnSuggestion, type SuggestionVote, type SuggestionVotes, type SuggestionVoteTarget } from "@/lib/api";
import { getFirestoreDb } from "@/lib/firebase";

// The group's votes on the trip's suggested activities (Story 41). The backend keeps every vote in one doc,
// trips/{id}/live/votes ({votes: {placeId: {uid: "up"}}}), which members may read (firestore.rules), so
// this listens to it and everyone's votes show up as they're cast. Votes are written only through the API.
// The caller's own vote shows at once and is replaced by the stored one when the request comes back.
// A suggestion that more than half of the members vote for goes on the must-visit list (the backend does it on the
// vote that gives it the majority) and comes off again if its votes drop below a majority; `picked` says which ones
// did. One the trip's owner took off the list is vetoed: votes don't add it again.

type VoteMap = Record<string, Record<string, SuggestionVote>>;

export interface SuggestionVotesState {
  /** Votes by place id, then by member uid; the caller's pending votes included. */
  votes: VoteMap;
  /** Suggestions a majority voted for, by place id: the must-visit place id each became. */
  picked: Record<string, string>;
  /** Suggestions the trip's owner vetoed (took their must-visit off the list), by place id. */
  vetoed: ReadonlySet<string>;
  /** False until live/votes has been read (or couldn't be). */
  loaded: boolean;
  /** Cast (or with null, take back) the caller's vote on a place, and get the backend's answer: whether it became a
   * must-visit. Rejects if the save fails. */
  cast: (place: SuggestionVoteTarget, vote: SuggestionVote | null) => Promise<SuggestionVotes | null>;
}

type Stored = { tripId: string; votes: VoteMap; picked: Record<string, string>; vetoed: ReadonlySet<string> };

const NONE: VoteMap = {};
const NOTHING_PICKED: Record<string, string> = {};
const NONE_VETOED: ReadonlySet<string> = new Set();

/** The suggestions whose must-visit (by its id in `picked`) is in the doc's vetoed map. */
function readVetoed(data: Record<string, unknown> | undefined, picked: Record<string, string>): ReadonlySet<string> {
  const vetoed = data?.vetoed;
  if (!vetoed || typeof vetoed !== "object") return NONE_VETOED;
  const ids = new Set(Object.entries(vetoed as Record<string, unknown>).filter(([, v]) => v === true).map(([k]) => k));
  return new Set(Object.keys(picked).filter((placeId) => ids.has(picked[placeId])));
}

function readPicked(data: Record<string, unknown> | undefined): Record<string, string> {
  const picked = data?.picked;
  if (!picked || typeof picked !== "object") return NOTHING_PICKED;
  return Object.fromEntries(
    Object.entries(picked as Record<string, unknown>).filter((entry): entry is [string, string] => typeof entry[1] === "string"),
  );
}

function readVotes(data: Record<string, unknown> | undefined): VoteMap {
  const stored = data?.votes;
  if (!stored || typeof stored !== "object") return NONE;
  const votes: VoteMap = {};
  for (const [placeId, byUid] of Object.entries(stored as Record<string, unknown>)) {
    if (!byUid || typeof byUid !== "object") continue;
    const kept = Object.entries(byUid as Record<string, unknown>).filter(
      (entry): entry is [string, SuggestionVote] => entry[1] === "up",
    );
    if (kept.length > 0) votes[placeId] = Object.fromEntries(kept);
  }
  return votes;
}

/** How many members voted for the place. */
export function voteCount(votes: VoteMap, placeId: string | null | undefined): number {
  if (!placeId) return 0;
  return Object.values(votes[placeId] ?? {}).filter((vote) => vote === "up").length;
}

/** The items with the most votes first. A stable sort, so items with as many votes keep their order. */
export function sortByVotes<T>(items: readonly T[], votes: VoteMap, placeIdOf: (item: T) => string | null | undefined): T[] {
  return items
    .map((item, index) => ({ item, index, count: voteCount(votes, placeIdOf(item)) }))
    .sort((a, b) => b.count - a.count || a.index - b.index)
    .map(({ item }) => item);
}

/** With `members`, only their votes count: someone who left the trip keeps no say. */
export function useSuggestionVotes(
  tripId: string | null,
  myUid: string | null,
  enabled: boolean,
  members?: readonly string[],
): SuggestionVotesState {
  // Tagged with their trip, so another trip's votes never show.
  const [stored, setStored] = useState<Stored | null>(null);
  const [pending, setPending] = useState<Record<string, SuggestionVote | null>>({});

  useEffect(() => {
    if (!tripId || !enabled) return;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    void (async () => {
      try {
        const [db, { doc, onSnapshot }] = await Promise.all([getFirestoreDb(), import("firebase/firestore")]);
        if (cancelled) return;
        unsubscribe = onSnapshot(
          doc(db, "trips", tripId, "live", "votes"),
          (snapshot) => {
            if (!cancelled) {
              const data = snapshot.data();
              const picked = readPicked(data);
              setStored({ tripId, votes: readVotes(data), picked, vetoed: readVetoed(data, picked) });
            }
          },
          () => {
            if (!cancelled) setStored((current) => current ?? { tripId, votes: NONE, picked: NOTHING_PICKED, vetoed: NONE_VETOED }); // keeps what it had
          },
        );
      } catch (err) {
        console.warn("Live suggestion votes are unavailable:", err);
        if (!cancelled) setStored({ tripId, votes: NONE, picked: NOTHING_PICKED, vetoed: NONE_VETOED });
      }
    })();
    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, [tripId, enabled]);

  const cast = useCallback(
    async (place: SuggestionVoteTarget, vote: SuggestionVote | null) => {
      if (!tripId || !myUid) return null;
      const { placeId } = place;
      setPending((current) => ({ ...current, [placeId]: vote }));
      try {
        const saved = await voteOnSuggestion(tripId, place, vote);
        // The answer's `picked` holds only picks still on the list; keep the listener's mapping for the others.
        setStored((current) => ({
          tripId,
          votes: saved.votes,
          picked: { ...(current?.tripId === tripId ? current.picked : {}), ...(saved.picked ?? {}) },
          vetoed: new Set(saved.vetoed ?? []),
        }));
        return saved;
      } finally {
        setPending((current) => {
          const rest = { ...current };
          delete rest[placeId];
          return rest;
        });
      }
    },
    [tripId, myUid],
  );

  const votes = useMemo(() => {
    const base = stored && stored.tripId === tripId ? stored.votes : NONE;
    const counted = members ? new Set(members) : null;
    const merged: VoteMap = {};
    for (const [placeId, byUid] of Object.entries(base)) {
      const kept = counted ? Object.entries(byUid).filter(([uid]) => counted.has(uid)) : Object.entries(byUid);
      if (kept.length > 0) merged[placeId] = Object.fromEntries(kept);
    }
    if (myUid) {
      for (const [placeId, vote] of Object.entries(pending)) {
        const others = { ...merged[placeId] };
        delete others[myUid];
        if (vote) others[myUid] = vote;
        if (Object.keys(others).length > 0) merged[placeId] = others;
        else delete merged[placeId];
      }
    }
    return merged;
  }, [stored, tripId, members, pending, myUid]);

  const current = stored && stored.tripId === tripId ? stored : null;
  return {
    votes,
    picked: current?.picked ?? NOTHING_PICKED,
    vetoed: current?.vetoed ?? NONE_VETOED,
    loaded: Boolean(tripId && current),
    cast,
  };
}
