"""Relation evaluators for Phase 18."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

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


def evaluate_intersects(
    a: Dict[str, Any],
    b: Dict[str, Any],
    a_bounds: Bounds | None,
    b_bounds: Bounds | None,
) -> Tuple[bool, float, List[str]]:
    if a_bounds is None or b_bounds is None:
        return (False, 0.0, [])
    if not a_bounds.intersects(b_bounds):
        return (False, 0.0, [])

    # Bounding-box overlap is necessary but NOT sufficient for real intersection.
    # Where both entities expose straight-line segment geometry (LINE/POLYLINE/SPLINE),
    # run an exact segment-segment intersection test to avoid false positives from
    # AABBs that overlap while the actual geometries never touch.
    segs_a = _segments(a)
    segs_b = _segments(b)
    if segs_a and segs_b:
        if _segments_intersect(segs_a, segs_b):
            return (True, 0.95, ["segment_intersection"])
        return (False, 0.0, [])

    # Fall back to the bounding-box approximation for primitives without segment
    # geometry (CIRCLE, ARC, TEXT, INSERT, ...). Lower confidence + distinct evidence
    # tag makes the approximation explicit to downstream/audit consumers.
    return (True, 0.6, ["bounding_box_intersection_approx"])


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


def evaluate_near(
    a: Dict[str, Any],
    b: Dict[str, Any],
    nearby_distance: float,
    a_bounds: Bounds | None = None,
    b_bounds: Bounds | None = None,
) -> Tuple[bool, float, List[str]]:
    if a_bounds is not None and b_bounds is not None:
        # Bounding-box gap is a proven lower bound on true shape distance (see
        # Bounds.distance_to), so if it already exceeds the search radius plus
        # both entities' radii, the exact segment-to-segment math below (which
        # is O(segments_a * segments_b) for POLYLINE/SPLINE) is guaranteed to
        # also exceed it - skip it without changing the True/False outcome.
        bbox_gap = a_bounds.distance_to(b_bounds)
        if bbox_gap > nearby_distance + _entity_radius(a) + _entity_radius(b):
            return (False, 0.0, [])
    d = _min_shape_distance(a, b)
    evidence_tag = "shape_distance"
    if d is None:
        # No usable segment/anchor geometry on one or both sides - fall back to
        # centroid distance rather than skipping the relation entirely.
        ca = _centroid(a)
        cb = _centroid(b)
        if ca is None or cb is None:
            return (False, 0.0, [])
        d = _distance(ca, cb)
        evidence_tag = "centroid_distance_fallback"
    if d <= nearby_distance:
        conf = max(0.4, 1.0 - d / max(nearby_distance, 1.0))
        return (True, min(conf, 1.0), [evidence_tag])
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


Point = Tuple[float, float]
Segment = Tuple[Point, Point]


def _segments(entity: Dict[str, Any]) -> List[Segment]:
    """Return the straight-line segments that make up this entity's geometry.

    Only LINE/POLYLINE/SPLINE primitives expose true segment geometry today.
    Curved primitives (ARC/CIRCLE) and point/annotation primitives (TEXT,
    INSERT, ...) return an empty list and are handled via the anchor-point
    fallback in the callers below.
    """
    geo = entity.get("geometry") or {}
    ptype = entity.get("primitive_type")
    if ptype == "LINE":
        s = geo.get("start")
        e = geo.get("end")
        if isinstance(s, (list, tuple)) and isinstance(e, (list, tuple)) and len(s) >= 2 and len(e) >= 2:
            return [((float(s[0]), float(s[1])), (float(e[0]), float(e[1])))]
        return []
    if ptype in {"POLYLINE", "SPLINE"}:
        verts = geo.get("vertices") or []
        pts = [(float(v[0]), float(v[1])) for v in verts if isinstance(v, (list, tuple)) and len(v) >= 2]
        segments: List[Segment] = []
        for i in range(len(pts) - 1):
            segments.append((pts[i], pts[i + 1]))
        if geo.get("closed") and len(pts) >= 3:
            segments.append((pts[-1], pts[0]))
        return segments
    return []


def _entity_radius(entity: Dict[str, Any]) -> float:
    if entity.get("primitive_type") not in {"CIRCLE", "ARC"}:
        return 0.0
    try:
        return max(0.0, float((entity.get("geometry") or {}).get("radius", 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _anchor_points(entity: Dict[str, Any]) -> List[Point]:
    """Collect meaningful reference points from an entity's geometry.

    Prefers real boundary/endpoint data (start/end/vertices) over the
    centroid, since the centroid alone can be far from the nearest actual
    point on a long or irregular shape.
    """
    geo = entity.get("geometry") or {}
    pts: List[Point] = []
    for key in ("start", "end", "center", "insert", "position", "defpoint"):
        v = geo.get(key)
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            pts.append((float(v[0]), float(v[1])))
    verts = geo.get("vertices")
    if isinstance(verts, list):
        for v in verts:
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                pts.append((float(v[0]), float(v[1])))
    if not pts:
        c = geo.get("centroid")
        if isinstance(c, (list, tuple)) and len(c) >= 2:
            pts.append((float(c[0]), float(c[1])))
    return pts


def _segment_intersection(p1: Point, p2: Point, p3: Point, p4: Point) -> Optional[Point]:
    """Exact intersection point of segments p1-p2 and p3-p4, or None.

    Standard parametric line-segment intersection: solves for t, u such that
        p1 + t*(p2-p1) == p3 + u*(p4-p3)
    and requires both t and u to lie in [0, 1] (a tiny epsilon is allowed at
    the boundary to tolerate floating-point round-off at shared endpoints).
    Parallel/collinear segments (zero denominator) return None here; those
    cases are covered separately by CONNECTED/OVERLAPS relations.
    """
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4

    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-12:
        return None

    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / denom

    eps = 1e-9
    if -eps <= t <= 1 + eps and -eps <= u <= 1 + eps:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


SegBounds = Tuple[float, float, float, float]


def _segment_bounds(a: Point, b: Point) -> SegBounds:
    (x1, y1), (x2, y2) = a, b
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _segment_bounds_gap_sq(b1: SegBounds, b2: SegBounds) -> float:
    """Squared lower-bound gap between two segment bounding boxes (0.0 if they overlap).

    Same lower-bound argument as Bounds.distance_to (spatial/bounds.py): a box's
    distance to another box can never exceed the true distance between shapes
    enclosed by them, so it's a safe cheap pre-check before exact segment math.
    """
    dx = max(b1[0] - b2[2], b2[0] - b1[2], 0.0)
    dy = max(b1[1] - b2[3], b2[1] - b1[3], 0.0)
    return dx * dx + dy * dy


def _segments_intersect(segs_a: List[Segment], segs_b: List[Segment]) -> bool:
    """True if any segment in segs_a intersects any segment in segs_b.

    For long POLYLINE/SPLINE entities (arc-densified curves can carry ~190
    segments each), the naive O(segs_a * segs_b) parametric-intersection check
    is the dominant cost of relation detection on real drawings. A per-segment
    bounding-box overlap test is a necessary condition for true intersection, so
    skipping pairs whose boxes don't overlap changes nothing about the result -
    only how many pairs reach the exact parametric solve in _segment_intersection.
    """
    bounds_b = [_segment_bounds(b1, b2) for b1, b2 in segs_b]
    for a1, a2 in segs_a:
        ba = _segment_bounds(a1, a2)
        for (b1, b2), bb in zip(segs_b, bounds_b):
            if ba[2] < bb[0] or bb[2] < ba[0] or ba[3] < bb[1] or bb[3] < ba[1]:
                continue
            if _segment_intersection(a1, a2, b1, b2) is not None:
                return True
    return False


def _point_to_segment_distance(p: Point, a: Point, b: Point) -> float:
    """Minimum Euclidean distance from point p to segment a-b (not the infinite line)."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        return _distance(p, a)
    t = ((px - ax) * dx + (py - ay) * dy) / length_sq
    t = max(0.0, min(1.0, t))
    proj = (ax + t * dx, ay + t * dy)
    return _distance(p, proj)


