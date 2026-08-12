"""Tests for vlm/spatial_merger.py and spatial/rooms.apply_vlm_hints()."""
from __future__ import annotations

import unittest
from typing import Any, List, Optional, Tuple

from vlm.spatial_merger import (
    VLMRoomHint,
    _bbox_to_polygon,
    _compute_centroid,
    _find_text_entity,
    _index_text_entities,
    _merge_confidence,
    _normalise_label,
    merge_vlm_hints,
)
from vlm.room_detector import RawVLMDetection
from spatial.rooms import apply_vlm_hints


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _text_entity(
    entity_id: str,
    text: str,
    x: float,
    y: float,
) -> dict:
    return {
        "id": entity_id,
        "primitive_type": "TEXT",
        "text_content": text,
        "geometry": {"insert": [x, y]},
    }


def _raw_det(
    label: str,
    cad_bbox: Tuple[float, float, float, float],
    confidence: float = 0.8,
    area_text: Optional[str] = None,
) -> RawVLMDetection:
    return RawVLMDetection(
        label=label,
        cad_bbox=cad_bbox,
        area_text=area_text,
        confidence=confidence,
        source_tile="tile_0_0.png",
    )


def _vlm_hint(
    label: str,
    room_id: Optional[str],
    polygon: List[List[float]],
    centroid: List[float],
    confidence: float,
    page_id: str = "page_001",
    area_text: Optional[str] = None,
) -> VLMRoomHint:
    return VLMRoomHint(
        label=label,
        room_id=room_id,
        polygon=polygon,
        centroid=centroid,
        matched_text_entity_id=None,
        area_text=area_text,
        confidence=confidence,
        vlm_confidence=confidence,
        is_synthetic_polygon=room_id is None,
        page_id=page_id,
    )


# ---------------------------------------------------------------------------
# Tests: internal helpers
# ---------------------------------------------------------------------------


class TestNormaliseLabel(unittest.TestCase):
    def test_lowercases_and_strips_punctuation(self) -> None:
        self.assertEqual(_normalise_label("SHOP-01"), "shop01")
        self.assertEqual(_normalise_label("Toilet (Main)"), "toiletmain")
        self.assertEqual(_normalise_label(""), "")


class TestIndexTextEntities(unittest.TestCase):
    def test_indexes_text_entity(self) -> None:
        entity = _text_entity("e001", "SHOP-01", 5000.0, 3000.0)
        indexed = _index_text_entities([entity])
        self.assertEqual(len(indexed), 1)
        self.assertEqual(indexed[0]["entity_id"], "e001")
        self.assertAlmostEqual(indexed[0]["x"], 5000.0)

    def test_skips_non_text_entities(self) -> None:
        wall = {"id": "w001", "primitive_type": "LINE", "text_content": "", "geometry": {}}
        indexed = _index_text_entities([wall])
        self.assertEqual(indexed, [])

    def test_skips_empty_text(self) -> None:
        entity = {
            "id": "e002",
            "primitive_type": "TEXT",
            "text_content": "",
            "geometry": {"insert": [100.0, 100.0]},
        }
        self.assertEqual(_index_text_entities([entity]), [])


class TestFindTextEntity(unittest.TestCase):
    def test_finds_matching_entity_inside_bbox(self) -> None:
        entity = _text_entity("e001", "SHOP-01", 5000.0, 3000.0)
        indexed = _index_text_entities([entity])
        result = _find_text_entity("SHOP-01", (0.0, 0.0, 10000.0, 10000.0), indexed)
        self.assertEqual(result, "e001")

    def test_returns_none_when_label_mismatch(self) -> None:
        entity = _text_entity("e001", "SHOP-01", 5000.0, 3000.0)
        indexed = _index_text_entities([entity])
        result = _find_text_entity("TOILET", (0.0, 0.0, 10000.0, 10000.0), indexed)
        self.assertIsNone(result)

    def test_returns_none_when_entity_outside_bbox(self) -> None:
        entity = _text_entity("e001", "SHOP-01", 50000.0, 50000.0)
        indexed = _index_text_entities([entity])
        result = _find_text_entity("SHOP-01", (0.0, 0.0, 10000.0, 10000.0), indexed)
        self.assertIsNone(result)

    def test_case_insensitive_match(self) -> None:
        entity = _text_entity("e001", "shop-01", 5000.0, 3000.0)
        indexed = _index_text_entities([entity])
        result = _find_text_entity("SHOP-01", (0.0, 0.0, 10000.0, 10000.0), indexed)
        self.assertEqual(result, "e001")


