"""Wall graph construction for Phase 17 spatial understanding."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple


def build_wall_graph(
    entities: Sequence[Dict[str, Any]],
    snap_tolerance: float = 1.0,
    allow_geometry_fallback: bool = True,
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
    node_points: List[Tuple[float, float]] = []
    edges: List[Dict[str, Any]] = []

    for segment in wall_segments:
        start = tuple(segment["start"])
        end = tuple(segment["end"])
        start_node = _get_or_create_node(start, nodes, node_points, snap_tolerance)
        end_node = _get_or_create_node(end, nodes, node_points, snap_tolerance)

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
            }
        )

    adjacency: Dict[str, List[str]] = {node["id"]: [] for node in nodes}
    for edge in edges:
        adjacency[edge["start_node"]].append(edge["id"])
        adjacency[edge["end_node"]].append(edge["id"])

    components = _connected_components(edges)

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
        if primitive_type not in {"LINE", "POLYLINE", "LWPOLYLINE"}:
            continue
        if _entity_category(entity) != "other":
            continue
        candidates.append(entity)

    return _segments_from_entities(
        candidates,
        confidence=0.35,
        classification_method="geometry_fallback",
    )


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
    properties = entity.get("properties") or {}
    source = entity.get("source") or {}
    layer = str(source.get("original_layer") or properties.get("layer") or "").lower()
    semantic = str(properties.get("semantic_type") or properties.get("category") or "").lower()

    if semantic == "wall":
        return True

    if "wall" in layer:
        primitive = str(entity.get("primitive_type") or entity.get("type") or "").upper()
        return primitive in {"LINE", "POLYLINE", "LWPOLYLINE"}

    return False


def _get_or_create_node(
    point: Tuple[float, float],
    nodes: List[Dict[str, Any]],
    node_points: List[Tuple[float, float]],
    tolerance: float,
) -> str:
    for idx, existing in enumerate(node_points):
        if _distance(point, existing) <= tolerance:
            return nodes[idx]["id"]

    node_id = f"node_{len(nodes) + 1:04d}"
    nodes.append({"id": node_id, "point": [round(point[0], 6), round(point[1], 6)]})
    node_points.append(point)
    return node_id


def _connected_components(edges: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    edge_by_id = {edge["id"]: edge for edge in edges}
    neighbors: Dict[str, List[str]] = {edge["id"]: [] for edge in edges}

    for a in edges:
        for b in edges:
            if a["id"] == b["id"]:
                continue
            if (
                a["start_node"] in {b["start_node"], b["end_node"]}
                or a["end_node"] in {b["start_node"], b["end_node"]}
            ):
                neighbors[a["id"]].append(b["id"])

    visited = set()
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
            queue.extend(neighbors[cur])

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
