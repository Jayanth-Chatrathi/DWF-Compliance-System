"""Tests for Phase 18 relation engine."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from relations.engine import RelationEngine
from relations.graph import RelationGraph


class TestRelationEngine(unittest.TestCase):
    def _entities(self):
        return [
            {
                "id": "A",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [0, 0],
                    "end": [10, 0],
                    "angle": 0,
                    "centroid": [5, 0],
                    "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 10, "max_y": 0},
                },
            },
            {
                "id": "B",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [10, 0],
                    "end": [20, 0],
                    "angle": 0,
                    "centroid": [15, 0],
                    "bounding_box": {"min_x": 10, "min_y": 0, "max_x": 20, "max_y": 0},
                },
            },
            {
                "id": "C",
                "primitive_type": "LINE",
                "geometry": {
                    "start": [5, -5],
                    "end": [5, 5],
                    "angle": 90,
                    "centroid": [5, 0],
                    "bounding_box": {"min_x": 5, "min_y": -5, "max_x": 5, "max_y": 5},
                },
            },
            {
                "id": "D",
                "primitive_type": "POLYLINE",
                "geometry": {
                    "vertices": [[0, 0], [20, 0], [20, 20], [0, 20]],
                    "centroid": [10, 10],
                    "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 20, "max_y": 20},
                },
            },
        ]

    def test_build_graph_edges_and_benchmarks(self) -> None:
        engine = RelationEngine(endpoint_tolerance=1e-6, angular_tolerance_deg=5.0, nearby_distance=50)
        graph, stats = engine.build_graph(self._entities())

        edges = graph.to_dict()["edges"]
        edge_types = {(e["entity_a"], e["entity_b"], e["relation_type"]) for e in edges}

        self.assertIn(("A", "B", "CONNECTED"), edge_types)
        self.assertIn(("A", "B", "PARALLEL"), edge_types)
        self.assertIn(("A", "C", "PERPENDICULAR"), edge_types)
        self.assertIn(("D", "A", "CONTAINS"), edge_types)

        self.assertIn("comparisons", stats)
        self.assertIn("index_query_time_seconds", stats)
        self.assertGreaterEqual(stats["comparisons"], 1)

    def test_never_recompute_existing_edges_with_cache(self) -> None:
        engine = RelationEngine(nearby_distance=50)
        graph = RelationGraph()

        graph, first = engine.build_graph(self._entities(), existing_graph=graph)
        edge_count_first = len(graph.edges())
        graph, second = engine.build_graph(self._entities(), existing_graph=graph)

        self.assertEqual(edge_count_first, len(graph.edges()))
        self.assertEqual(second["evaluated_pairs"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "relation_graph.json"
            engine.write_graph(graph, path, second)
            self.assertTrue(path.exists())

    def test_build_graph_with_progress_emits_index_and_complete(self) -> None:
        engine = RelationEngine(nearby_distance=50)
        callbacks = []

        def _on_progress(payload):
            callbacks.append(dict(payload))

        _, stats = engine.build_graph_with_progress(self._entities(), progress_callback=_on_progress)

        self.assertGreaterEqual(len(callbacks), 2)
        phases = [str(item.get("phase")) for item in callbacks]
        self.assertIn("index_ready", phases)
        self.assertIn("complete", phases)
        self.assertIn("edge_count", stats)


if __name__ == "__main__":
    unittest.main()
