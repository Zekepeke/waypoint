"""Glue between the route, the engine and Firestore: decides whether a stored search can be reused."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.errors import RecommendationsNotGenerated
from recommendation_system import engine
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, LatLng, ResolvedStop, RouteLeg, SearchPool
from recommendation_system.engine import GenerationResult
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest, GenerateResponse, RecommendationList
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.search import search_fingerprint
from recommendation_system.storage import repository as repo


def _stored_pool(db: FirestoreClient, trip_id: str, fingerprint: str) -> Optional[SearchPool]:
    latest = repo.load_latest(db, trip_id)
    if not latest or latest.get("searchFingerprint") != fingerprint:
        return None
    stops = [
        ResolvedStop(index=s["index"], query=s["query"], name=s["name"], place_id=s.get("placeId"),
                     location=LatLng(s["location"]["lat"], s["location"]["lng"]), radius_km=s["radiusKm"],
                     bubble_count=s.get("bubbles", 0))
        for s in latest.get("stops", [])
    ]
    legs = [RouteLeg(distance_km=l["distanceKm"], duration_min=l["durationMin"]) for l in latest.get("routeLegs", [])]
    bubbles = [Bubble(b["index"], b["stopIndex"], LatLng(b["lat"], b["lng"]), b["radiusKm"])
               for b in latest.get("bubbles", [])]
    candidates = [candidate_from_recommendation(r) for r in repo.load_recommendations(db, trip_id)]
    return SearchPool(stops=stops, legs=legs, candidates=candidates, bubbles=bubbles, places_requests=0)


def _metadata(result: GenerationResult, fingerprint: str, config: RecommenderConfig, reused: bool) -> dict[str, Any]:
    return {
        "configVersion": config.version,
        "searchFingerprint": fingerprint,
        "reusedSearchPool": reused,
        "placesRequests": result.places_requests,
        "stops": [s.model_dump(by_alias=True, mode="json") for s in result.stops],
        "legs": [l.model_dump(by_alias=True, mode="json") for l in result.legs],
        # Unrounded legs and the bubble grid, needed to re-plan from this pool.
        "routeLegs": [{"distanceKm": l.distance_km, "durationMin": l.duration_min} for l in result.pool.legs],
        "bubbles": [{"index": b.index, "stopIndex": b.stop_index, "lat": b.center.lat, "lng": b.center.lng,
                     "radiusKm": b.radius_km} for b in result.pool.bubbles],
        "counts": result.counts.model_dump(by_alias=True),
        "warnings": result.warnings,
    }


async def generate_for_trip(
    db: FirestoreClient,
    trip_id: str,
    request: GenerateRequest,
    client: PlacesClient,
    config: RecommenderConfig,
    now: Optional[datetime] = None,
) -> GenerateResponse:
    now = now or datetime.now(timezone.utc)
    fingerprint = search_fingerprint(request, config)
    pool = None if request.refresh_search else await run_in_threadpool(_stored_pool, db, trip_id, fingerprint)
    reused = pool is not None
    result = await engine.generate(request, client, config, pool=pool, now=now)

    await run_in_threadpool(
        repo.save_generation, db, trip_id,
        request=request, recommendations=result.recommendations, days=result.days,
        metadata=_metadata(result, fingerprint, config, reused), generated_at=now,
    )
    return GenerateResponse(
        trip_id=trip_id, generated_at=now, config_version=config.version, reused_search_pool=reused,
        places_requests=result.places_requests, stops=result.stops, legs=result.legs, days=result.days,
        counts=result.counts, suggestions=result.suggestions(config.selection.suggestions_in_response),
        warnings=result.warnings,
    )


def list_recommendations(
    db: FirestoreClient, trip_id: str, status: Optional[str], limit: int
) -> RecommendationList:
    latest = repo.load_latest(db, trip_id)
    if latest is None:
        raise RecommendationsNotGenerated()
    recs = repo.load_recommendations(db, trip_id)
    if status:
        recs = [r for r in recs if r.status == status]
    return RecommendationList(trip_id=trip_id, generated_at=latest["generatedAt"], items=recs[:limit])
