"""Regression tests to ensure optimized RelationEngine preserves exact legacy outputs."""

from __future__ import annotations

import unittest
from typing import Any, Dict, Iterable, List, Set, Tuple

from relations.engine import RelationEngine
from relations.evaluators import (
    entity_bounds,
    evaluate_connected,
    evaluate_intersects,
    evaluate_near,
    evaluate_overlaps,
    evaluate_parallel,
    evaluate_perpendicular,
)
from relations.graph import RelationEdge, RelationGraph
from spatial.index import SpatialIndex
from spatial.search import intersecting_candidates


class _LegacyReferenceEngine:
    """Reference implementation matching the pre-optimization algorithm."""

    def __init__(self, endpoint_tolerance: float = 1e-6, angular_tolerance_deg: float = 5.0, nearby_distance: float = 500.0) -> None:
        self.endpoint_tolerance = endpoint_tolerance
        self.angular_tolerance_deg = angular_tolerance_deg
        self.nearby_distance = nearby_distance
        self._pair_cache: Set[Tuple[str, str]] = set()
        self._edge_cache: Set[Tuple[str, str, str]] = set()

    def build_graph(self, entities: Iterable[Dict[str, Any]]) -> RelationGraph:
        graph = RelationGraph()
        entity_map: Dict[str, Dict[str, Any]] = {}
        bounds_map = {}
        index = SpatialIndex(cell_size=max(16.0, self.nearby_distance / 2.0), backend="grid")

        for entity in entities:
            entity_id = str(entity.get("id") or "")
            if not entity_id:
                continue
            bounds = entity_bounds(entity)
            if bounds is None:
                continue
            entity_map[entity_id] = entity
            bounds_map[entity_id] = bounds
            index.insert(entity_id, bounds)

        for entity_id in sorted(entity_map.keys()):
            query_bounds = bounds_map[entity_id].expanded(self.nearby_distance)
            for cand_id in intersecting_candidates(index, query_bounds, self_id=entity_id):
                if cand_id <= entity_id:
                    continue
                pair = (entity_id, cand_id)
                if pair in self._pair_cache:
                    continue
                self._pair_cache.add(pair)

                a = entity_map[entity_id]
                b = entity_map[cand_id]
                a_bounds = bounds_map[entity_id]
                b_bounds = bounds_map[cand_id]

                self._evaluate_pair(graph, a, b, a_bounds, b_bounds)

        return graph

    def _evaluate_pair(self, graph: RelationGraph, a: Dict[str, Any], b: Dict[str, Any], a_bounds, b_bounds) -> None:
        a_id = str(a.get("id"))
        b_id = str(b.get("id"))

        checks = [
            ("CONNECTED", evaluate_connected(a, b, self.endpoint_tolerance)),
            ("INTERSECTS", evaluate_intersects(a, b, a_bounds, b_bounds)),
            ("PARALLEL", evaluate_parallel(a, b, self.angular_tolerance_deg)),
            ("PERPENDICULAR", evaluate_perpendicular(a, b, self.angular_tolerance_deg)),
            ("NEAR", evaluate_near(a, b, self.nearby_distance)),
            ("OVERLAPS", evaluate_overlaps(a_bounds, b_bounds)),
        ]

        for rel_type, result in checks:
            matched, confidence, evidence = result
            if not matched:
                continue
            key = self._edge_key(a_id, b_id, rel_type)
            if key in self._edge_cache or graph.has_edge(a_id, b_id, rel_type):
                continue
            self._edge_cache.add(key)
            graph.add_edge(
                RelationEdge(
                    entity_a=a_id,
                    entity_b=b_id,
                    relation_type=rel_type,
                    confidence=confidence,
                    evidence=list(evidence),
                )
            )

        if a_bounds.contains(b_bounds):
            key = self._edge_key(a_id, b_id, "CONTAINS")
            if key not in self._edge_cache and not graph.has_edge(a_id, b_id, "CONTAINS"):
                self._edge_cache.add(key)
                graph.add_edge(
                    RelationEdge(
                        entity_a=a_id,
                        entity_b=b_id,
                        relation_type="CONTAINS",
                        confidence=0.85,
                        evidence=["bounding_box_contains"],
                    )
                )
        elif b_bounds.contains(a_bounds):
            key = self._edge_key(b_id, a_id, "CONTAINS")
            if key not in self._edge_cache and not graph.has_edge(b_id, a_id, "CONTAINS"):
                self._edge_cache.add(key)
                graph.add_edge(
                    RelationEdge(
                        entity_a=b_id,
                        entity_b=a_id,
                        relation_type="CONTAINS",
                        confidence=0.85,
                        evidence=["bounding_box_contains"],
                    )
                )

    def _edge_key(self, a_id: str, b_id: str, rel_type: str) -> Tuple[str, str, str]:
        rel = rel_type.upper()
        if rel == "CONTAINS":
            return (a_id, b_id, rel)
        a, b = sorted([a_id, b_id])
        return (a, b, rel)


