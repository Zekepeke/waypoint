from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.firebase import get_db, init_app


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_app()
    yield


app = FastAPI(title="Waypoint API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health():
    try:
        db = get_db()
        next(db.collection("_health").limit(1).stream(), None)
        firestore_status = "ok"
    except Exception:
        firestore_status = "error"
    return {"status": "ok", "firestore": firestore_status}
