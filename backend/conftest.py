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
