"""Group votes on the trip's suggested activities (Story 41).

Every vote is in one doc, trips/{id}/live/votes:

  votes: {placeId: {uid: "up"}}
  picked: {placeId: mustVisitPlaceId}   suggestions a majority voted for, and the must-visit each became; one that
                                        has since dropped below a majority is picked again by the next majority
  vetoed: {mustVisitPlaceId: true}      group picks the trip's owner took off the list: votes don't add them again
                                        (adding the place by hand lifts the veto)
  updatedAt, updatedBy

It sits under live/ so the trip's members can listen to it straight from Firestore (firestore.rules) and see each
other's votes as they're cast, the way they see live/state. Only the backend writes it. A vote is not an edit: it
doesn't bump the trip's version, so voting never makes someone's itinerary edit a stale one. (Adding a picked place
to the must-visit list is an edit, and bumps it as usual.)

Votes stay put when their voter leaves the trip; only current members' votes are counted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.repositories.trip_versions import LIVE, TRIPS

VOTES = "votes"
PICKED = "picked"
VETOED = "vetoed"

Vote = Literal["up"]  # votes for only: there is no vote against
VoteOutcome = Literal["saved", "trip_not_found", "not_a_member"]

_TRANSACTION_ATTEMPTS = 20


@dataclass
class VoteResult:
    outcome: VoteOutcome
    # After the vote: the current members who voted for the place, how many members the trip has, and the
    # must-visit place it became (None until a majority picked it).
    voters: list[str] = field(default_factory=list)
    member_count: int = 0
    picked_as: Optional[str] = None
    vetoed: bool = False  # the owner took the place it became off the list

    @property
    def has_majority(self) -> bool:
        """More than half of the trip's members voted for it."""
        return self.member_count > 0 and len(self.voters) * 2 > self.member_count


@dataclass
class VotesDoc:
    votes: dict[str, dict[str, Vote]]
    picked: dict[str, str]
    vetoed: set[str] = field(default_factory=set)  # must-visit place ids


def votes_ref(trip_ref: firestore.DocumentReference) -> firestore.DocumentReference:
    return trip_ref.collection(LIVE).document(VOTES)


def _parse(data: Optional[dict[str, Any]]) -> VotesDoc:
    stored = (data or {}).get(VOTES)
    picked = (data or {}).get(PICKED)
    vetoed = (data or {}).get(VETOED)
    return VotesDoc(
        votes={
            place_id: {uid: v for uid, v in by_uid.items() if v == "up"}  # drops anything else
            for place_id, by_uid in (stored.items() if isinstance(stored, dict) else ())
            if isinstance(by_uid, dict)
        },
        picked={k: v for k, v in picked.items() if isinstance(v, str)} if isinstance(picked, dict) else {},
        vetoed={k for k, v in vetoed.items() if v is True} if isinstance(vetoed, dict) else set(),
    )


@firestore.transactional
def _set_vote_in_transaction(
    transaction: firestore.Transaction,
    trip_ref: firestore.DocumentReference,
    uid: str,
    place_id: str,
    vote: Optional[Vote],
) -> VoteResult:
    snap = trip_ref.get(transaction=transaction)
    if not snap.exists:
        return VoteResult("trip_not_found")
    members = (snap.to_dict() or {}).get("tripMembers")
    # Checked in the transaction, so someone removed from the trip a moment ago can't still vote.
    if not isinstance(members, dict) or uid not in members:
        return VoteResult("not_a_member")
    ref = votes_ref(trip_ref)
    current = _parse(ref.get(transaction=transaction).to_dict())

    transaction.set(
        ref,
        {
            VOTES: {place_id: {uid: vote if vote is not None else firestore.DELETE_FIELD}},
            "updatedAt": datetime.now(timezone.utc),
            "updatedBy": uid,
        },
        merge=True,
    )
    voters = {u for u in current.votes.get(place_id, {}) if u != uid} | ({uid} if vote else set())
    return VoteResult(
        "saved",
        voters=sorted(u for u in voters if u in members),
        member_count=len(members),
        picked_as=current.picked.get(place_id),
        vetoed=current.picked.get(place_id) in current.vetoed,
    )


def set_vote(db: FirestoreClient, trip_id: str, uid: str, place_id: str, vote: Optional[Vote]) -> VoteResult:
    """Record uid's vote on a suggested place, replacing their earlier one; None takes their vote back. Returns the
    place's tally after the vote."""
    return _set_vote_in_transaction(
        db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
        db.collection(TRIPS).document(trip_id),
        uid,
        place_id,
        vote,
    )


def mark_picked(db: FirestoreClient, trip_id: str, place_id: str, must_visit_place_id: str) -> None:
    """Remember that a majority picked this suggestion and it's on the must-visit list as `must_visit_place_id`."""
    votes_ref(db.collection(TRIPS).document(trip_id)).set({PICKED: {place_id: must_visit_place_id}}, merge=True)


def read_in(transaction: firestore.Transaction, trip_ref: firestore.DocumentReference) -> VotesDoc:
    """The votes doc, read inside a transaction (before any of its writes)."""
    return _parse(votes_ref(trip_ref).get(transaction=transaction).to_dict())


def queue_veto_changes(
    transaction: firestore.Transaction, trip_ref: firestore.DocumentReference, current: VotesDoc,
    veto: set[str], lift: set[str],
) -> None:
    """Queue vetoes on these must-visit places (`veto`: the owner took group picks off the list) and lift them from
    those added by hand (`lift`). Writes only what changes."""
    changes: dict[str, Any] = {pid: True for pid in veto - current.vetoed}
    changes.update({pid: firestore.DELETE_FIELD for pid in (lift & current.vetoed) - veto})
    if changes:
        transaction.set(votes_ref(trip_ref), {VETOED: changes}, merge=True)


def read(db: FirestoreClient, trip_id: str) -> VotesDoc:
    """Every vote on the trip's suggestions, and which of them a majority picked."""
    snap = votes_ref(db.collection(TRIPS).document(trip_id)).get()
    return _parse(snap.to_dict() if snap.exists else None)