def _segment_to_segment_distance(a1: Point, a2: Point, b1: Point, b2: Point) -> float:
    """Minimum distance between two segments; 0.0 if they intersect."""
    if _segment_intersection(a1, a2, b1, b2) is not None:
        return 0.0
    return min(
        _point_to_segment_distance(a1, b1, b2),
        _point_to_segment_distance(a2, b1, b2),
        _point_to_segment_distance(b1, a1, a2),
        _point_to_segment_distance(b2, a1, a2),
    )


def _min_segment_pair_distance(segs_a: List[Segment], segs_b: List[Segment]) -> float:
    """Minimum distance between any segment in segs_a and any in segs_b.

    Same motivation as _segments_intersect: for long densified polylines this
    cross-product is the hot path. Precomputes each segment's bounding box once
    and uses it as a branch-and-bound lower bound to skip the 4 point-to-segment
    distance calls in _segment_to_segment_distance for pairs that provably cannot
    beat the current best-so-far - this changes nothing about the true minimum
    returned (a box's distance always lower-bounds the enclosed shapes' true
    distance), only how many pairs get fully evaluated. Also exits immediately
    once the best reaches exactly 0.0 (segments touch/intersect), since distance
    can't go negative from there.
    """
    bounds_a = [_segment_bounds(a1, a2) for a1, a2 in segs_a]
    bounds_b = [_segment_bounds(b1, b2) for b1, b2 in segs_b]
    best = math.inf
    for (a1, a2), ba in zip(segs_a, bounds_a):
        for (b1, b2), bb in zip(segs_b, bounds_b):
            if _segment_bounds_gap_sq(ba, bb) >= best * best:
                continue
            d = _segment_to_segment_distance(a1, a2, b1, b2)
            if d < best:
                best = d
                if best == 0.0:
                    return 0.0
    return best


