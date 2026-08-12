"""Tests for Phase 18 CAD knowledge model builder and queries."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from knowledge.builder import build_knowledge_model
from knowledge.graph import BuildingKnowledgeGraph, CADKnowledgeGraph
from knowledge.query import find_adjacent_rooms, find_connected_walls, find_openings, find_room


class TestKnowledgeBuilder(unittest.TestCase):
    def _write_inputs(self, root: Path) -> tuple[Path, Path]:
        page_semantic = {
            "page_count": 1,
            "pages": [
                {
                    "page_id": "page_001",
                    "page_name": "Floor Plan",
                    "entities": [
                        {
                            "id": "wall1",
                            "primitive_type": "LINE",
                            "geometry": {"start": [0, 0], "end": [10, 0]},
                            "properties": {"semantic_type": "wall"},
                            "source": {
                                "dxf_handle": "W1",
                                "original_layer": "A-WALL",
                                "original_entity_type": "LINE",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "wall2",
                            "primitive_type": "LINE",
                            "geometry": {"start": [10, 0], "end": [10, 10]},
                            "properties": {"semantic_type": "wall"},
                            "source": {
                                "dxf_handle": "W2",
                                "original_layer": "A-WALL",
                                "original_entity_type": "LINE",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "wall3",
                            "primitive_type": "LINE",
                            "geometry": {"start": [10, 10], "end": [0, 10]},
                            "properties": {"semantic_type": "wall"},
                            "source": {
                                "dxf_handle": "W3",
                                "original_layer": "A-WALL",
                                "original_entity_type": "LINE",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "wall4",
                            "primitive_type": "LINE",
                            "geometry": {"start": [0, 10], "end": [0, 0]},
                            "properties": {"semantic_type": "wall"},
                            "source": {
                                "dxf_handle": "W4",
                                "original_layer": "A-WALL",
                                "original_entity_type": "LINE",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "door1",
                            "primitive_type": "POINT",
                            "geometry": {"insert": [5, 0]},
                            "properties": {"semantic_type": "door"},
                            "source": {
                                "dxf_handle": "D1",
                                "original_layer": "A-DOOR",
                                "original_entity_type": "POINT",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "window1",
                            "primitive_type": "POINT",
                            "geometry": {"insert": [10, 5]},
                            "properties": {"semantic_type": "window"},
                            "source": {
                                "dxf_handle": "N1",
                                "original_layer": "A-WINDOW",
                                "original_entity_type": "POINT",
                                "source_page": "Floor Plan",
                            },
                        },
                        {
                            "id": "sym1",
                            "primitive_type": "INSERT",
                            "geometry": {"insert": [2, 2]},
                            "properties": {"semantic_type": "symbol"},
                            "source": {
                                "dxf_handle": "S1",
                                "original_layer": "A-SYMB",
                                "original_entity_type": "INSERT",
                                "source_page": "Floor Plan",
                            },
                        },
                    ],
                }
            ],
        }

        spatial_model = {
            "source": "semantic/page_semantic.json",
            "wall_network": {
                "nodes": [
                    {"id": "node_0001", "point": [0, 0]},
                    {"id": "node_0002", "point": [10, 0]},
                    {"id": "node_0003", "point": [10, 10]},
                    {"id": "node_0004", "point": [0, 10]},
                ],
                "edges": [
                    {"id": "e1", "wall_id": "wall1", "start_node": "node_0001", "end_node": "node_0002", "start": [0, 0], "end": [10, 0]},
                    {"id": "e2", "wall_id": "wall2", "start_node": "node_0002", "end_node": "node_0003", "start": [10, 0], "end": [10, 10]},
                    {"id": "e3", "wall_id": "wall3", "start_node": "node_0003", "end_node": "node_0004", "start": [10, 10], "end": [0, 10]},
                    {"id": "e4", "wall_id": "wall4", "start_node": "node_0004", "end_node": "node_0001", "start": [0, 10], "end": [0, 0]},
                ],
                "networks": [{"id": "wall_network_001", "wall_ids": ["wall1", "wall2", "wall3", "wall4"]}],
            },
            "rooms": [
                {
                    "id": "room_001",
                    "boundary": ["wall1", "wall2", "wall3", "wall4"],
                    "area": 100.0,
                    "centroid": [5.0, 5.0],
                    "page_id": "page_001",
                }
            ],
            "openings": [
                {"entity_id": "door1", "type": "door", "wall_id": "wall1", "distance": 2.0, "page_id": "page_001"},
                {"entity_id": "window1", "type": "window", "wall_id": "wall2", "distance": 2.0, "page_id": "page_001"},
            ],
            "spatial_containment": [
                {
                    "room_id": "room_001",
                    "contains": {
                        "doors": ["door1"],
                        "windows": ["window1"],
                        "furniture": [],
                        "symbols": ["sym1"],
                    },
                }
            ],
            "dimension_mappings": [
                {
                    "dimension_id": "dim1",
                    "room_id": "room_001",
                    "wall_id": "wall1",
                    "measurement": 10.0,
                    "distance": 0.0,
                    "confidence": 0.95,
                }
            ],
            "summary": {
                "wall_node_count": 4,
                "wall_edge_count": 4,
                "wall_network_count": 1,
                "room_count": 1,
                "opening_count": 2,
            },
        }

        spatial_path = root / "building_spatial_model.json"
        semantic_path = root / "semantic" / "page_semantic.json"
        semantic_path.parent.mkdir(parents=True, exist_ok=True)
        spatial_path.write_text(json.dumps(spatial_model, indent=2), encoding="utf-8")
        semantic_path.write_text(json.dumps(page_semantic, indent=2), encoding="utf-8")
        return spatial_path, semantic_path

    def test_builds_hierarchical_model_with_provenance_and_confidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spatial_path, semantic_path = self._write_inputs(root)
            out_path = root / "building_knowledge_model.json"

            model = build_knowledge_model(spatial_path, semantic_path, out_path)

            self.assertTrue(out_path.exists())
            pages = model["building"]["pages"]
            self.assertEqual(len(pages), 1)
            self.assertEqual(pages[0]["name"], "Floor Plan")

            rooms = pages[0]["rooms"]
            self.assertEqual(len(rooms), 1)
            room = rooms[0]
            self.assertEqual(room["id"], "room_001")
            self.assertEqual(len(room["wall_ids"]), 4)
            self.assertEqual(len(room["door_ids"]), 1)
            self.assertEqual(len(room["window_ids"]), 1)
            self.assertEqual(len(room["annotation_ids"]), 1)
            self.assertEqual(room["dimension_ids"], ["dim1"])

            self.assertIn("knowledge_graph", model)
            kg = model["knowledge_graph"]
            self.assertIn("nodes", kg)
            self.assertIn("edges", kg)
            self.assertIn("stats", kg)
            self.assertGreater(kg["stats"]["node_count"], 0)
            self.assertGreater(kg["stats"]["edge_count"], 0)
            dimension_edges = [edge for edge in kg["edges"] if edge["source"] == "dim1"]
            self.assertEqual({edge["type"] for edge in dimension_edges}, {"ANNOTATES", "MEASURES"})

            self.assertTrue((root / "knowledge_graph.json").exists())

    def test_supports_query_relationships(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spatial_path, semantic_path = self._write_inputs(root)
            out_path = root / "building_knowledge_model.json"
            model = build_knowledge_model(spatial_path, semantic_path, out_path)

            graph = BuildingKnowledgeGraph(model)
            walls = graph.walls_defining_room("room_001")
            self.assertEqual(len(walls), 4)
            self.assertEqual(walls[0]["id"], "wall1")

            doors = graph.doors_in_room("room_001")
            self.assertEqual(len(doors), 1)
            self.assertEqual(doors[0]["id"], "door1")

            rooms_with_windows = graph.rooms_with_windows()
            self.assertEqual(len(rooms_with_windows), 1)
            self.assertEqual(rooms_with_windows[0]["id"], "room_001")

            q = graph.query("Which rooms have windows?")
            self.assertEqual(q["type"], "rooms_with_windows")
            self.assertEqual(len(q["results"]), 1)

    def test_page_entity_count_reads_the_producers_entity_ids_key(self) -> None:
        """page_semantic.json writes "entity_ids", not "entities".

        The builder used to read `page_raw["entities"]`, a key
        process_dwg._write_page_semantic never emits, so every page in every
        real run reported page_entity_count == 0 (13,525 entities on the
        sample job). The fixture above uses the legacy "entities" shape, so
        only a producer-shaped page catches the regression.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spatial_path, semantic_path = self._write_inputs(root)

            page_semantic = json.loads(semantic_path.read_text(encoding="utf-8"))
            page = page_semantic["pages"][0]
            # Restate the page exactly as _write_page_semantic writes it.
            entity_ids = [entity["id"] for entity in page.pop("entities")]
            page["entity_ids"] = entity_ids
            page["entity_counts"] = {"LINE": 4, "POINT": 2, "INSERT": 1}
            semantic_path.write_text(json.dumps(page_semantic, indent=2), encoding="utf-8")

            model = build_knowledge_model(
                spatial_path, semantic_path, root / "building_knowledge_model.json"
            )

            provenance = model["building"]["pages"][0]["provenance"]
            self.assertEqual(provenance["page_entity_count"], len(entity_ids))
            self.assertEqual(provenance["page_entity_count"], 7)

    def test_page_entity_count_falls_back_to_entity_counts(self) -> None:
        """A page carrying only the per-type tally still reports a real total."""
        from knowledge.builder import _page_entity_count

        self.assertEqual(_page_entity_count({"entity_ids": ["a", "b"]}), 2)
        self.assertEqual(_page_entity_count({"entities": [{}, {}, {}]}), 3)
        self.assertEqual(_page_entity_count({"entity_counts": {"LINE": 10, "ARC": 5}}), 15)
        self.assertEqual(_page_entity_count({}), 0)

    def test_phase19_graph_traversal_and_query_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spatial_path, semantic_path = self._write_inputs(root)
            out_path = root / "building_knowledge_model.json"
            model = build_knowledge_model(spatial_path, semantic_path, out_path)

            graph = CADKnowledgeGraph(model)
            room = find_room(graph, "room_001")
            self.assertIsNotNone(room)
            self.assertEqual(room["type"], "Room")

            openings = find_openings(graph, "room_001")
            opening_ids = {node["id"] for node in openings}
            self.assertIn("door1", opening_ids)
            self.assertIn("window1", opening_ids)

            connected = find_connected_walls(graph, "wall1")
            connected_ids = {node["id"] for node in connected}
            self.assertIn("wall2", connected_ids)
            self.assertIn("wall4", connected_ids)

            adjacent = find_adjacent_rooms(graph, "room_001")
            self.assertEqual(adjacent, [])

            traversal = graph.traverse("room_001", max_depth=2)
            self.assertEqual(traversal["start"], "room_001")
            self.assertGreaterEqual(len(traversal["nodes"]), 2)


if __name__ == "__main__":
    unittest.main()
