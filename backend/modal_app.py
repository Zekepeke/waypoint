"""Waypoint's FastAPI backend on Modal.

    modal serve backend/modal_app.py                          # temporary dev URL, reloads on edits
    modal deploy backend/modal_app.py                         # production, scales to zero when idle
    WAYPOINT_MIN_CONTAINERS=1 modal deploy backend/modal_app.py  # keep one container warm (presentations)

Configuration comes from the Modal secret "waypoint-prod" (see DEPLOY.md for its keys).

One container only: deferred plan saves (recommendation_system/api/service.py), the per-user rate limits
(app/rate_limit.py), background jobs (app/services/background.py) and TomTom's daily cap all live in process memory,
so a second container would serve stale plans and double every limit. That one container takes many requests at
once instead (the app is async; blocking Firestore calls run in threads).
"""

from __future__ import annotations

import os
from pathlib import Path

import modal

BACKEND = Path(__file__).resolve().parent
REMOTE_ROOT = "/root"  # the container's working directory, already on sys.path

# Read when this file is deployed, not in the container: redeploy to change it.
MIN_CONTAINERS = int(os.environ.get("WAYPOINT_MIN_CONTAINERS", "0"))

PACKAGES = ("app", "recommendation_system", "trip_assistant", "scheduling")
# Whole package directories ship, so their data files come along (destinations.json.gz, config/defaults.yaml,
# app/data/airport_codes.json, prompt files); tests, caches and local debris don't.
IGNORE = ["**/__pycache__/**", "**/*.pyc", "**/tests/**", "**/.DS_Store", "**/*.log"]

image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    str(BACKEND / "requirements.txt")
)
for package in PACKAGES:
    image = image.add_local_dir(BACKEND / package, remote_path=f"{REMOTE_ROOT}/{package}", ignore=IGNORE)
# app/services/events/service.py resolves fixtures/ next to the packages (refused when APP_ENV is production).
image = image.add_local_dir(BACKEND / "fixtures", remote_path=f"{REMOTE_ROOT}/fixtures")

app = modal.App("waypoint")


@app.function(
    image=image,
    secrets=[modal.Secret.from_name("waypoint-prod")],
    max_containers=1,
    min_containers=MIN_CONTAINERS,
    scaledown_window=20 * 60,  # idle minutes before the container stops (and its caches with it)
    timeout=10 * 60,  # per request; trip generation takes well under this
)
@modal.concurrent(max_inputs=200)
@modal.asgi_app()
def web():  # noqa: ANN201 (the ASGI app's type comes from FastAPI)
    # Modal runs the ASGI lifespan: startup initializes Firebase, and shutdown (when the container stops)
    # flushes plans generated but not yet saved, then closes the HTTP and LLM clients.
    from app.main import app as fastapi_app

    return fastapi_app