class TestRelationEngineRegression(unittest.TestCase):
    def _fixture_entities(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": "A",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [0, 0],
                    "end": [40, 0],
                    "angle": 0,
                    "centroid": [20, 0],
                    "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 40, "max_y": 0},
                },
            },
            {
                "id": "B",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [40, 0],
                    "end": [80, 0],
                    "angle": 0,
                    "centroid": [60, 0],
                    "bounding_box": {"min_x": 40, "min_y": 0, "max_x": 80, "max_y": 0},
                },
            },
            {
                "id": "C",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [20, -20],
                    "end": [20, 20],
                    "angle": 90,
                    "centroid": [20, 0],
                    "bounding_box": {"min_x": 20, "min_y": -20, "max_x": 20, "max_y": 20},
                },
            },
            {
                "id": "D",
                "primitive_type": "POLYLINE",
                "geometry": {
                    "vertices": [[0, 0], [80, 0], [80, 60], [0, 60]],
                    "centroid": [40, 30],
                    "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 80, "max_y": 60},
                },
            },
            {
                "id": "E",
                "primitive_type": "CIRCLE",
                "geometry": {
                    "center": [20, 0],
                    "centroid": [20, 0],
                    "bounding_box": {"min_x": 15, "min_y": -5, "max_x": 25, "max_y": 5},
                },
            },
            {
                "id": "F",
                "primitive_type": "SPLINE",
                "geometry": {
                    "vertices": [[5, 5], [15, 8], [30, 7]],
                    "centroid": [16.67, 6.67],
                    "bounding_box": {"min_x": 5, "min_y": 5, "max_x": 30, "max_y": 8},
                },
            },
        ]

    def _normalize_edges(self, graph: RelationGraph) -> Set[Tuple[str, str, str, float, Tuple[str, ...]]]:
        normalized: Set[Tuple[str, str, str, float, Tuple[str, ...]]] = set()
        for edge in graph.edges():
            normalized.add(
                (
                    str(edge.entity_a),
                    str(edge.entity_b),
                    str(edge.relation_type),
                    round(float(edge.confidence), 6),
                    tuple(edge.evidence),
                )
            )
        return normalized

    def test_optimized_engine_matches_legacy_reference_exactly(self) -> None:
        entities = self._fixture_entities()

        reference_graph = _LegacyReferenceEngine(nearby_distance=75).build_graph(entities)
        optimized_graph, _ = RelationEngine(nearby_distance=75).build_graph(entities)

        ref_edges = self._normalize_edges(reference_graph)
        opt_edges = self._normalize_edges(optimized_graph)

        self.assertEqual(len(ref_edges), len(opt_edges))
        self.assertEqual(ref_edges, opt_edges)


if __name__ == "__main__":
    unittest.main()
