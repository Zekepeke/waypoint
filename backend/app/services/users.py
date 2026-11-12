from __future__ import annotations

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


def update_profile(
    db: FirestoreClient, caller: AuthenticatedUser, payload: UserUpdate
) -> UserOut:
    prefs_dict = (
        payload.preferences.model_dump(by_alias=True)
        if payload.preferences is not None
        else None
    )
    updated = users_repo.update_user(
        db,
        uid=caller.uid,
        username=payload.username,
        preferences=prefs_dict,
    )
    if prefs_dict is not None or payload.username is not None:  # Suggested for You: built again in the background
        from app.services import suggestions

        suggestions.mark_stale(db, [caller.uid])
    return updated
