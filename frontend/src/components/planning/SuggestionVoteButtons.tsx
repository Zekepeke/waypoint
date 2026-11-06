"use client";

import React from "react";
import type { SuggestionVote } from "@/lib/api";

export interface SuggestionVoteButtonsProps {
  placeName: string;
  /** This place's votes, by member uid. */
  votes: Record<string, SuggestionVote> | undefined;
  myUid: string | null;
  /** Member uid -> username, to say who voted for it. */
  usernames: Record<string, string | null | undefined>;
  onVote: (vote: SuggestionVote | null) => void;
}

function names(uids: string[], usernames: SuggestionVoteButtonsProps["usernames"], myUid: string | null): string {
  return uids.map((uid) => (uid === myUid ? "you" : usernames[uid] || "a member")).join(", ");
}

/**
 * A vote for a suggested activity, with how many of the group voted for it (Story 41). Clicking it again takes the
 * vote back. Hovering says who voted for it.
 */
export default function SuggestionVoteButtons({ placeName, votes, myUid, usernames, onVote }: SuggestionVoteButtonsProps) {
  const voters = Object.entries(votes ?? {})
    .filter(([, v]) => v === "up")
    .map(([uid]) => uid);
  const voted = Boolean(myUid && votes?.[myUid] === "up");
  const who = voters.length > 0 ? ` (${names(voters, usernames, myUid)})` : "";

  return (
    <button
      type="button"
      aria-pressed={voted}
      aria-label={`${voted ? "Take back your vote for" : "Vote for"} ${placeName}`}
      title={`${voted ? "Take back your vote" : "Vote for this"}${who}`}
      onClick={(e) => {
        e.stopPropagation();
        onVote(voted ? null : "up");
      }}
      className={`flex shrink-0 items-center gap-1 rounded-lg border px-2 py-0.5 text-[11px] font-semibold cursor-pointer transition-colors ${
        voted
          ? "border-amber bg-amber text-white hover:bg-amber/85"
          : "border-amber/40 bg-amber/10 text-amber hover:bg-amber hover:text-white"
      }`}
    >
      <span>{voted ? "✓ Voted" : "Vote"}</span>
      {voters.length > 0 && (
        <span className={`rounded-full px-1 text-[10px] ${voted ? "bg-white/25" : "bg-amber/15"}`}>{voters.length}</span>
      )}
    </button>
  );
}
