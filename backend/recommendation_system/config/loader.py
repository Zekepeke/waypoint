"""Loads defaults.yaml (or RECOMMENDER_CONFIG_PATH) and the recommender's secrets."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

import yaml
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
    """Secrets for the recommender, read from the same repo-root .env as app/config.py."""

    google_maps_api_key: Optional[str] = None

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_recommender_settings() -> RecommenderSettings:
    return RecommenderSettings()
