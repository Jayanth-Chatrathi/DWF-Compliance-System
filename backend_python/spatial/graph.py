"""Wall graph construction for Phase 17 spatial understanding."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cad.layer_classifier import classify_by_layer
from progress import Heartbeat
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

ProgressCallback = Callable[[Dict[str, Any]], None]


def build_wall_graph(
    entities: Sequence[Dict[str, Any]],
    snap_tolerance: float = 1.0,
    allow_geometry_fallback: bool = True,
    progress_callback: Optional[ProgressCallback] = None,
) -> Dict[str, Any]:
    wall_segments = _extract_wall_segments(entities)
    classification_method = "layer" if wall_segments else "none"

    # No layer/semantic signal identified ANY wall. Rather than silently reporting an
    # empty building (indistinguishable from "this drawing has no walls"), fall back to
    # treating every LINE/POLYLINE entity that isn't already claimed by another category
    # (door/window/furniture/symbol/text/dimension/hatch) as a low-confidence wall
    # candidate. This trades precision for recall specifically for drawings that don't
    # use AIA-style layer naming - see wiki/known-issues-history.md for why silently
    # returning nothing here is the worse failure mode.
    used_fallback = False
    if not wall_segments and allow_geometry_fallback:
        wall_segments = _extract_wall_segments_by_geometry_fallback(entities)
        if wall_segments:
            classification_method = "geometry_fallback"
            used_fallback = True

    nodes: List[Dict[str, Any]] = []
    node_index = _NodeIndex(snap_tolerance)
    edges: List[Dict[str, Any]] = []

    node_heartbeat = Heartbeat(total=len(wall_segments), callback=progress_callback, label="wall_graph_nodes")
    for segment in wall_segments:
        start = tuple(segment["start"])
        end = tuple(segment["end"])
        start_node = node_index.get_or_create(start, nodes)
        end_node = node_index.get_or_create(end, nodes)

        edges.append(
            {
                "id": f"edge_{len(edges) + 1:04d}",
                "wall_id": segment["entity_id"],
                "page_id": segment.get("page_id"),
                "start_node": start_node,
                "end_node": end_node,
                "start": [start[0], start[1]],
                "end": [end[0], end[1]],
                "length": round(_distance(start, end), 6),
                # Per-wall classification confidence (0.75 layer-name match,
                # 0.35 geometry_fallback guess) - carried through so room-level
                # confidence can reflect its weakest constituent wall instead
                # of a flat constant. See spatial/rooms.py detect_rooms().
                "confidence": segment.get("confidence", 0.75),
            }
        )
        node_heartbeat.tick()
    node_heartbeat.finish()

    adjacency: Dict[str, List[str]] = {node["id"]: [] for node in nodes}
    for edge in edges:
        adjacency[edge["start_node"]].append(edge["id"])
        adjacency[edge["end_node"]].append(edge["id"])

    components = _connected_components(edges, adjacency)

    return {
        "nodes": nodes,
        "edges": edges,
        "adjacency": {k: sorted(v) for k, v in adjacency.items()},
        "components": components,
        "wall_segments": wall_segments,
        "classification_method": classification_method,
        "used_geometry_fallback": used_fallback,
    }


def _extract_wall_segments(entities: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _segments_from_entities(
        (e for e in entities if _is_wall(e)),
        confidence=0.75,
        classification_method="layer",
    )


def _extract_wall_segments_by_geometry_fallback(entities: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Last-resort wall detection for drawings with no wall-identifying layer name or
    semantic_type. Any LINE/POLYLINE not already claimed by another category (door,
    window, furniture, symbol, text, dimension, hatch) is treated as a wall candidate.
    Deliberately over-inclusive (favors recall over precision) and always tagged with a
    lower confidence + explicit "geometry_fallback" provenance so downstream consumers
    (and a human reviewer) can tell this apart from a real layer-name match."""
    from .rooms import _entity_category  # local import: avoid a module-level cycle

    candidates = []
    for entity in entities:
        primitive_type = str(entity.get("primitive_type") or entity.get("type") or "").upper()
        if primitive_type not in {"LINE", "POLYLINE", "LWPOLYLINE", "ARC"}:
            continue
        if _entity_category(entity) != "other":
            continue
        candidates.append(entity)

    return _segments_from_entities(
        candidates,
        confidence=0.35,
        classification_method="geometry_fallback",
    )


def _tessellate_arc(
    center: Sequence[float],
    radius: float,
    start_angle_deg: float,
    end_angle_deg: float,
    segments_per_circle: int = 64,
) -> List[List[float]]:
    """Approximate a standalone ARC entity as a polyline of points so it can
    feed the same straight-segment wall graph as LINE/POLYLINE walls.

    Curved walls (rounded corners, bowed partitions) were previously invisible
    to wall-graph construction entirely - ARC was never in the accepted
    primitive-type set, so any wall drawn with an arc silently left a gap in
    its room's boundary, breaking closure for that whole room regardless of
    how good detect_rooms()'s topology handling is otherwise.
    """
    if radius <= 1e-9:
        return []
    sweep_deg = (end_angle_deg - start_angle_deg) % 360.0
    if sweep_deg == 0.0:
        sweep_deg = 360.0
    steps = max(4, min(128, round(segments_per_circle * sweep_deg / 360.0)))
    cx, cy = float(center[0]), float(center[1])
    points: List[List[float]] = []
    for i in range(steps + 1):
        angle = math.radians(start_angle_deg + sweep_deg * (i / steps))
        points.append([cx + radius * math.cos(angle), cy + radius * math.sin(angle)])
    return points


