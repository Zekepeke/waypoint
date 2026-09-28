from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from google.cloud.firestore import Client as FirestoreClient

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
def health(db: FirestoreClient = Depends(get_db)):
    try:
        next(db.collection("_health").limit(1).stream(), None)
        firestore_status = "ok"
    except Exception:
        firestore_status = "error"
    return {"status": "ok", "firestore": firestore_status}
