"""Relation evaluators for Phase 18."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

from spatial.bounds import Bounds, bounds_from_entity


def evaluate_connected(a: Dict[str, Any], b: Dict[str, Any], endpoint_tolerance: float) -> Tuple[bool, float, List[str]]:
    eps_a = _endpoints(a)
    eps_b = _endpoints(b)
    if not eps_a or not eps_b:
        return (False, 0.0, [])
    best = min(_distance(pa, pb) for pa in eps_a for pb in eps_b)
    if best <= endpoint_tolerance:
        conf = max(0.5, 1.0 - (best / max(endpoint_tolerance, 1e-9)))
        return (True, min(conf, 1.0), ["endpoint_proximity"])
    return (False, 0.0, [])


def evaluate_intersects(a_bounds: Bounds | None, b_bounds: Bounds | None) -> Tuple[bool, float, List[str]]:
    if a_bounds is None or b_bounds is None:
        return (False, 0.0, [])
    if not a_bounds.intersects(b_bounds):
        return (False, 0.0, [])
    return (True, 0.75, ["bounding_box_intersection"])


def evaluate_contains(a_bounds: Bounds | None, b_bounds: Bounds | None) -> Tuple[bool, float, List[str]]:
    if a_bounds is None or b_bounds is None:
        return (False, 0.0, [])
    if a_bounds.contains(b_bounds):
        return (True, 0.85, ["bounding_box_contains"])
    if b_bounds.contains(a_bounds):
        return (True, 0.85, ["bounding_box_contained_by"])
    return (False, 0.0, [])


def evaluate_parallel(a: Dict[str, Any], b: Dict[str, Any], angular_tolerance_deg: float) -> Tuple[bool, float, List[str]]:
    aa = _line_angle(a)
    bb = _line_angle(b)
    if aa is None or bb is None:
        return (False, 0.0, [])
    diff = _angular_diff_mod_180(aa, bb)
    if diff <= angular_tolerance_deg:
        conf = max(0.5, 1.0 - diff / max(angular_tolerance_deg, 0.1))
        return (True, min(conf, 1.0), ["line_angle_parallel"])
    return (False, 0.0, [])


def evaluate_perpendicular(a: Dict[str, Any], b: Dict[str, Any], angular_tolerance_deg: float) -> Tuple[bool, float, List[str]]:
    aa = _line_angle(a)
    bb = _line_angle(b)
    if aa is None or bb is None:
        return (False, 0.0, [])
    diff = abs(_angular_diff_mod_180(aa, bb) - 90.0)
    if diff <= angular_tolerance_deg:
        conf = max(0.5, 1.0 - diff / max(angular_tolerance_deg, 0.1))
        return (True, min(conf, 1.0), ["line_angle_perpendicular"])
    return (False, 0.0, [])


def evaluate_near(a: Dict[str, Any], b: Dict[str, Any], nearby_distance: float) -> Tuple[bool, float, List[str]]:
    ca = _centroid(a)
    cb = _centroid(b)
    if ca is None or cb is None:
        return (False, 0.0, [])
    d = _distance(ca, cb)
    if d <= nearby_distance:
        conf = max(0.4, 1.0 - d / max(nearby_distance, 1.0))
        return (True, min(conf, 1.0), ["centroid_distance"])
    return (False, 0.0, [])


def evaluate_overlaps(a_bounds: Bounds | None, b_bounds: Bounds | None) -> Tuple[bool, float, List[str]]:
    if a_bounds is None or b_bounds is None:
        return (False, 0.0, [])
    if not a_bounds.intersects(b_bounds):
        return (False, 0.0, [])
    if a_bounds.contains(b_bounds) or b_bounds.contains(a_bounds):
        return (False, 0.0, [])
    return (True, 0.7, ["partial_bbox_overlap"])


def entity_bounds(entity: Dict[str, Any]) -> Bounds | None:
    return bounds_from_entity(entity)


def _centroid(entity: Dict[str, Any]) -> Tuple[float, float] | None:
    c = entity.get("geometry", {}).get("centroid")
    if not c or len(c) < 2:
        return None
    return (float(c[0]), float(c[1]))


def _line_angle(entity: Dict[str, Any]) -> float | None:
    if entity.get("primitive_type") != "LINE":
        return None
    return float(entity.get("geometry", {}).get("angle", 0.0)) % 180.0


def _angular_diff_mod_180(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _endpoints(entity: Dict[str, Any]) -> List[Tuple[float, float]]:
    geo = entity.get("geometry", {})
    ptype = entity.get("primitive_type")
    if ptype == "LINE":
        s = geo.get("start")
        e = geo.get("end")
        if s and e:
            return [(float(s[0]), float(s[1])), (float(e[0]), float(e[1]))]
    if ptype in {"POLYLINE", "SPLINE"}:
        verts = geo.get("vertices", [])
        if len(verts) >= 2:
            return [
                (float(verts[0][0]), float(verts[0][1])),
                (float(verts[-1][0]), float(verts[-1][1])),
            ]
    return []


def _distance(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])
