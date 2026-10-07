from functools import lru_cache
from pathlib import Path

from pydantic import ValidationError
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
    google_maps_api_key: str = ""
    gemini_api_key: str = ""
    enable_wikipedia_photos: bool = False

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
        names = ", ".join(missing) if missing else ", ".join(_ENV_VAR_NAMES.values())
        raise RuntimeError(
            f"Missing required environment variable(s): {names}. "
            f"Set them in {ENV_FILE} (see .env.example) before starting the backend."
        ) from exc
