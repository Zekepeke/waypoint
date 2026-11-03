"""Request builders shared by the tests."""

from __future__ import annotations

from typing import Any

from recommendation_system.schemas import GenerateRequest
from recommendation_system.tests.fakes.places import place_id_for


def stop(name: str) -> dict[str, str]:
    """A stop as the client sends it after picking from autocomplete."""
    return {"placeId": place_id_for(name), "name": name}


def make_request(**overrides: Any) -> GenerateRequest:
    body: dict[str, Any] = {
        "tripType": "destination",
        "startDate": "2026-11-02",  # a Monday
        "endDate": "2026-11-04",
        "stops": [stop("Barcelona")],
        "preferences": {"styles": ["museums", "food", "sightseeing"], "pace": "moderate"},
    }
    body.update(overrides)
    return GenerateRequest.model_validate(body)


def road_trip_request(**overrides: Any) -> GenerateRequest:
    body: dict[str, Any] = {
        "tripType": "road_trip",
        "startDate": "2026-11-02",
        "endDate": "2026-11-11",
        "stops": [stop("Dallas"), stop("Grand Canyon National Park"), stop("Yosemite National Park")],
        "preferences": {"styles": ["nature", "sightseeing"], "pace": "moderate"},
    }
    body.update(overrides)
    return make_request(**body)


def without_en_route(config):
    """The config with cities on the way not added: for tests of other things that compare a road trip's exact stops
    and legs (search/en_route.py adds some to a long trip with days to spare)."""
    return config.model_copy(update={"road_trip": config.road_trip.model_copy(
        update={"en_route": config.road_trip.en_route.model_copy(update={"enabled": False})})})
