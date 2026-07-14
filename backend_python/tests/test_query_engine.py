"""Tests for Phase 20 CAD Query Engine."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from query.engine import CADQueryEngine


class TestCADQueryEngine(unittest.TestCase):
    def _write_fixture_files(self, root: Path) -> tuple[Path, Path]:
        registry_payload = {
            "entity_count": 8,
            "entities": [
                {
                    "entity_id": "wall_a",
                    "original_id": "W-A",
                    "entity_type": "WALL",
                    "geometry": {"start": [0, 0], "end": [10, 0]},
                    "properties": {},
                    "layer": "A-WALL",
                    "page": "page_001",
                    "dxf_handle": "1",
                    "provenance": {},
                },
                {
                    "entity_id": "wall_b",
                    "original_id": "W-B",
                    "entity_type": "WALL",
                    "geometry": {"start": [10, 0], "end": [10, 10]},
                    "properties": {},
                    "layer": "A-WALL",
                    "page": "page_001",
                    "dxf_handle": "2",
                    "provenance": {},
                },
                {
                    "entity_id": "wall_c",
                    "original_id": "W-C",
                    "entity_type": "WALL",
                    "geometry": {"start": [0, 10], "end": [10, 10]},
                    "properties": {},
                    "layer": "A-WALL",
                    "page": "page_001",
                    "dxf_handle": "3",
                    "provenance": {},
                },
                {
                    "entity_id": "wall_d",
                    "original_id": "W-D",
                    "entity_type": "WALL",
                    "geometry": {"start": [30, 30], "end": [35, 30]},
                    "properties": {},
                    "layer": "A-WALL",
                    "page": "page_001",
                    "dxf_handle": "4",
                    "provenance": {},
                },
                {
                    "entity_id": "door_1",
                    "original_id": "D-1",
                    "entity_type": "DOOR",
                    "geometry": {"insert": [5, 0]},
                    "properties": {},
                    "layer": "A-DOOR",
                    "page": "page_001",
                    "dxf_handle": "10",
                    "provenance": {},
                },
                {
                    "entity_id": "window_1",
                    "original_id": "N-1",
                    "entity_type": "WINDOW",
                    "geometry": {"insert": [15, 15]},
                    "properties": {},
                    "layer": "A-WINDOW",
                    "page": "page_001",
                    "dxf_handle": "11",
                    "provenance": {},
                },
                {
                    "entity_id": "dim_1",
                    "original_id": "DIM-1",
                    "entity_type": "DIMENSION",
                    "geometry": {"start": [0, 0], "end": [10, 0]},
                    "properties": {},
                    "layer": "A-ANNO-DIMS",
                    "page": "page_001",
                    "dxf_handle": "20",
                    "provenance": {},
                },
                {
                    "entity_id": "text_1",
                    "original_id": "T-1",
                    "entity_type": "TEXT",
                    "geometry": {"position": [1, 1]},
                    "properties": {},
                    "layer": "A-ANNO-TEXT",
                    "page": "page_001",
                    "dxf_handle": "21",
                    "provenance": {},
                },
            ],
        }

        graph_payload = {
            "nodes": [
                {"id": "building_001", "type": "Building", "name": "B1", "properties": {}},
                {"id": "page::page_001", "type": "Page", "name": "P1", "properties": {}},
                {"id": "room_101", "type": "Room", "name": "Room 101", "properties": {}},
                {"id": "room_102", "type": "Room", "name": "Room 102", "properties": {}},
                {"id": "wall_a", "type": "Wall", "name": "wall_a", "properties": {}},
                {"id": "wall_b", "type": "Wall", "name": "wall_b", "properties": {}},
                {"id": "wall_c", "type": "Wall", "name": "wall_c", "properties": {}},
                {"id": "wall_d", "type": "Wall", "name": "wall_d", "properties": {}},
                {"id": "door_1", "type": "Door", "name": "door_1", "properties": {}},
                {"id": "window_1", "type": "Window", "name": "window_1", "properties": {}},
                {"id": "dim_1", "type": "Dimension", "name": "dim_1", "properties": {}},
            ],
            "edges": [
                {"id": "e1", "type": "CONTAINS", "source": "building_001", "target": "page::page_001", "properties": {}},
                {"id": "e2", "type": "CONTAINS", "source": "page::page_001", "target": "room_101", "properties": {}},
                {"id": "e3", "type": "CONTAINS", "source": "page::page_001", "target": "room_102", "properties": {}},
                {"id": "e4", "type": "BOUNDARY_OF", "source": "wall_a", "target": "room_101", "properties": {}},
                {"id": "e5", "type": "BOUNDARY_OF", "source": "wall_b", "target": "room_101", "properties": {}},
                {"id": "e6", "type": "CONNECTED_TO", "source": "wall_a", "target": "wall_b", "properties": {}},
                {"id": "e7", "type": "CONNECTED_TO", "source": "wall_b", "target": "wall_c", "properties": {}},
                {"id": "e8", "type": "HAS_OPENING", "source": "wall_a", "target": "door_1", "properties": {}},
                {"id": "e9", "type": "CONTAINS", "source": "room_101", "target": "door_1", "properties": {}},
                {"id": "e10", "type": "CONTAINS", "source": "room_102", "target": "window_1", "properties": {}},
                {"id": "e11", "type": "CONTAINS", "source": "page::page_001", "target": "dim_1", "properties": {}},
            ],
            "stats": {"node_count": 11, "edge_count": 11},
        }

        registry_path = root / "entity_registry.json"
        graph_path = root / "knowledge_graph.json"
        registry_path.write_text(json.dumps(registry_payload, indent=2), encoding="utf-8")
        graph_path.write_text(json.dumps(graph_payload, indent=2), encoding="utf-8")
        return registry_path, graph_path

    def test_query_templates_return_structured_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry_path, graph_path = self._write_fixture_files(root)
            engine = CADQueryEngine(registry_path, graph_path)

            q1 = engine.execute("Find all doors.")
            self.assertEqual(q1["plan"]["intent"], "find_all_doors")
            self.assertGreaterEqual(q1["count"], 1)
            self.assertTrue(q1["stats"]["used_knowledge_graph"])
            self.assertTrue(q1["stats"]["used_entity_store"])

            q2 = engine.execute("Find all walls connected to Room 101.")
            self.assertEqual(q2["plan"]["intent"], "find_connected_walls_to_room")
            self.assertTrue(q2["stats"]["used_spatial_index"])
            self.assertEqual({r["id"] for r in q2["results"]}, {"wall_a", "wall_b", "wall_c"})

            q3 = engine.execute("Find all dimensions.")
            self.assertEqual(q3["plan"]["intent"], "find_all_dimensions")
            self.assertEqual(q3["count"], 1)
            self.assertEqual(q3["results"][0]["id"], "dim_1")

            q4 = engine.execute("Find every room without an exit.")
            self.assertEqual(q4["plan"]["intent"], "find_rooms_without_exit")
            self.assertEqual({r["id"] for r in q4["results"]}, {"room_102"})

            q5 = engine.execute("Find every wall on layer A-WALL.")
            self.assertEqual(q5["plan"]["intent"], "find_walls_on_layer")
            self.assertEqual({r["id"] for r in q5["results"]}, {"wall_a", "wall_b", "wall_c", "wall_d"})

    def test_unsupported_query(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry_path, graph_path = self._write_fixture_files(root)
            engine = CADQueryEngine(registry_path, graph_path)

            result = engine.execute("List nearest columns")
            self.assertEqual(result["plan"]["intent"], "unsupported")
            self.assertEqual(result["count"], 0)


if __name__ == "__main__":
    unittest.main()
