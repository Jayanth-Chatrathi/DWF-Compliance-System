"""Topological analysis for Phase 13 CAD knowledge model.

Detects:
- wall segments that share endpoints (connected wall network)
- which walls are parallel / perpendicular
- openings (gaps in wall networks) as door/window candidates
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from progress import Heartbeat
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

from .spatial import SNAP_TOLERANCE, _dist, _snapped

ProgressCallback = Callable[[Dict[str, Any]], None]

PARALLEL_ANGLE_TOL_DEG  = 5.0    # degrees within which two lines are "parallel"
PERP_ANGLE_TOL_DEG      = 5.0    # degrees within which two lines are "perpendicular"


Point = List[float]


def _xy(point: Any) -> Optional[Point]:
    """First two ordinates of a point, or None if it is not a usable point.

    Wall geometry carries `[x, y, z]`, but every comparison in this module is planar and
    `spatial.bounds.bounds_from_point` unpacks exactly two ordinates -- passing a 3D point
    through raises. Truncating here rather than loosening `bounds_from_point` keeps that
    function's 2-tuple contract honest for its other callers.
    """
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        return None
    try:
        return [float(point[0]), float(point[1])]
    except (TypeError, ValueError):
        return None


def _wall_endpoints(wall: Dict[str, Any]) -> Tuple[Optional[Point], Optional[Point]]:
    """(start, end) of a wall dict, accepting either shape a wall is produced in.

    `cad.entities.Wall.to_dict()` -- what `cad/knowledge.py` actually passes -- puts `start`
    and `end` at the top level, while a raw normalized entity nests them under `geometry`.
    Reading only the nested form silently defaulted *every* wall to a zero-length segment at
    the origin, which made every wall pair "connected" (C(4977,2) = 12,382,776 relationships,
    2.1 GB, on the sample drawing) while reporting zero parallel, zero perpendicular and zero
    opening candidates. Accepting both shapes is what makes the analysis run on real geometry.
    """
    geo = wall.get("geometry")
    source = geo if isinstance(geo, dict) and ("start" in geo or "end" in geo) else wall
    return _xy(source.get("start")), _xy(source.get("end"))


def _wall_angle(start: Optional[Point], end: Optional[Point]) -> Optional[float]:
    """Angle in degrees [0,180) of a wall segment, or None if zero-length/unusable."""
    if start is None or end is None:
        return None
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if dx == 0 and dy == 0:
        return None
    angle = math.degrees(math.atan2(dy, dx)) % 180
    return angle


def _angles_parallel(a: float, b: float, tol: float = PARALLEL_ANGLE_TOL_DEG) -> bool:
    diff = abs(a - b) % 180
    return diff <= tol or diff >= (180 - tol)


def _angles_perpendicular(a: float, b: float, tol: float = PERP_ANGLE_TOL_DEG) -> bool:
    diff = abs(a - b) % 180
    return abs(diff - 90) <= tol


@dataclass
class WallRelationship:
    entity_id_a: str
    entity_id_b: str
    relationship: str    # "connected", "parallel", "perpendicular", "overlapping"
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id_a": self.entity_id_a,
            "entity_id_b": self.entity_id_b,
            "relationship": self.relationship,
            "evidence": self.evidence,
        }


@dataclass
class TopologyReport:
    wall_relationships: List[WallRelationship]
    connected_wall_count: int
    parallel_wall_count: int
    perpendicular_wall_count: int
    opening_candidates: List[Dict[str, Any]]  # gaps between wall endpoints

    def to_dict(self) -> Dict[str, Any]:
        # Sorted by a stable key rather than append order, which depends on upstream
        # spatial-index candidate-scan order - see spatial/index.py's intersects() for
        # the underlying reason (str hash randomization) this needs pinning at the
        # serialization boundary too, for the same byte-identical-output guarantee.
        relationships = sorted(
            self.wall_relationships,
            key=lambda r: (r.entity_id_a, r.entity_id_b, r.relationship),
        )
        openings = sorted(
            self.opening_candidates,
            key=lambda o: (o["entity_id_a"], o["endpoint_a"], o["entity_id_b"], o["endpoint_b"]),
        )
        return {
            "wall_relationships": [r.to_dict() for r in relationships],
            "connected_wall_count": self.connected_wall_count,
            "parallel_wall_count": self.parallel_wall_count,
            "perpendicular_wall_count": self.perpendicular_wall_count,
            "opening_candidates": openings,
        }


def analyse_topology(
    wall_entities: List[Dict[str, Any]],
    tolerance: float = SNAP_TOLERANCE,
    nearby_distance: float = 500.0,
    progress_callback: Optional[ProgressCallback] = None,
) -> TopologyReport:
    """Analyse geometric relationships between classified WALL entities.

    Wall-pair candidates (for connected/parallel/perpendicular) go through a
    SpatialIndex broad-phase query bounded by `nearby_distance`, same pattern
    and same default as relations/engine.py's RelationEngine - see that
    module for why PARALLEL/PERPENDICULAR there is also proximity-bounded
    rather than a true all-pairs angle match: without a distance cutoff, an
    orthogonal building with thousands of walls (the overwhelming majority at
    0deg/90deg) would report every wall as "parallel" to every other wall on
    every floor, which is neither useful nor bounded in output size. This
    keeps cad_model.json's topology consistent with relation_graph.json
    instead of silently diverging as a second, unbounded implementation.
    Endpoint-gap opening-candidate detection is unconditionally
    proximity-bounded already (opening_tol_max) and is accelerated with no
    change in results.
    """
    relationships: List[WallRelationship] = []
    opening_candidates: List[Dict[str, Any]] = []

    # Resolve every wall's endpoints once, in whichever shape they arrived in. A wall whose
    # geometry cannot be read is dropped rather than defaulted to the origin: defaulting is
    # what collapsed the entire analysis onto one point (see _wall_endpoints).
    endpoints: Dict[str, Tuple[Point, Point]] = {}
    angles: Dict[str, Optional[float]] = {}
    for w in wall_entities:
        eid = w.get("entity_id", "")
        start, end = _wall_endpoints(w)
        if start is None or end is None:
            continue
        endpoints[eid] = (start, end)
        angles[eid] = _wall_angle(start, end)

    n = len(endpoints)
    wall_index = SpatialIndex(cell_size=max(16.0, nearby_distance / 2.0))
    wall_bounds: Dict[str, Bounds] = {}
    for eid, (s, e) in endpoints.items():
        bounds = Bounds(min(s[0], e[0]), min(s[1], e[1]), max(s[0], e[0]), max(s[1], e[1]))
        wall_bounds[eid] = bounds
        wall_index.insert(eid, bounds)

    pair_heartbeat = Heartbeat(total=n, callback=progress_callback, label="wall_topology_pairs")
    seen_wall_pairs: Set[Tuple[str, str]] = set()
    for ei in wall_entities:
        eid_i = ei.get("entity_id", "")
        if eid_i not in endpoints:
            continue
        si, ei_end = endpoints[eid_i]
        ai = angles.get(eid_i)

        query_bounds = wall_bounds[eid_i].expanded(max(tolerance, nearby_distance))
        for eid_j in wall_index.intersects(query_bounds):
            if eid_j == eid_i:
                continue
            pair_key = (eid_i, eid_j) if eid_i <= eid_j else (eid_j, eid_i)
            if pair_key in seen_wall_pairs:
                continue
            seen_wall_pairs.add(pair_key)

            sj, ej_end = endpoints[eid_j]

            connected = (
                _snapped(si, sj, tolerance)
                or _snapped(si, ej_end, tolerance)
                or _snapped(ei_end, sj, tolerance)
                or _snapped(ei_end, ej_end, tolerance)
            )
            if connected:
                relationships.append(WallRelationship(
                    entity_id_a=pair_key[0],
                    entity_id_b=pair_key[1],
                    relationship="connected",
                    evidence=["shared_endpoint"],
                ))

            aj = angles.get(eid_j)
            if ai is not None and aj is not None:
                if _angles_parallel(ai, aj):
                    relationships.append(WallRelationship(
                        entity_id_a=pair_key[0],
                        entity_id_b=pair_key[1],
                        relationship="parallel",
                        evidence=[f"angle_diff_{round(abs(ai-aj)%180, 1)}deg"],
                    ))
                elif _angles_perpendicular(ai, aj):
                    relationships.append(WallRelationship(
                        entity_id_a=pair_key[0],
                        entity_id_b=pair_key[1],
                        relationship="perpendicular",
                        evidence=[f"angle_diff_{round(abs(abs(ai-aj)%180-90), 1)}deg_from_90"],
                    ))
        pair_heartbeat.tick()
    pair_heartbeat.finish()

    # Detect near-miss endpoints as opening candidates. This loop had never executed on real
    # data: with every wall defaulted to the origin the old `pt != [0.0, 0.0]` guard discarded
    # all of them, so `opening_candidates` was always empty and the 3D-point crash below it
    # (bounds_from_point unpacks two ordinates) stayed hidden. Endpoints are resolved through
    # `endpoints` now, so they are planar and a wall legitimately at the origin is kept.
    all_endpoints: List[Tuple[str, str, Point]] = []
    for w in wall_entities:
        eid = w.get("entity_id", "")
        if eid not in endpoints:
            continue
        start, end = endpoints[eid]
        all_endpoints.append((eid, "start", start))
        all_endpoints.append((eid, "end", end))

    opening_tol_min = tolerance * 2
    opening_tol_max = tolerance * 30

    endpoint_index = SpatialIndex(cell_size=max(16.0, opening_tol_max * 2))
    for idx, (eid, key, pt) in enumerate(all_endpoints):
        endpoint_index.insert(f"{idx}", Bounds(pt[0], pt[1], pt[0], pt[1]))

    seen_pairs: Set[Tuple[str, str]] = set()
    endpoint_heartbeat = Heartbeat(total=len(all_endpoints), callback=progress_callback, label="opening_candidates")
    for idx, (a_eid, a_key, a_pt) in enumerate(all_endpoints):
        for cand in endpoint_index.within_radius(tuple(a_pt), opening_tol_max):
            j = int(cand)
            if j == idx:
                continue
            b_eid, b_key, b_pt = all_endpoints[j]
            if a_eid == b_eid:
                continue
            pair_key = tuple(sorted([f"{a_eid}_{a_key}", f"{b_eid}_{b_key}"]))
            if pair_key in seen_pairs:
                continue
            d = _dist(a_pt, b_pt)
            if opening_tol_min < d <= opening_tol_max:
                seen_pairs.add(pair_key)
                opening_candidates.append({
                    "entity_id_a": a_eid,
                    "endpoint_a": a_key,
                    "entity_id_b": b_eid,
                    "endpoint_b": b_key,
                    "gap_distance": round(d, 4),
                    "evidence": ["near_miss_endpoint_gap"],
                })
        endpoint_heartbeat.tick()
    endpoint_heartbeat.finish()

    connected_count = sum(1 for r in relationships if r.relationship == "connected")
    parallel_count  = sum(1 for r in relationships if r.relationship == "parallel")
    perp_count      = sum(1 for r in relationships if r.relationship == "perpendicular")

    return TopologyReport(
        wall_relationships=relationships,
        connected_wall_count=connected_count,
        parallel_wall_count=parallel_count,
        perpendicular_wall_count=perp_count,
        opening_candidates=opening_candidates,
    )
