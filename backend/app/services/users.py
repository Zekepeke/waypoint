from __future__ import annotations

from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import AuthenticatedUser
from app.errors import ProfileNotFound
from app.repositories import users as users_repo
from app.schemas.users import UserCreate, UserOut, UserUpdate


def register_user(
    db: FirestoreClient, caller: AuthenticatedUser, payload: UserCreate
) -> tuple[UserOut, bool]:
    """Create the caller's profile. Email, provider and photo come from the token, never the body."""
    return users_repo.create_user_with_username(
        db,
        uid=caller.uid,
        username=payload.username,
        email=caller.email,
        auth_provider=caller.provider,
        photo_url=caller.photo_url,
    )


def is_username_available(db: FirestoreClient, username: str) -> bool:
    return not users_repo.username_exists(db, username)


def get_profile(db: FirestoreClient, caller: AuthenticatedUser) -> UserOut:
    profile = users_repo.get_user(db, caller.uid)
    if profile is None:
        raise ProfileNotFound()
    return profile


# What Suggested for You is ranked from in a profile (services/browse.taste_of).
_RANKED_FROM = ("styles", "pacing", "excluded_styles", "excluded_locations")


def _profile_before(db: FirestoreClient, uid: str) -> Optional[UserOut]:
    """The profile as it was (usually cached), to tell whether a change reaches Suggested for You. Not had: assume
    it does (a rebuild too many, never one missed)."""
    try:
        return users_repo.get_user(db, uid)
    except Exception:
        return None


def _rebuilds_suggestions(before: Optional[UserOut], payload: UserUpdate) -> bool:
    """Whether the change reaches Suggested for You: what it's ranked from, or the username kept with it."""
    if before is None:
        return payload.preferences is not None or payload.username is not None
    if payload.username is not None and payload.username != before.username:
        return True
    if payload.preferences is None:
        return False
    if before.preferences is None:
        return True
    return any(getattr(payload.preferences, f) != getattr(before.preferences, f) for f in _RANKED_FROM)


def update_profile(
    db: FirestoreClient, caller: AuthenticatedUser, payload: UserUpdate
) -> UserOut:
    prefs_dict = (
        payload.preferences.model_dump(by_alias=True)
        if payload.preferences is not None
        else None
    )
    before = _profile_before(db, caller.uid) if (prefs_dict is not None or payload.username) else None
    updated = users_repo.update_user(
        db,
        uid=caller.uid,
        username=payload.username,
        preferences=prefs_dict,
        payment_handles=(payload.payment_handles.model_dump(by_alias=True)
                         if payload.payment_handles is not None else None),
    )
    # Suggested for You is built again (in the background) only when what it's ranked from changed, or the username
    # stored with it: not for hotel or flight choices (places to stay, airlines), which it never counts.
    if _rebuilds_suggestions(before, payload):
        from app.services import suggestions

        suggestions.mark_stale(db, [caller.uid])
    return updated
