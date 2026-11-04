"""The system account that owns the premade trips. It is a Firestore profile only: it has no Firebase Auth account,
so nobody can hold a token for it, and it is left out of user search and refused as an invite target."""

from __future__ import annotations

SYSTEM_OWNER_UID = "waypoint-premade"
SYSTEM_OWNER_USERNAME = "waypoint"
SYSTEM_OWNER_EMAIL = "premade@waypoint.invalid"  # .invalid never resolves: no mail can reach it

# Every uid that is not a person. Checked by user search and invites.
SYSTEM_UIDS = frozenset({SYSTEM_OWNER_UID})

FEATURED = "featured"
FEATURED_DOC = "premade"
