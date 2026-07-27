"""Spatial analysis for Phase 13 CAD knowledge model.

Implements:
- endpoint connectivity detection (lines that share endpoints)
- closed polygon detection (chain of connected segments forming a loop)
- room candidate detection (enclosed polyline or polygon)
- bounding box computation
- line length and aspect ratio helpers
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from progress import Heartbeat
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

from .models import BoundingBox

# Tolerance for considering two endpoints the same point
SNAP_TOLERANCE = 2.0   # drawing units

ProgressCallback = Callable[[Dict[str, Any]], None]


# ── point helpers ──────────────────────────────────────────────────────────────

def _dist(a: List[float], b: List[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _snapped(a: List[float], b: List[float], tol: float = SNAP_TOLERANCE) -> bool:
    return _dist(a, b) <= tol


def bbox_from_points(points: List[List[float]]) -> Optional[BoundingBox]:
    valid = [p for p in points if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not valid:
        return None
    xs = [p[0] for p in valid]
    ys = [p[1] for p in valid]
    return BoundingBox(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))


def line_length(start: List[float], end: List[float]) -> float:
    return round(_dist(start, end), 4)


# ── connectivity ───────────────────────────────────────────────────────────────

@dataclass
class ConnectedGroup:
    """A set of LINE entity_ids whose endpoints are mutually connected."""
    group_id: str
    entity_ids: List[str]
    is_closed: bool
    all_points: List[List[float]]
    bounding_box: Optional[BoundingBox]
    evidence: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            # sorted() at the output boundary only - is_closed above is computed from
            # the unsorted BFS-order component, since _is_closed_chain's heuristic is
            # itself order-sensitive; that BFS order is already made deterministic in
            # find_connected_lines (see the sorted() there), this is just belt-and-suspenders
            # for the serialized field.
            "entity_ids": sorted(self.entity_ids),
            "is_closed": self.is_closed,
            "point_count": len(self.all_points),
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "evidence": self.evidence,
        }


def find_connected_lines(
    line_entities: List[Dict[str, Any]],
    tolerance: float = SNAP_TOLERANCE,
    progress_callback: Optional[ProgressCallback] = None,
) -> List[ConnectedGroup]:
    """Group LINE entities by shared endpoints (within tolerance).

    Returns one ConnectedGroup per connected component.

    Broad-phase candidate lookup goes through a SpatialIndex (R-tree/grid, see
    spatial/index.py) keyed by each line's own bounding box expanded by
    `tolerance`: if either endpoint of line B lies within `tolerance` of an
    endpoint of line A, that point necessarily lies inside A's expanded bbox,
    so it's also inside B's own bbox - meaning bbox(B) intersects the query
    region with no false negatives. This turns the O(n^2) all-pairs endpoint
    scan into O(n * k) where k is the (typically small, locally-bounded)
    candidate count per line, instead of scanning every other line.
    """
    n = len(line_entities)
    if n == 0:
        return []

    id_to_entity = {e["entity_id"]: e for e in line_entities}
    adj: Dict[str, Set[str]] = {e["entity_id"]: set() for e in line_entities}

    index = SpatialIndex(cell_size=max(16.0, tolerance * 8.0))
    entity_bounds: Dict[str, Bounds] = {}
    for e in line_entities:
        geo = e.get("geometry") or {}
        s = geo.get("start", [0.0, 0.0])
        end = geo.get("end", [0.0, 0.0])
        bounds = Bounds(min(s[0], end[0]), min(s[1], end[1]), max(s[0], end[0]), max(s[1], end[1]))
        entity_bounds[e["entity_id"]] = bounds
        index.insert(e["entity_id"], bounds)

    heartbeat = Heartbeat(total=n, callback=progress_callback, label="connect_lines")
    for ei in line_entities:
        eid_i = ei["entity_id"]
        gi = ei.get("geometry") or {}
        si = gi.get("start", [0.0, 0.0])
        ei_end = gi.get("end", [0.0, 0.0])
        query_bounds = entity_bounds[eid_i].expanded(tolerance)
        for eid_j in index.intersects(query_bounds):
            if eid_j == eid_i or eid_j in adj[eid_i]:
                continue
            ej = id_to_entity[eid_j]
            gj = ej.get("geometry") or {}
            sj = gj.get("start", [0.0, 0.0])
            ej_end = gj.get("end", [0.0, 0.0])
            if (
                _snapped(si, sj, tolerance)
                or _snapped(si, ej_end, tolerance)
                or _snapped(ei_end, sj, tolerance)
                or _snapped(ei_end, ej_end, tolerance)
            ):
                adj[eid_i].add(eid_j)
                adj[eid_j].add(eid_i)
        heartbeat.tick()
    heartbeat.finish()

    # BFS connected components
    visited: Set[str] = set()
    groups: List[ConnectedGroup] = []
    id_to_entity = {e["entity_id"]: e for e in line_entities}

    for start_id in [e["entity_id"] for e in line_entities]:
        if start_id in visited:
            continue
        component: List[str] = []
        queue = [start_id]
        while queue:
            cur = queue.pop()
            if cur in visited:
                continue
            visited.add(cur)
            component.append(cur)
            # sorted(): adj[cur] is a set, so its iteration order depends on Python's
            # per-process string hash randomization (no PYTHONHASHSEED pinned anywhere
            # in this repo) - without this, BFS visitation order, and therefore
            # component/entity_ids order and _is_closed_chain's result (which is itself
            # order-sensitive), could vary across separate process runs of the same input.
            queue.extend(sorted(adj[cur] - visited))

        # Collect all points in the component
        all_pts: List[List[float]] = []
        for eid in component:
            geo = id_to_entity[eid].get("geometry") or {}
            for key in ("start", "end"):
                pt = geo.get(key)
                if pt and pt != [0.0, 0.0]:
                    all_pts.append(pt)

        # Check if closed: any endpoint of a chain snaps back to the start
        is_closed = len(component) >= 3 and _is_closed_chain(
            [id_to_entity[eid] for eid in component], tolerance
        )

        evidence = [f"component_size_{len(component)}"]
        if is_closed:
            evidence.append("closed_polygon_detected")

        groups.append(ConnectedGroup(
            group_id=f"group_{len(groups):04d}",
            entity_ids=component,
            is_closed=is_closed,
            all_points=all_pts,
            bounding_box=bbox_from_points(all_pts),
            evidence=evidence,
        ))

    return groups


def _is_closed_chain(entities: List[Dict[str, Any]], tolerance: float) -> bool:
    """Return True if endpoints of the entity set form an approximately closed loop."""
    endpoints: List[List[float]] = []
    for e in entities:
        geo = e.get("geometry") or {}
        for key in ("start", "end"):
            pt = geo.get(key)
            if pt:
                endpoints.append(pt)

    if len(endpoints) < 4:
        return False
    # Check if any endpoint snaps to another endpoint that is not adjacent
    for i, a in enumerate(endpoints):
        for j, b in enumerate(endpoints):
            if i != j and abs(i - j) > 1 and _snapped(a, b, tolerance):
                return True
    return False


# ── room candidates from closed polylines ────────────────────────────────────

@dataclass
class RoomCandidate:
    candidate_id: str
    source_entity_id: str
    boundary_points: List[List[float]]
    area: float
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_entity_id": self.source_entity_id,
            "boundary_points": self.boundary_points,
            "area": round(self.area, 4),
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
        }


def _shoelace_area(points: List[List[float]]) -> float:
    """Signed area via shoelace formula; returns absolute value."""
    n = len(points)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += points[i][0] * points[j][1]
        area -= points[j][0] * points[i][1]
    return abs(area) / 2.0


def _is_approximately_closed(points: List[List[float]], tolerance: float = SNAP_TOLERANCE) -> bool:
    if len(points) < 3:
        return False
    return _snapped(points[0], points[-1], tolerance)


def detect_room_candidates(
    polyline_entities: List[Dict[str, Any]],
    min_area: float = 100.0,
) -> List[RoomCandidate]:
    """Return room candidates from POLYLINE entities with approximately closed boundaries."""
    candidates: List[RoomCandidate] = []
    for entity in polyline_entities:
        geo = entity.get("geometry") or {}
        points: List[List[float]] = geo.get("points", [])
        non_zero = [p for p in points if p != [0.0, 0.0]]
        if len(non_zero) < 3:
            continue

        closed = _is_approximately_closed(points)   # check on original incl. closing vertex
        area = _shoelace_area(non_zero)

        if area < min_area:
            continue

        evidence: List[str] = [f"polyline_with_{len(non_zero)}_points"]
        confidence = 0.30

        if closed:
            evidence.append("endpoints_approximately_closed")
            confidence += 0.25
        if area > 10_000:
            evidence.append("large_enclosed_area")
            confidence += 0.15
        if len(non_zero) >= 4:
            evidence.append("four_or_more_vertices")
            confidence += 0.10

        candidates.append(RoomCandidate(
            candidate_id=f"room_candidate_{len(candidates):04d}",
            source_entity_id=entity.get("entity_id", ""),
            boundary_points=non_zero,
            area=area,
            bounding_box=bbox_from_points(non_zero),
            confidence=min(confidence, 1.0),
            evidence=evidence,
        ))

    return candidates