def _segments_from_entities(
    entities: Sequence[Dict[str, Any]],
    confidence: float,
    classification_method: str,
) -> List[Dict[str, Any]]:
    segments: List[Dict[str, Any]] = []
    for entity in entities:
        geometry = entity.get("geometry") or {}
        primitive_type = str(entity.get("primitive_type") or entity.get("type") or "").upper()
        points: List[List[float]] = []

        if primitive_type == "LINE" and geometry.get("start") and geometry.get("end"):
            points = [geometry["start"], geometry["end"]]
        elif primitive_type in {"POLYLINE", "LWPOLYLINE"}:
            vertices = geometry.get("vertices") or geometry.get("points") or []
            if isinstance(vertices, list) and len(vertices) >= 2:
                points = [[float(v[0]), float(v[1])] for v in vertices if isinstance(v, (list, tuple)) and len(v) >= 2]
        elif primitive_type == "ARC":
            center = geometry.get("center")
            radius = geometry.get("radius")
            start_angle = geometry.get("start_angle")
            end_angle = geometry.get("end_angle")
            if center and radius is not None and start_angle is not None and end_angle is not None:
                points = _tessellate_arc(center, float(radius), float(start_angle), float(end_angle))

        if len(points) < 2:
            continue

        for i in range(len(points) - 1):
            start = [round(float(points[i][0]), 6), round(float(points[i][1]), 6)]
            end = [round(float(points[i + 1][0]), 6), round(float(points[i + 1][1]), 6)]
            if start == end:
                continue
            segments.append(
                {
                    "entity_id": str(entity.get("id") or entity.get("entity_id") or f"wall_{len(segments) + 1}"),
                    "segment_id": f"seg_{len(segments) + 1:04d}",
                    "page_id": entity.get("page_id") or entity.get("source", {}).get("source_page"),
                    "start": start,
                    "end": end,
                    "confidence": confidence,
                    "classification_method": classification_method,
                }
            )
    return segments


def _is_wall(entity: Dict[str, Any]) -> bool:
    """Is this entity wall fabric?

    Layer names are resolved through the same `cad.layer_classifier` the CAD model uses,
    rather than by testing for "wall" as a substring. A substring test cannot see that
    "HATCH (WALL)" names hatching *of* walls, so the two models disagreed about the same
    12 entities on the sample -- wall fabric in `building_spatial_model.json` and HATCH in
    `cad_model.json`. One rule table, one answer.
    """
    properties = entity.get("properties") or {}
    source = entity.get("source") or {}
    layer = str(source.get("original_layer") or properties.get("layer") or "")
    semantic = str(properties.get("semantic_type") or properties.get("category") or "").lower()

    if semantic == "wall":
        return True

    if not layer:
        return False

    primitive = str(entity.get("primitive_type") or entity.get("type") or "").upper()
    if primitive not in {"LINE", "POLYLINE", "LWPOLYLINE", "ARC"}:
        return False

    layer_type, _confidence, _pattern = classify_by_layer(layer)
    return layer_type == "WALL"


class _NodeIndex:
    """SpatialIndex-backed replacement for the old O(n) linear scan per point
    insert (which made wall-graph construction O(segments^2) overall). Ties
    (multiple existing nodes within tolerance) resolve to the earliest-created
    node, matching the original scan's "first match in insertion order"
    behavior."""

    def __init__(self, tolerance: float) -> None:
        self._tolerance = max(0.0, float(tolerance))
        self._index = SpatialIndex(cell_size=max(16.0, self._tolerance * 8.0))
        self._insertion_order: Dict[str, int] = {}

    def get_or_create(self, point: Tuple[float, float], nodes: List[Dict[str, Any]]) -> str:
        candidates = self._index.within_radius(point, self._tolerance)
        if candidates:
            return min(candidates, key=lambda nid: self._insertion_order[nid])

        node_id = f"node_{len(nodes) + 1:04d}"
        nodes.append({"id": node_id, "point": [round(point[0], 6), round(point[1], 6)]})
        self._insertion_order[node_id] = len(self._insertion_order)
        self._index.insert(node_id, Bounds(point[0], point[1], point[0], point[1]))
        return node_id


def _connected_components(
    edges: Sequence[Dict[str, Any]],
    adjacency: Dict[str, List[str]],
) -> List[Dict[str, Any]]:
    """Group edges into connected wall networks via shared nodes.

    Reuses the node->edge-ids adjacency map the caller already builds (for the
    wall_network's own "adjacency" output field) instead of the previous
    explicit O(edges^2) all-pairs shared-node scan: two edges are adjacent iff
    they appear together in some node's edge list, so BFS over
    adjacency[node] directly is O(edges) total.
    """
    edge_by_id = {edge["id"]: edge for edge in edges}

    visited: set[str] = set()
    components: List[Dict[str, Any]] = []

    for edge_id in sorted(edge_by_id):
        if edge_id in visited:
            continue
        queue = [edge_id]
        group = []
        while queue:
            cur = queue.pop()
            if cur in visited:
                continue
            visited.add(cur)
            group.append(cur)
            cur_edge = edge_by_id[cur]
            neighbor_edges = set(adjacency.get(cur_edge["start_node"], [])) | set(
                adjacency.get(cur_edge["end_node"], [])
            )
            queue.extend(neighbor_edges - visited)

        wall_ids = sorted({edge_by_id[eid]["wall_id"] for eid in group})
        components.append(
            {
                "id": f"wall_network_{len(components) + 1:03d}",
                "edge_ids": sorted(group),
                "wall_ids": wall_ids,
            }
        )

    return components


def _distance(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])