class TestMergeConfidence(unittest.TestCase):
    def test_both_signals_boost(self) -> None:
        c = _merge_confidence(0.8, text_matched=True, geom_matched=True)
        self.assertGreater(c, 0.8)

    def test_no_signals_penalises(self) -> None:
        c = _merge_confidence(0.8, text_matched=False, geom_matched=False)
        self.assertLess(c, 0.8)

    def test_capped_at_1(self) -> None:
        c = _merge_confidence(1.0, text_matched=True, geom_matched=True)
        self.assertLessEqual(c, 1.0)


class TestBboxToPolygon(unittest.TestCase):
    def test_produces_closed_ring(self) -> None:
        poly = _bbox_to_polygon((0.0, 0.0, 1000.0, 2000.0))
        self.assertEqual(poly[0], poly[-1])  # closed
        self.assertEqual(len(poly), 5)

    def test_corners_are_correct(self) -> None:
        poly = _bbox_to_polygon((100.0, 200.0, 500.0, 800.0))
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        self.assertAlmostEqual(min(xs), 100.0)
        self.assertAlmostEqual(max(xs), 500.0)
        self.assertAlmostEqual(min(ys), 200.0)
        self.assertAlmostEqual(max(ys), 800.0)


class TestComputeCentroid(unittest.TestCase):
    def test_centroid_of_square(self) -> None:
        poly = [[0, 0], [1000, 0], [1000, 1000], [0, 1000], [0, 0]]
        c = _compute_centroid(poly)
        self.assertAlmostEqual(c[0], 400.0, places=0)  # mean of 5 pts
        self.assertAlmostEqual(c[1], 400.0, places=0)


# ---------------------------------------------------------------------------
# Tests: merge_vlm_hints (integration)
# ---------------------------------------------------------------------------


class TestMergeVlmHints(unittest.TestCase):
    def test_returns_empty_when_no_detections(self) -> None:
        result = merge_vlm_hints([], [], {}, [], "page_001")
        self.assertEqual(result, [])

    def test_synthesises_hint_with_text_match(self) -> None:
        entity = _text_entity("e001", "SHOP-01", 5000.0, 5000.0)
        det = _raw_det("SHOP-01", (0.0, 0.0, 10000.0, 10000.0), confidence=0.85)
        hints = merge_vlm_hints([det], [], {}, [entity], "page_001")
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0].label, "SHOP-01")
        self.assertEqual(hints[0].matched_text_entity_id, "e001")

    def test_returns_hint_without_text_match(self) -> None:
        det = _raw_det("SHOP-02", (0.0, 0.0, 5000.0, 5000.0), confidence=0.7)
        hints = merge_vlm_hints([det], [], {}, [], "page_001")
        self.assertEqual(len(hints), 1)
        self.assertIsNone(hints[0].matched_text_entity_id)

    def test_matches_existing_room_polygon(self) -> None:
        room = {
            "id": "room_001",
            "centroid": [5000.0, 5000.0],
            "boundary": ["w1"],
            "area": 1e8,
            "confidence": 0.9,
            "page_id": "page_001",
        }
        poly = [[0.0, 0.0], [10000.0, 0.0], [10000.0, 10000.0], [0.0, 10000.0], [0.0, 0.0]]
        det = _raw_det("SHOP-01", (1000.0, 1000.0, 9000.0, 9000.0))
        hints = merge_vlm_hints([det], [room], {"room_001": poly}, [], "page_001")
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0].room_id, "room_001")
        self.assertFalse(hints[0].is_synthetic_polygon)

    def test_fallback_polygon_when_no_rooms(self) -> None:
        det = _raw_det("SHOP-01", (1000.0, 1000.0, 6000.0, 6000.0))
        hints = merge_vlm_hints([det], [], {}, [], "page_001")
        self.assertEqual(len(hints), 1)
        self.assertIsNone(hints[0].room_id)
        self.assertTrue(hints[0].is_synthetic_polygon)


# ---------------------------------------------------------------------------
# Tests: apply_vlm_hints (spatial/rooms)
# ---------------------------------------------------------------------------


