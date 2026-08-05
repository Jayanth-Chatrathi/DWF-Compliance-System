"""Tests for detect_rooms() in spatial/rooms.py.

Regression coverage for a bug where two rooms sharing a wall (a T-junction,
degree 3 at the shared wall's endpoints) caused the *entire* connected
component of walls to be discarded, undercounting real multi-room floor plans
by an order of magnitude. See wiki/known-issues-history.md / the room-count
mismatch investigation for the full story.
"""

from __future__ import annotations

import unittest

from spatial.rooms import detect_rooms


def _edge(edge_id: str, wall_id: str, start_node: str, end_node: str, start, end, page_id="page_001"):
    return {
        "id": edge_id,
        "wall_id": wall_id,
        "page_id": page_id,
        "start_node": start_node,
        "end_node": end_node,
        "start": list(start),
        "end": list(end),
    }


class TestDetectRooms(unittest.TestCase):
    def test_single_isolated_room(self) -> None:
        wall_graph = {
            "nodes": [
                {"id": "n1", "point": [0, 0]},
                {"id": "n2", "point": [1000, 0]},
                {"id": "n3", "point": [1000, 1000]},
                {"id": "n4", "point": [0, 1000]},
            ],
            "edges": [
                _edge("e1", "w1", "n1", "n2", [0, 0], [1000, 0]),
                _edge("e2", "w2", "n2", "n3", [1000, 0], [1000, 1000]),
                _edge("e3", "w3", "n3", "n4", [1000, 1000], [0, 1000]),
                _edge("e4", "w4", "n4", "n1", [0, 1000], [0, 0]),
            ],
        }

        rooms, polygons = detect_rooms(wall_graph)

        self.assertEqual(len(rooms), 1)
        self.assertAlmostEqual(rooms[0]["area"], 1_000_000.0)
        self.assertEqual(rooms[0]["boundary"], ["w1", "w2", "w3", "w4"])
        self.assertEqual(len(polygons[rooms[0]["id"]]), 5)  # closed ring

    def test_two_rooms_sharing_a_wall_are_both_detected(self) -> None:
        """The old whole-component degree-2 check discarded this entire
        network (n2 and n5 have degree 3) - zero rooms would be detected here
        even though two perfectly good closed rooms exist."""
        wall_graph = {
            "nodes": [
                {"id": "n1", "point": [0, 0]},
                {"id": "n2", "point": [1000, 0]},
                {"id": "n3", "point": [2000, 0]},
                {"id": "n4", "point": [2000, 1000]},
                {"id": "n5", "point": [1000, 1000]},
                {"id": "n6", "point": [0, 1000]},
            ],
            "edges": [
                _edge("e1", "w1", "n1", "n2", [0, 0], [1000, 0]),
                _edge("e2", "w2", "n2", "n3", [1000, 0], [2000, 0]),
                _edge("e3", "w3", "n3", "n4", [2000, 0], [2000, 1000]),
                _edge("e4", "w4", "n4", "n5", [2000, 1000], [1000, 1000]),
                _edge("e5", "w5", "n5", "n6", [1000, 1000], [0, 1000]),
                _edge("e6", "w6", "n6", "n1", [0, 1000], [0, 0]),
                _edge("e7", "w7", "n2", "n5", [1000, 0], [1000, 1000]),  # shared middle wall
            ],
        }

        rooms, polygons = detect_rooms(wall_graph)

        self.assertEqual(len(rooms), 2)
        for room in rooms:
            self.assertAlmostEqual(room["area"], 1_000_000.0)
            # The shared middle wall borders both rooms.
            self.assertIn("w7", room["boundary"])

        areas = sorted(room["area"] for room in rooms)
        self.assertAlmostEqual(areas[0], 1_000_000.0)
        self.assertAlmostEqual(areas[1], 1_000_000.0)

    def test_dangling_wall_is_ignored_not_fatal(self) -> None:
        wall_graph = {
            "nodes": [
                {"id": "n1", "point": [0, 0]},
                {"id": "n2", "point": [1000, 0]},
                {"id": "n3", "point": [1000, 1000]},
                {"id": "n4", "point": [0, 1000]},
                {"id": "n5", "point": [500, 500]},
            ],
            "edges": [
                _edge("e1", "w1", "n1", "n2", [0, 0], [1000, 0]),
                _edge("e2", "w2", "n2", "n3", [1000, 0], [1000, 1000]),
                _edge("e3", "w3", "n3", "n4", [1000, 1000], [0, 1000]),
                _edge("e4", "w4", "n4", "n1", [0, 1000], [0, 0]),
                _edge("e5", "w5", "n1", "n5", [0, 0], [500, 500]),  # stub, closes nothing
            ],
        }

        rooms, _ = detect_rooms(wall_graph)

        self.assertEqual(len(rooms), 1)
        self.assertNotIn("w5", rooms[0]["boundary"])

    def test_no_walls_detects_no_rooms(self) -> None:
        rooms, polygons = detect_rooms({"nodes": [], "edges": []})
        self.assertEqual(rooms, [])
        self.assertEqual(polygons, {})


class TestWallCavitiesAreNotRooms(unittest.TestCase):
    """A wall is two parallel lines, so the gap between them polygonizes as a valid face.

    68 of the sample drawing's 102 detected "rooms" were these: 0.021-0.086 m2 and 63-86 mm
    across, i.e. narrower than the walls drawing them.
    """

    @staticmethod
    def _rect(prefix: str, x0: float, y0: float, x1: float, y1: float):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return [
            _edge(f"{prefix}e{i}", f"{prefix}w{i}", f"{prefix}n{i}", f"{prefix}n{(i + 1) % 4}",
                  list(pts[i]), list(pts[(i + 1) % 4]))
            for i in range(4)
        ]

    def test_wall_cavity_is_rejected_and_reported(self) -> None:
        # 4000 x 100 mm: a wall cavity. Area is a respectable 0.4 m2, so only width rejects it.
        stats: dict = {}
        rooms, _ = detect_rooms({"edges": self._rect("c", 0, 0, 4000, 100)}, stats=stats)

        self.assertEqual(rooms, [])
        self.assertEqual(stats["faces_total"], 1)
        self.assertEqual(stats["faces_rejected_too_narrow"], 1)

    def test_real_room_alongside_a_cavity_survives(self) -> None:
        stats: dict = {}
        edges = self._rect("r", 0, 0, 4000, 3000) + self._rect("c", 0, 10000, 4000, 10100)
        rooms, _ = detect_rooms({"edges": edges}, stats=stats)

        self.assertEqual(len(rooms), 1)
        self.assertAlmostEqual(rooms[0]["area"], 12_000_000.0)
        self.assertEqual(stats["faces_total"], 2)
        self.assertEqual(stats["faces_rejected_too_narrow"], 1)


if __name__ == "__main__":
    unittest.main()
