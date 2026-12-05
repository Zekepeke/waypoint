import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from google.cloud.firestore import Client as FirestoreClient

from app.config import get_settings
from app.errors import register_error_handlers
from app.firebase import get_db, init_app
from app.routers import budget, bookings, events, game, invites, packing, personal_plans, pinned_items, places, travel, trip_history, trips, usernames, users
from recommendation_system.api import locations
from recommendation_system.api import router as recommendations
from recommendation_system.api import service as recommendation_service
from recommendation_system.places.geoapify_usage import usage as geoapify_usage
from recommendation_system.places.http import close_shared_http
from trip_assistant.api import attachments as assistant_attachments
from trip_assistant.api import changes as assistant_changes
from trip_assistant.api import router as assistant
from trip_assistant.api.dependencies import close_llm_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_app()
    settings = get_settings()
    if settings.events_fixture and settings.is_production:
        logging.getLogger(__name__).error("EVENTS_FIXTURE is set but APP_ENV is production: ignored (without a "
                                          "TICKETMASTER_API_KEY, production shows labeled sample events).")
    elif settings.events_fixture:
        logging.getLogger(__name__).warning(
            "EVENTS_FIXTURE is on: events come from backend/fixtures/ticketmaster_sample.json when there's no "
            "TICKETMASTER_API_KEY. Development only; never set it in production.")
    yield
    await recommendation_service.flush_pending_saves()  # plans generated but not yet saved
    await geoapify_usage.aflush()  # the day's Geoapify credits spent since the last write
    await close_shared_http()
    await close_llm_client()


app = FastAPI(title="Waypoint API", lifespan=lifespan)

# A trip's plan is ~1 MB of JSON (every suggestion with its details); compressed it's a tenth of that.
app.add_middleware(GZipMiddleware, minimum_size=1000)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)
app.include_router(users.router)
app.include_router(usernames.router)
app.include_router(trips.router)
app.include_router(trip_history.router)
app.include_router(personal_plans.router)
app.include_router(pinned_items.router)
app.include_router(bookings.router)
app.include_router(events.router)
app.include_router(packing.router)
app.include_router(travel.router)
app.include_router(budget.router)
app.include_router(invites.router)
app.include_router(places.router)
app.include_router(game.router)
app.include_router(recommendations.router)
app.include_router(locations.router)
app.include_router(assistant.router)
app.include_router(assistant_changes.router)
app.include_router(assistant_attachments.router)


# Seconds /health waits for Firestore: an unreachable database or a bad credential reports "error" quickly
# instead of hanging in the client's default retries.
HEALTH_FIRESTORE_TIMEOUT_S = 5.0


@app.get("/health")
def health(db: FirestoreClient = Depends(get_db)):
    """Liveness plus whether Firestore answers (one read of an empty collection; no paid API is called)."""
    try:
        next(db.collection("_health").limit(1).stream(retry=None, timeout=HEALTH_FIRESTORE_TIMEOUT_S), None)
        firestore_status = "ok"
    except Exception:
        firestore_status = "error"
    return {"status": "ok", "firestore": firestore_status}
