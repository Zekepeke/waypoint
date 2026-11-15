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
