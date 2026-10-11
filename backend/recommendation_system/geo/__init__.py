"""Small geometry helpers. Distances are in km."""

from recommendation_system.geo.bubbles import area_extent, bubble_radius, hex_bubbles
from recommendation_system.geo.clustering import balanced_clusters, value_balanced_clusters
from recommendation_system.geo.distance import haversine_km, offset_km, within
from recommendation_system.geo.route import (
    cumulative_km,
    decode_polyline,
    encode_polyline,
    project_onto_route,
    sample_along,
    thin,
)

__all__ = [
    "area_extent",
    "bubble_radius",
    "hex_bubbles",
    "balanced_clusters",
    "cumulative_km",
    "decode_polyline",
    "encode_polyline",
    "haversine_km",
    "offset_km",
    "project_onto_route",
    "sample_along",
    "thin",
    "value_balanced_clusters",
    "within",
]
