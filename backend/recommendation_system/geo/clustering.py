"""Groups a day-planner's places into one neighborhood per day."""

from __future__ import annotations

import math
from typing import Sequence

from recommendation_system.domain import LatLng
from recommendation_system.geo.distance import haversine_km


def balanced_clusters(points: Sequence[LatLng], k: int, capacity: int, iterations: int = 10) -> list[int]:
    """Deterministic capacity-limited k-means. Returns a cluster index per point.

    Points are expected in priority order (best first): seeds are chosen farthest-point
    from the first point, and when clusters fill up, earlier points get their nearest
    cluster first.
    """
    n = len(points)
    if n == 0:
        return []
    k = max(1, min(k, n))
    capacity = max(capacity, math.ceil(n / k))

    centers = [points[0]]
    while len(centers) < k:
        far = max(range(n), key=lambda i: min(haversine_km(points[i], c) for c in centers))
        centers.append(points[far])

    assignment = [0] * n
    for _ in range(iterations):
        load = [0] * k
        new_assignment = [0] * n
        for i, point in enumerate(points):
            order = sorted(range(k), key=lambda c: haversine_km(point, centers[c]))
            chosen = next(c for c in order if load[c] < capacity)
            new_assignment[i] = chosen
            load[chosen] += 1
        for c in range(k):
            members = [points[i] for i in range(n) if new_assignment[i] == c]
            if members:
                centers[c] = LatLng(
                    sum(p.lat for p in members) / len(members),
                    sum(p.lng for p in members) / len(members),
                )
        if new_assignment == assignment:
            break
        assignment = new_assignment
    return assignment


def value_balanced_clusters(points: Sequence[LatLng], weights: Sequence[float], k: int) -> list[int]:
    """Deterministically splits points into min(k, n) neighboring groups, balanced by weight.

    Start with one group; repeatedly cut the heaviest group (that has 2+ points) into two neighboring
    halves, until there are k. So a heavy area is cut several times into small groups while a light
    one stays a single large group, and every group is a contiguous patch, never two far-apart pieces.
    Returns a group index per point.
    """
    n = len(points)
    if n == 0:
        return []
    w = [max(0.0, x) for x in weights] if sum(weights) > 0 else [1.0] * n
    groups: list[list[int]] = [list(range(n))]
    while len(groups) < k:
        splittable = [g for g in groups if len(g) >= 2]
        if not splittable:
            break
        heaviest = max(splittable, key=lambda g: (sum(w[i] for i in g), len(g), -g[0]))
        groups.remove(heaviest)
        groups += _bisect([points[i] for i in heaviest], [w[i] for i in heaviest], heaviest)
    labels = [0] * n
    for label, group in enumerate(sorted(groups, key=lambda g: min(g))):
        for i in group:
            labels[i] = label
    return labels


def _bisect(points: list[LatLng], weights: list[float], ids: list[int], iterations: int = 10) -> list[list[int]]:
    """2-means: seeds are the two points farthest apart (from the heaviest), centers are weighted means."""
    heaviest = max(range(len(points)), key=lambda i: (weights[i], -i))
    a = max(range(len(points)), key=lambda i: (haversine_km(points[i], points[heaviest]), -i))
    b = max(range(len(points)), key=lambda i: (haversine_km(points[i], points[a]), -i))
    centers = [points[a], points[b]]
    side = [0] * len(points)
    for _ in range(iterations):
        new_side = [0 if haversine_km(p, centers[0]) <= haversine_km(p, centers[1]) else 1 for p in points]
        if len(set(new_side)) < 2:  # keep both halves non-empty
            new_side[b] = 1 - new_side[a]
        for c in (0, 1):
            members = [i for i in range(len(points)) if new_side[i] == c]
            mass = [weights[i] + 1e-9 for i in members]  # zero-weight points still count, barely
            total = sum(mass)
            centers[c] = LatLng(sum(points[i].lat * m for i, m in zip(members, mass)) / total,
                                sum(points[i].lng * m for i, m in zip(members, mass)) / total)
        if new_side == side:
            break
        side = new_side
    return [[ids[i] for i in range(len(points)) if side[i] == c] for c in (0, 1)]
