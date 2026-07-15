"""Relationship detection utilities for normalized geometry entities."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Set

from relations.engine import RelationEngine

ProgressCallback = Callable[[str, Dict[str, Any]], None]


def _emit(callback: ProgressCallback | None, name: str, details: Dict[str, Any]) -> None:
    if callback is None:
        return
    callback(name, details)


_TYPE_TO_KEYS = {
    "CONNECTED": ("connected_to", "connected_to"),
    "INTERSECTS": ("nearby", "nearby"),
    "CONTAINS": ("contains", "contained_by"),
    "PARALLEL": ("parallel_to", "parallel_to"),
    "PERPENDICULAR": ("perpendicular_to", "perpendicular_to"),
    "NEAR": ("nearby", "nearby"),
    "OVERLAPS": ("nearby", "nearby"),
}


def apply_relationships(
    entities: List[Dict[str, Any]],
    # See relations.engine.RelationEngine for why 1e-3 (not 1e-6) is the default.
    endpoint_tolerance: float = 1e-3,
    angular_tolerance_deg: float = 5.0,
    nearby_distance: float = 500.0,
    spatial_index_backend: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> None:
    _emit(progress_callback, "Relationship detection started", {"entities": len(entities)})

    engine = RelationEngine(
        endpoint_tolerance=endpoint_tolerance,
        angular_tolerance_deg=angular_tolerance_deg,
        nearby_distance=nearby_distance,
        spatial_index_backend=spatial_index_backend,
    )
    graph, benchmarks = engine.build_graph(entities)

    rel_map: Dict[str, Dict[str, Set[str]]] = {}
    for entity in entities:
        entity_id = str(entity.get("id") or "")
        rel_map[entity_id] = {
            "connected_to": set(),
            "nearby": set(),
            "parallel_to": set(),
            "perpendicular_to": set(),
            "contains": set(),
            "contained_by": set(),
        }

    for edge in graph.edges():
        a = edge.entity_a
        b = edge.entity_b
        k = edge.relation_type.upper()
        left_key, right_key = _TYPE_TO_KEYS.get(k, ("nearby", "nearby"))

        if a in rel_map and b in rel_map:
            rel_map[a][left_key].add(b)
            rel_map[b][right_key].add(a)

    for entity in entities:
        entity_id = str(entity.get("id") or "")
        rels = rel_map.get(entity_id) or {}
        entity["relationships"] = {k: sorted(v) for k, v in rels.items()}

    _emit(progress_callback, "Relationship benchmark statistics", benchmarks)
    _emit(progress_callback, "Relationship detection finished", {"entities": len(entities), **benchmarks})
