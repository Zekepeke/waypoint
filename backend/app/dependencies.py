from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Callable, Optional

from fastapi import Depends, Path, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.errors import ExpectedVersionRequired, InvalidToken, MissingToken, ProfileIncomplete, ServiceUnavailable
from app.firebase import auth, get_db, init_app
from app.repositories import users as users_repo
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import access
from app.services.access import TripRole
from recommendation_system.schemas.common import TripId

# auto_error=False so a missing header goes through our error envelope.
_bearer = HTTPBearer(auto_error=False)

_SUPPORTED_PROVIDERS = ("password", "google.com")


@dataclass(frozen=True)
class AuthenticatedUser:
    """What the rest of the backend knows about a verified caller.

    Adapter over firebase_admin's raw claims dict: routes and tests depend on
    this, not on Firebase's claim names or exception types.
    """

    uid: str
    email: str
    provider: str
    photo_url: Optional[str]
    auth_time: int


def _verify(credentials: Optional[HTTPAuthorizationCredentials], *, check_revoked: bool) -> AuthenticatedUser:
    if credentials is None:
        raise MissingToken()
    try:
        claims = auth.verify_id_token(credentials.credentials, app=init_app(), check_revoked=check_revoked)
    except auth.CertificateFetchError as exc:
        # Could not reach Google's public certs: not the caller's fault.
        raise ServiceUnavailable() from exc
    except (
        auth.InvalidIdTokenError,  # includes expired and revoked tokens
        auth.UserDisabledError,
        auth.UserNotFoundError,  # check_revoked looks the user up: a deleted account has no record
        ValueError,
    ) as exc:
        raise InvalidToken() from exc

    provider = (claims.get("firebase") or {}).get("sign_in_provider")
    email = claims.get("email")
    if provider not in _SUPPORTED_PROVIDERS or not email:
        raise InvalidToken()

    return AuthenticatedUser(
        uid=claims["uid"],
        email=email,
        provider=provider,
        photo_url=claims.get("picture"),
        auth_time=int(claims.get("auth_time", 0)),
    )


def verify_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> AuthenticatedUser:
    """Verify the Firebase ID token in the Authorization header."""
    return _verify(credentials, check_revoked=False)


def verify_token_checked(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> AuthenticatedUser:
    """verify_token plus a revocation/existence check against Firebase Auth (one extra lookup per call).

    For POST /user only: a deleted account's ID token stays cryptographically valid for up to an hour,
    and must not be able to create a new profile."""
    return _verify(credentials, check_revoked=True)


def require_profile(
    caller: AuthenticatedUser = Depends(verify_token),
    db: FirestoreClient = Depends(get_db),
) -> UserOut:
    """Valid token AND a users/{uid} doc. Guards every route except POST /user and GET /user/me."""
    profile = users_repo.get_user(db, caller.uid)
    if profile is None:
        raise ProfileIncomplete()
    return profile


GUEST_PROFILE = UserOut(
    uid="guest",
    username="guest",
    email="guest@waypoint.local",
    auth_provider="password",
    photo_url=None,
    created_at=datetime.fromtimestamp(1_700_000_000, tz=timezone.utc),
)


def optional_profile(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: FirestoreClient = Depends(get_db),
) -> UserOut:
    """Returns the authenticated profile if a token is passed, or GUEST_PROFILE if omitted."""
    if credentials is None:
        return GUEST_PROFILE
    try:
        caller = verify_token(credentials)
        profile = users_repo.get_user(db, caller.uid)
        return profile if profile is not None else GUEST_PROFILE
    except Exception:
        return GUEST_PROFILE


def require_trip_role(
    min_role: TripRole, *, trip_id_in: str = "path"
) -> Callable[..., TripOut]:
    """Dependency factory: loads the trip once and checks the caller has at least `min_role` on it, then hands the
    trip to the route (404 trip_not_found, 403 not_a_member, 403 owner_only). See services/access.py for the roles.

    "viewer" accepts guests (optional_profile); the others need a signed-in profile. trip_id_in="query" is for
    the few routes that take ?trip_id= instead of a path parameter."""
    caller_dependency = optional_profile if min_role == "viewer" else require_profile

    def _check(db: FirestoreClient, caller: UserOut, trip_id: str) -> TripOut:
        return access.load_trip_for_role(db, caller, trip_id, min_role)

    if trip_id_in == "query":

        def from_query(
            trip_id: Annotated[TripId, Query()],
            caller: UserOut = Depends(caller_dependency),
            db: FirestoreClient = Depends(get_db),
        ) -> TripOut:
            return _check(db, caller, trip_id)

        return from_query

    def from_path(
        trip_id: Annotated[TripId, Path()],
        caller: UserOut = Depends(caller_dependency),
        db: FirestoreClient = Depends(get_db),
    ) -> TripOut:
        return _check(db, caller, trip_id)

    return from_path


def require_expected_version(
    expected_version: Annotated[Optional[int], Query(alias="expectedVersion", ge=0)] = None,
) -> int:
    """The trip version the editor saw, from ?expectedVersion=. Edits send it so a stale edit is refused (409
    trip_conflict) instead of overwriting someone else's; leaving it out is a 400."""
    if expected_version is None:
        raise ExpectedVersionRequired()
    return expected_version


def get_wikipedia_service(
    settings: Settings = Depends(get_settings),
) -> "WikipediaService":
    from app.services.wikipedia import WikipediaService
    return WikipediaService(enabled=getattr(settings, "enable_wikipedia_photos", False))


def get_places_service(
    settings: Settings = Depends(get_settings),
    wikipedia_service: "WikipediaService" = Depends(get_wikipedia_service),
) -> "PlacesService":
    from app.services.places import PlacesService
    return PlacesService(geoapify_key=settings.geoapify_api_key, mapbox_token=settings.mapbox_api_key,
                         wikipedia_service=wikipedia_service)


def get_weather_service(
    settings: Settings = Depends(get_settings),
    db: FirestoreClient = Depends(get_db),
) -> "WeatherService":
    from app.services.weather import WeatherService, dev_overrides_path
    return WeatherService(enabled=settings.enable_weather, db=db,  # db: the typical days' cache
                          overrides_path=dev_overrides_path(settings.dev_weather_overrides,
                                                            production=settings.is_production))



