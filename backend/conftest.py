"""Shared by every test package: per-process caches must not carry one test's data into the next."""

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _fresh_profile_cache() -> Iterator[None]:
    # Imported here, not at module level: each package's conftest sets environment variables before app imports.
    from app.repositories.users import forget_profile

    forget_profile()
    yield
    forget_profile()


@pytest.fixture(autouse=True)
def _no_background_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """Work done after a response (app/services/background.py) is off unless a test turns it on ("inline")."""
    from app.services import background

    monkeypatch.setattr(background, "MODE", "off")


@pytest.fixture(autouse=True)
def _fresh_place_service_pacing() -> None:
    """Request pacing and the fail-fast switch are per process: each test starts with neither carried over."""
    from recommendation_system.places.geoapify import reset_geoapify_state

    reset_geoapify_state()


@pytest.fixture(autouse=True)
def _no_live_flight_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Planning a trip looks for its flight first when it has none yet (recommendation_system/api/router.py), and .env
    may hold real flight provider keys: no test searches for real. A test that wants a flight stores one on the trip,
    or patches these itself."""
    from app.routers import trips

    async def none_found(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(trips, "get_destination_flight_route", none_found)
    monkeypatch.setattr(trips, "get_multi_destination_flight_route", none_found)
