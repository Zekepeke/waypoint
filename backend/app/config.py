from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

# app/config.py -> app -> backend -> repo root
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"

_ENV_VAR_NAMES = {
    "google_application_credentials": "GOOGLE_APPLICATION_CREDENTIALS",
    "firebase_project_id": "FIREBASE_PROJECT_ID",
}


class Settings(BaseSettings):
    """Backend settings loaded from the repo-root .env file.

    Field names are matched case-insensitively against env vars of the
    same name (e.g. google_application_credentials <-> GOOGLE_APPLICATION_CREDENTIALS).
    """

    google_application_credentials: str
    firebase_project_id: str
    frontend_origin: str = "http://localhost:3000"
    # Open data sources (no Google Maps Platform): Geoapify is OpenStreetMap places/geocoding/routing,
    # Mapbox is driving directions. Weather (Open-Meteo) and Wikipedia/Wikidata need no key.
    geoapify_api_key: str = Field(default="", validation_alias=AliasChoices("GEOAPIF_API_KEY", "GEOAPIFY_API_KEY"))
    mapbox_api_key: str = ""
    unsplash_access_key: str = Field(default="", validation_alias=AliasChoices("UNSPLASH_ACCESS_KEY", "UNSPLASH_KEY"))
    pexels_api_key: str = Field(default="", validation_alias=AliasChoices("PEXELS_API_KEY", "PEXELS_KEY"))
    # Duffel API (Flights and Stays/Accommodations). Optional; distance formulas & fallback used when omitted.
    duffel_api_token: str = Field(default="", validation_alias=AliasChoices("DUFFEL_API_TOKEN", "DUFFEL_TOKEN"))
    # Ignav Flight Prices & Booking Links API (ignav.com). Optional primary flight provider; falls back to Duffel.
    ignav_api_key: str = Field(default="", validation_alias=AliasChoices("IGNAV_API_KEY", "IGNAV_KEY"))
    # Booking.com API via RapidAPI: Optional live hotel accommodation provider.
    # When disabled or omitted, Waypoint uses OpenStreetMap lodging + market benchmark pricing.
    enable_booking_api: bool = Field(default=False, validation_alias=AliasChoices("ENABLE_BOOKING_API", "ENABLE_BOOKING_COM"))
    rapidapi_booking_key: str = Field(
        default="",
        validation_alias=AliasChoices("RAPIDAPI_BOOKING_KEY", "BOOKING_COM_API_KEY", "RAPIDAPI_KEY"),
    )
    rapidapi_booking_host: str = Field(
        default="booking-com15.p.rapidapi.com",
        validation_alias=AliasChoices("RAPIDAPI_BOOKING_HOST", "BOOKING_COM_HOST"),
    )
    enable_weather: bool = True
    enable_wikipedia_photos: bool = False
    # Per-user limits on endpoints that spend shared third-party quota (app/rate_limit.py).
    places_requests_per_minute: int = 60
    # Place photos for plan cards (free sources, but a plan shows dozens of cards at once).
    photo_requests_per_minute: int = 300
    generations_per_hour: int = 30
    # Live location updates from a member sharing their position (the browser sends one every ~15 s).
    location_updates_per_minute: int = 20
    # Reads of the trip's shared locations (an open planner polls every ~10 s).
    location_reads_per_minute: int = 30
    # Trip assistant (backend/trip_assistant): Groq-hosted LLM. Without a key the assistant answers 503.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    # Used once when the primary model is rate limited (Groq counts limits per model).
    groq_fallback_model: str = "openai/gpt-oss-20b"
    groq_timeout_s: float = 20.0
    # Reads files shared in the assistant chat (images, and bookings in a PDF's text): a vision model.
    groq_extract_model: str = "qwen/qwen3.8-27b"
    chat_messages_per_minute: int = 6
    # Files shared in the assistant chat: each image or PDF is one call to the extract model.
    chat_uploads_per_minute: int = 6
    # The photo guessing game: rounds, their photos and guesses together (a round is about three calls).
    game_requests_per_minute: int = 60
    # Events near a trip day (Story 10): Ticketmaster Discovery. Without a key the events list is empty ("not
    # available"), unless events_fixture serves backend/fixtures/ticketmaster_sample.json instead (development only:
    # refused when VERCEL_ENV is production).
    ticketmaster_api_key: str = ""
    events_fixture: bool = False
    # Development only (tests and demos): a JSON file of weather by date ("2026-12-05": {"precipitationChance": 90,
    # "rainyHours": [12, 13], "sunset": "16:45"}) laid over the real weather as source "override", which the planner
    # treats like a forecast (app/services/weather.py). Ignored when VERCEL_ENV is production.
    dev_weather_overrides: str = ""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def credentials_path(self) -> Path:
        """Resolve GOOGLE_APPLICATION_CREDENTIALS against the repo root.

        Keeps a relative path in .env valid whether uvicorn is started from
        the repo root or from backend/.
        """
        path = Path(self.google_application_credentials)
        return path if path.is_absolute() else (REPO_ROOT / path).resolve()


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        missing = sorted(
            {
                _ENV_VAR_NAMES.get(str(err["loc"][0]), str(err["loc"][0]))
                for err in exc.errors()
                if err["type"] == "missing"
            }
        )
        invalid = [
            f"{_ENV_VAR_NAMES.get(str(err['loc'][0]), str(err['loc'][0]))} ({err['msg']})"
            for err in exc.errors()
            if err["type"] != "missing"
        ]
        if invalid and not missing:
            raise RuntimeError(f"Invalid environment variable value(s) in {ENV_FILE}: {'; '.join(invalid)}.") from exc
        names = ", ".join(missing) if missing else ", ".join(_ENV_VAR_NAMES.values())
        raise RuntimeError(
            f"Missing required environment variable(s): {names}. "
            f"Set them in {ENV_FILE} (see .env.example) before starting the backend."
        ) from exc
