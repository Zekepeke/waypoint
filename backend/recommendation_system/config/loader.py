"""Loads defaults.yaml (or RECOMMENDER_CONFIG_PATH) and the recommender's secrets."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

import yaml
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import ENV_FILE
from recommendation_system.config.models import RecommenderConfig

DEFAULTS_PATH = Path(__file__).with_name("defaults.yaml")


def load_config(path: Optional[Path] = None) -> RecommenderConfig:
    path = path or Path(os.environ.get("RECOMMENDER_CONFIG_PATH") or DEFAULTS_PATH)
    with open(path, encoding="utf-8") as fh:
        return RecommenderConfig.model_validate(yaml.safe_load(fh))


@lru_cache
def get_recommender_config() -> RecommenderConfig:
    return load_config()


class RecommenderSettings(BaseSettings):
    """Keys for the recommender's open-data sources, read from the same repo-root .env as app/config.py.

    Geoapify (OpenStreetMap places, geocoding, routing fallback) is required; Mapbox (driving directions)
    is optional, routing falls back to Geoapify without it. Wikipedia/Wikidata need no key, only a
    User-Agent that says who is calling (their API etiquette)."""

    geoapify_api_key: Optional[str] = Field(default=None,
                                            validation_alias=AliasChoices("GEOAPIF_API_KEY", "GEOAPIFY_API_KEY"))
    mapbox_api_key: Optional[str] = None
    # Street-level photos for places with no Wikipedia/Commons photo (places/photos.py). Optional, free:
    # a client token from https://www.mapillary.com/dashboard/developers.
    mapillary_access_token: Optional[str] = None
    unsplash_access_key: Optional[str] = Field(default=None,
                                               validation_alias=AliasChoices("UNSPLASH_ACCESS_KEY", "UNSPLASH_KEY"))
    pexels_api_key: Optional[str] = Field(default=None,
                                          validation_alias=AliasChoices("PEXELS_API_KEY", "PEXELS_KEY"))
    duffel_api_token: Optional[str] = Field(default=None,
                                            validation_alias=AliasChoices("DUFFEL_API_TOKEN", "DUFFEL_TOKEN"))
    # TomTom Search (places/tomtom.py): opening hours for restaurants, cafes, bars, markets and shops that OSM has
    # none for, filled in during place searches so the plan schedules around them. Optional, free 2,500 requests a
    # day; the trip assistant shares the daily cap. TOMTOM_HOURS_IN_PLANNING=false keeps it out of planning.
    tomtom_api_key: Optional[str] = None
    tomtom_requests_per_day: int = 2000
    tomtom_hours_in_planning: bool = True
    wikimedia_user_agent: str = "Waypoint/0.1 (Purdue CS307 trip planner; https://github.com/Zekepeke/waypoint)"

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_recommender_settings() -> RecommenderSettings:
    return RecommenderSettings()