class TestApplyVlmHintsLabelling(unittest.TestCase):
    """Labelling mode: geometry produced rooms, VLM assigns labels."""

    def _make_room(self, room_id: str, centroid: List[float]) -> dict:
        return {
            "id": room_id,
            "boundary": ["w1"],
            "area": 1e8,
            "centroid": centroid,
            "page_id": "page_001",
            "confidence": 0.85,
        }

    def test_vlm_label_assigned_to_matching_room(self) -> None:
        room = self._make_room("room_001", [5000.0, 5000.0])
        poly = [[0.0, 0.0], [10000.0, 0.0], [10000.0, 10000.0], [0.0, 10000.0], [0.0, 0.0]]
        hint = _vlm_hint("SHOP-01", "room_001", poly, [5000.0, 5000.0], confidence=0.9)

        updated_rooms, updated_polys = apply_vlm_hints([room], {"room_001": poly}, [hint], [])

        self.assertEqual(len(updated_rooms), 1)
        self.assertEqual(updated_rooms[0]["vlm_label"], "SHOP-01")
        self.assertAlmostEqual(updated_rooms[0]["vlm_label_confidence"], 0.9, places=4)

    def test_geometry_fields_are_untouched(self) -> None:
        room = self._make_room("room_001", [5000.0, 5000.0])
        original_area = room["area"]
        original_boundary = list(room["boundary"])
        poly = [[0.0, 0.0], [10000.0, 0.0], [10000.0, 10000.0], [0.0, 10000.0], [0.0, 0.0]]
        hint = _vlm_hint("SHOP-01", "room_001", poly, [5000.0, 5000.0], confidence=0.9)

        updated_rooms, _ = apply_vlm_hints([room], {"room_001": poly}, [hint], [])

        self.assertAlmostEqual(updated_rooms[0]["area"], original_area)
        self.assertEqual(updated_rooms[0]["boundary"], original_boundary)

    def test_no_hints_returns_rooms_unchanged(self) -> None:
        room = self._make_room("room_001", [5000.0, 5000.0])
        poly = [[0.0, 0.0], [10000.0, 0.0], [10000.0, 10000.0], [0.0, 10000.0], [0.0, 0.0]]
        updated_rooms, updated_polys = apply_vlm_hints([room], {"room_001": poly}, [], [])
        self.assertIsNone(updated_rooms[0].get("vlm_label"))


class TestApplyVlmHintsSynthesis(unittest.TestCase):
    """Synthesis mode: geometry produced zero rooms, VLM creates them."""

    def test_synthetic_rooms_created(self) -> None:
        poly = [[0.0, 0.0], [5000.0, 0.0], [5000.0, 4000.0], [0.0, 4000.0], [0.0, 0.0]]
        hint = _vlm_hint("SHOP-01", None, poly, [2500.0, 2000.0], confidence=0.7)

        rooms, polys = apply_vlm_hints([], {}, [hint], [])

        self.assertEqual(len(rooms), 1)
        self.assertEqual(rooms[0]["vlm_label"], "SHOP-01")
        self.assertEqual(rooms[0]["source"], "vlm_fallback")
        self.assertIn(rooms[0]["id"], polys)

    def test_synthetic_room_area_is_bbox_estimate(self) -> None:
        # 5000 × 4000 mm = 20_000_000 mm² = 20 m²
        poly = [[0.0, 0.0], [5000.0, 0.0], [5000.0, 4000.0], [0.0, 4000.0], [0.0, 0.0]]
        hint = _vlm_hint("SHOP-01", None, poly, [2500.0, 2000.0], confidence=0.7)

        rooms, _ = apply_vlm_hints([], {}, [hint], [])

        self.assertAlmostEqual(rooms[0]["area"], 20_000_000.0, delta=1.0)

    def test_multiple_synthetic_rooms(self) -> None:
        poly1 = [[0.0, 0.0], [5000.0, 0.0], [5000.0, 4000.0], [0.0, 4000.0], [0.0, 0.0]]
        poly2 = [[6000.0, 0.0], [9000.0, 0.0], [9000.0, 3000.0], [6000.0, 3000.0], [6000.0, 0.0]]
        h1 = _vlm_hint("SHOP-01", None, poly1, [2500.0, 2000.0], confidence=0.8)
        h2 = _vlm_hint("TOILET", None, poly2, [7500.0, 1500.0], confidence=0.7)

        rooms, polys = apply_vlm_hints([], {}, [h1, h2], [])

        self.assertEqual(len(rooms), 2)
        self.assertEqual(len(polys), 2)
        labels = {r["vlm_label"] for r in rooms}
        self.assertIn("SHOP-01", labels)
        self.assertIn("TOILET", labels)


if __name__ == "__main__":
    unittest.main()
