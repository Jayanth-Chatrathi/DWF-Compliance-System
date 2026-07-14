"""Spatial search helpers for relation engines."""

from __future__ import annotations

from typing import Dict, List, Tuple

from .bounds import Bounds, bounds_from_point
from .index import SpatialIndex


def nearby_candidates(index: SpatialIndex, center: Tuple[float, float], radius: float, self_id: str) -> List[str]:
    return [eid for eid in index.within_radius(center, radius) if eid != self_id]


def intersecting_candidates(index: SpatialIndex, bounds: Bounds, self_id: str) -> List[str]:
    return [eid for eid in index.intersects(bounds) if eid != self_id]


def containing_candidates(index: SpatialIndex, bounds: Bounds, self_id: str) -> List[str]:
    # Candidate containers must intersect expanded bounds; final exact check done by caller.
    return [eid for eid in index.intersects(bounds) if eid != self_id]


def endpoint_candidates(index: SpatialIndex, point: Tuple[float, float], tolerance: float, self_id: str) -> List[str]:
    # Endpoint relation queries are radius searches around endpoint probes.
    probe = bounds_from_point(point, tolerance)
    return [eid for eid in index.intersects(probe) if eid != self_id]


def nearest_candidates(index: SpatialIndex, center: Tuple[float, float], limit: int, self_id: str) -> List[str]:
    return [eid for eid in index.nearest(center, limit=limit) if eid != self_id]


def build_entity_bounds_map(entity_bounds: Dict[str, Bounds]) -> Dict[str, Bounds]:
    return dict(entity_bounds)
