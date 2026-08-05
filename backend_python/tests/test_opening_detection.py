"""Tests for detect_openings() in spatial/rooms.py.

Regression coverage for counting *pen strokes* instead of openings: a door is placed as a block
and exploded into leaf/swing/jamb primitives long before this stage sees it, so one placed door
symbol on the sample drawing arrived as ~93 separate door entities. 34 placed doors were reported
as 813, and the chat assistant quoted that figure verbatim.
"""

from __future__ import annotations

import unittest

from spatial.rooms import detect_openings


def _wall(entity_id: str, start, end):
    return {"entity_id": entity_id, "start": list(start), "end": list(end)}


def _prim(entity_id: str, layer: str, x: float, y: float, insert_handle: str = "", block: str = ""):
    """One exploded primitive, as a zero-length LINE at (x, y)."""
    properties = {}
    if insert_handle:
        properties = {"insert_handle": insert_handle, "expanded_from_block": block}
    return {
        "id": entity_id,
        "primitive_type": "LINE",
        "geometry": {"start": [x, y], "end": [x, y]},
        "properties": properties,
        "source": {"original_layer": layer},
        "page_id": "page_001",
    }


# One wall along y=0, and a 200 mm matching threshold so placement geometry is the only variable.
WALLS = [_wall("wall1", (0, 0), (5000, 0))]


class TestOneOpeningPerPlacedSymbol(unittest.TestCase):
    def test_many_primitives_of_one_symbol_are_one_opening(self) -> None:
        entities = [
            _prim(f"d{i}", "A-Door", 1000 + i, 10, insert_handle="H1", block="DOOR-A1")
            for i in range(40)
        ]

        openings, unmatched = detect_openings(entities, WALLS, threshold=200.0)

        self.assertEqual(len(openings), 1)
        self.assertEqual(openings[0]["type"], "door")
        self.assertEqual(openings[0]["wall_id"], "wall1")
        self.assertEqual(openings[0]["placement"]["primitive_count"], 40)
        self.assertEqual(openings[0]["placement"]["method"], "block_placement")
        self.assertEqual(unmatched, [])

    def test_two_placements_of_the_same_block_stay_separate(self) -> None:
        entities = (
            [_prim(f"a{i}", "A-Door", 1000 + i, 10, "H1", "DOOR-A1") for i in range(5)]
            + [_prim(f"b{i}", "A-Door", 3000 + i, 10, "H2", "DOOR-A1") for i in range(5)]
        )

        openings, _ = detect_openings(entities, WALLS, threshold=200.0)

        self.assertEqual(len(openings), 2)
        self.assertEqual(
            sorted(o["placement"]["insert_handle"] for o in openings), ["H1", "H2"]
        )

    def test_symbol_matches_on_its_nearest_primitive_not_its_centroid(self) -> None:
        """A door's centroid sits in the middle of its swing, metres off the wall; its leaf is
        on the wall. Matching the centroid loses the door."""
        entities = [
            _prim("leaf", "A-Door", 1000, 10, "H1", "DOOR-A1"),      # on the wall
            _prim("swing", "A-Door", 1000, 3000, "H1", "DOOR-A1"),   # far from it
        ]

        openings, unmatched = detect_openings(entities, WALLS, threshold=200.0)

        self.assertEqual(len(openings), 1)
        self.assertEqual(unmatched, [])


class TestDepictionLineworkIsNotAnOpening(unittest.TestCase):
    def test_loose_linework_is_excluded_when_the_drawing_places_symbols(self) -> None:
        """Elevation/section glazing drawn directly is a depiction of an opening, not another one."""
        entities = [
            _prim("placed", "WINDOW", 1000, 10, "H1", "WIN-A1"),
            _prim("elev1", "WINDOW", 2000, 10),
            _prim("elev2", "WINDOW", 2500, 10),
        ]

        openings, unmatched = detect_openings(entities, WALLS, threshold=200.0)

        self.assertEqual(len(openings), 1)
        self.assertEqual(openings[0]["placement"]["insert_handle"], "H1")
        self.assertEqual(
            sorted(u["entity_id"] for u in unmatched if u["reason"] == "no_placement_provenance"),
            ["elev1", "elev2"],
        )

    def test_a_drawing_with_no_placements_falls_back_to_primitives(self) -> None:
        """Not every drawing uses blocks - excluding loose linework unconditionally would report
        an empty building. Mirrors build_wall_graph's geometry fallback."""
        entities = [_prim("door1", "A-Door", 1000, 10), _prim("door2", "A-Door", 3000, 10)]

        openings, unmatched = detect_openings(entities, WALLS, threshold=200.0)

        self.assertEqual(len(openings), 2)
        self.assertEqual({o["placement"]["method"] for o in openings}, {"primitive_fallback"})
        self.assertEqual(unmatched, [])

    def test_fallback_is_per_category(self) -> None:
        """Doors placed as blocks, windows drawn loose: the windows still get counted."""
        entities = [
            _prim("d1", "A-Door", 1000, 10, "H1", "DOOR-A1"),
            _prim("d2", "A-Door", 1100, 10, "H1", "DOOR-A1"),
            _prim("w1", "WINDOW", 3000, 10),
        ]

        openings, _ = detect_openings(entities, WALLS, threshold=200.0)

        by_type = {o["type"]: o for o in openings}
        self.assertEqual(set(by_type), {"door", "window"})
        self.assertEqual(by_type["door"]["placement"]["method"], "block_placement")
        self.assertEqual(by_type["window"]["placement"]["method"], "primitive_fallback")


if __name__ == "__main__":
    unittest.main()
