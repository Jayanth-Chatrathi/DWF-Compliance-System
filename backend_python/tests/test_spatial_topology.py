"""Tests for Phase 17 spatial and topological understanding."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from spatial.topology import build_spatial_model


class TestSpatialTopology(unittest.TestCase):
    def _write_page_semantic(self, path: Path) -> None:
        payload = {
            "page_count": 1,
            "pages": [
                {
                    "page_id": "page_001",
                    "page_name": "Sheet-1",
                    "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 2000, "max_y": 2000},
                    "entity_counts": {"LINE": 5, "INSERT": 1, "POINT": 2, "DIMENSION": 1},
                    "entities": [
                        {
                            "id": "wall1",
                            "primitive_type": "LINE",
                            "geometry": {"start": [0, 0], "end": [1000, 0], "centroid": [500, 0]},
                            "properties": {"semantic_type": "wall"},
                            "source": {"original_layer": "A-WALL"},
                        },
                        {
                            "id": "wall2",
                            "primitive_type": "LINE",
                            "geometry": {"start": [1000, 0], "end": [1000, 800], "centroid": [1000, 400]},
                            "properties": {"semantic_type": "wall"},
                            "source": {"original_layer": "A-WALL"},
                        },
                        {
                            "id": "wall3",
                            "primitive_type": "LINE",
                            "geometry": {"start": [1000, 800], "end": [0, 800], "centroid": [500, 800]},
                            "properties": {"semantic_type": "wall"},
                            "source": {"original_layer": "A-WALL"},
                        },
                        {
                            "id": "wall4",
                            "primitive_type": "LINE",
                            "geometry": {"start": [0, 800], "end": [0, 0], "centroid": [0, 400]},
                            "properties": {"semantic_type": "wall"},
                            "source": {"original_layer": "A-WALL"},
                        },
                        {
                            "id": "door1",
                            "primitive_type": "POINT",
                            "geometry": {"insert": [500, 10], "centroid": [500, 10]},
                            "properties": {"semantic_type": "door"},
                            "source": {"original_layer": "A-DOOR"},
                        },
                        {
                            "id": "window1",
                            "primitive_type": "POINT",
                            "geometry": {"insert": [995, 400], "centroid": [995, 400]},
                            "properties": {"semantic_type": "window"},
                            "source": {"original_layer": "A-WINDOW"},
                        },
                        {
                            "id": "furn1",
                            "primitive_type": "INSERT",
                            "geometry": {"insert": [300, 300], "centroid": [300, 300]},
                            "properties": {"semantic_type": "furniture"},
                            "source": {"original_layer": "A-FURN"},
                        },
                        {
                            "id": "sym1",
                            "primitive_type": "INSERT",
                            "geometry": {"insert": [700, 600], "centroid": [700, 600]},
                            "properties": {"semantic_type": "symbol"},
                            "source": {"original_layer": "A-SYMB"},
                        },
                        {
                            "id": "dim1",
                            "primitive_type": "DIMENSION",
                            "geometry": {
                                "text_midpoint": [500, -120],
                                "defpoint": [500, 0],
                                "reference_points": [[400, 0], [600, 0]],
                            },
                            "properties": {"measurement": 1000.0},
                            "source": {"original_layer": "DIM"},
                        },
                    ],
                }
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def test_build_spatial_model_outputs_wall_room_opening_and_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page_semantic = root / "semantic" / "page_semantic.json"
            out_model = root / "building_spatial_model.json"
            out_debug = root / "spatial_debug.json"
            self._write_page_semantic(page_semantic)

            model = build_spatial_model(page_semantic, out_model, out_debug)

            self.assertTrue(out_model.exists())
            self.assertTrue(out_debug.exists())

            wall_graph = model["wall_network"]
            self.assertEqual(len(wall_graph["nodes"]), 4)
            self.assertEqual(len(wall_graph["edges"]), 4)
            self.assertEqual(len(wall_graph["networks"]), 1)

            self.assertEqual(len(model["rooms"]), 1)
            room = model["rooms"][0]
            self.assertEqual(room["id"], "room_001")
            self.assertEqual(set(room["boundary"]), {"wall1", "wall2", "wall3", "wall4"})
            self.assertAlmostEqual(room["area"], 800000.0)

            openings = model["openings"]
            by_id = {o["entity_id"]: o for o in openings}
            self.assertIn("door1", by_id)
            self.assertIn("window1", by_id)
            self.assertIn(by_id["door1"]["wall_id"], {"wall1"})

            containment = model["spatial_containment"][0]["contains"]
            self.assertIn("door1", containment["doors"])
            self.assertIn("window1", containment["windows"])
            self.assertIn("furn1", containment["furniture"])
            self.assertIn("sym1", containment["symbols"])

            self.assertEqual(model["summary"]["mapped_dimension_count"], 1)
            dimension = model["dimension_mappings"][0]
            self.assertEqual(dimension["dimension_id"], "dim1")
            self.assertEqual(dimension["room_id"], "room_001")
            self.assertEqual(dimension["wall_id"], "wall1")
            self.assertEqual(dimension["measurement"], 1000.0)


if __name__ == "__main__":
    unittest.main()