def _min_shape_distance(a: Dict[str, Any], b: Dict[str, Any]) -> Optional[float]:
    """Minimum distance between the actual shapes of a and b.

    Uses real segment-to-segment distance when both entities expose segment
    geometry (fixes the false-negative bug where two long, close-but-offset
    entities had distant centroids). Falls back to point-to-segment or
    point-to-point distance using real anchor points (endpoints/vertices/
    center), never the centroid alone, unless no other geometry is available.
    Circular primitives (CIRCLE/ARC) have their radius subtracted from the
    center-based distance so "near" reflects distance to the boundary, not
    the center point.
    """
    segs_a = _segments(a)
    segs_b = _segments(b)
    radius_a = _entity_radius(a)
    radius_b = _entity_radius(b)

    if segs_a and segs_b:
        best = _min_segment_pair_distance(segs_a, segs_b)
        return max(0.0, best - radius_a - radius_b)

    if segs_a and not segs_b:
        pts_b = _anchor_points(b)
        if not pts_b:
            return None
        best = min(_point_to_segment_distance(p, s1, s2) for p in pts_b for s1, s2 in segs_a)
        return max(0.0, best - radius_a - radius_b)

    if segs_b and not segs_a:
        pts_a = _anchor_points(a)
        if not pts_a:
            return None
        best = min(_point_to_segment_distance(p, s1, s2) for p in pts_a for s1, s2 in segs_b)
        return max(0.0, best - radius_a - radius_b)

    pts_a = _anchor_points(a)
    pts_b = _anchor_points(b)
    if not pts_a or not pts_b:
        return None
    best = min(_distance(pa, pb) for pa in pts_a for pb in pts_b)
    return max(0.0, best - radius_a - radius_b)
