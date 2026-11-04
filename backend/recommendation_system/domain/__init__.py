"""Internal data passed between search, scoring and scheduling.

Plain dataclasses on purpose: they never leave the package. The API and Firestore
shapes live in schemas/.
"""

from recommendation_system.domain.candidate import Candidate, ScoredCandidate
from recommendation_system.domain.place import LatLng, Place
from recommendation_system.domain.trip import (
    Bubble,
    LocationOption,
    MustVisitSkip,
    ResolvedStop,
    Route,
    RouteLeg,
    SearchArea,
    SearchPool,
    driving_days,
)

__all__ = [
    "Bubble",
    "Candidate",
    "LatLng",
    "LocationOption",
    "MustVisitSkip",
    "Place",
    "ResolvedStop",
    "Route",
    "RouteLeg",
    "ScoredCandidate",
    "SearchArea",
    "SearchPool",
    "driving_days",
]
