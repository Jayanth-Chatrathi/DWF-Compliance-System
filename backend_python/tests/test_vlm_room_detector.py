"""Tests for vlm/room_detector.py — VLM calls are mocked."""
from __future__ import annotations

import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
from unittest.mock import MagicMock

from vlm.render import TileInfo
from vlm.room_detector import RawVLMDetection, _iou, _merge_detections, _parse_vlm_response


def _make_tile(
    row: int = 0,
    col: int = 0,
    cad_x0: float = 0.0,
    cad_y0: float = 0.0,
    cad_x1: float = 10000.0,
    cad_y1: float = 10000.0,
    px_size: int = 1536,
) -> TileInfo:
    """Helper: build a TileInfo with simple 1:1 pixel↔mm mapping."""
    mm_per_px = (cad_x1 - cad_x0) / px_size
    return TileInfo(
        path=Path(f"fake_tile_{row}_{col}.png"),
        page_id="page_001",
        row=row,
        col=col,
        px_x0=0,
        px_y0=0,
        px_x1=px_size,
        px_y1=px_size,
        cad_x0=cad_x0,
        cad_y0=cad_y0,
        cad_x1=cad_x1,
        cad_y1=cad_y1,
        mm_per_px=mm_per_px,
    )


class TestParseVLMResponse(unittest.TestCase):
    def setUp(self) -> None:
        self.tile = _make_tile()

    def test_valid_single_room(self) -> None:
        response = '[{"label":"SHOP-01","bbox":[10,20,50,60],"area_text":"50.91 SQ.M","confidence":0.9}]'
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(len(detections), 1)
        det = detections[0]
        self.assertEqual(det.label, "SHOP-01")
        self.assertEqual(det.area_text, "50.91 SQ.M")
        self.assertAlmostEqual(det.confidence, 0.9, places=2)
        # CAD bbox sanity: x0 < x1, y0 < y1
        x0, y0, x1, y1 = det.cad_bbox
        self.assertLess(x0, x1)
        self.assertLess(y0, y1)

    def test_multiple_rooms(self) -> None:
        response = (
            '[{"label":"SHOP-01","bbox":[5,5,40,40],"area_text":null,"confidence":0.85},'
            '{"label":"TOILET","bbox":[45,5,65,40],"area_text":null,"confidence":0.75}]'
        )
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(len(detections), 2)
        labels = {d.label for d in detections}
        self.assertIn("SHOP-01", labels)
        self.assertIn("TOILET", labels)

    def test_empty_response_returns_empty(self) -> None:
        detections = _parse_vlm_response("", self.tile)
        self.assertEqual(detections, [])

    def test_invalid_json_returns_empty(self) -> None:
        detections = _parse_vlm_response("not json at all", self.tile)
        self.assertEqual(detections, [])

    def test_markdown_fence_stripped(self) -> None:
        response = '```json\n[{"label":"LOBBY","bbox":[0,0,50,50],"area_text":null,"confidence":0.8}]\n```'
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].label, "LOBBY")

    def test_item_missing_label_is_skipped(self) -> None:
        response = '[{"bbox":[10,10,50,50],"area_text":null,"confidence":0.8}]'
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(detections, [])

    def test_bbox_out_of_range_clamped(self) -> None:
        response = '[{"label":"ROOM-A","bbox":[-5,-5,110,110],"area_text":null,"confidence":0.7}]'
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(len(detections), 1)  # bbox is clamped, not dropped

    def test_inverted_bbox_skipped(self) -> None:
        response = '[{"label":"BAD","bbox":[80,80,20,20],"area_text":null,"confidence":0.7}]'
        detections = _parse_vlm_response(response, self.tile)
        self.assertEqual(detections, [])

    def test_null_area_text_is_none(self) -> None:
        response = '[{"label":"CORRIDOR","bbox":[10,10,50,50],"area_text":null,"confidence":0.6}]'
        detections = _parse_vlm_response(response, self.tile)
        self.assertIsNone(detections[0].area_text)


class TestMergeDetections(unittest.TestCase):
    def _det(
        self,
        label: str,
        bbox: Tuple[float, float, float, float],
        confidence: float = 0.8,
        area_text: Optional[str] = None,
    ) -> RawVLMDetection:
        return RawVLMDetection(
            label=label,
            cad_bbox=bbox,
            area_text=area_text,
            confidence=confidence,
            source_tile="fake.png",
        )

    def test_identical_detections_are_merged(self) -> None:
        det1 = self._det("SHOP-01", (0, 0, 5000, 5000), confidence=0.8)
        det2 = self._det("SHOP-01", (200, 200, 5200, 5200), confidence=0.9)
        merged = _merge_detections([det1, det2])
        self.assertEqual(len(merged), 1)
        self.assertAlmostEqual(merged[0].confidence, 0.9, places=4)

    def test_different_labels_kept_separate(self) -> None:
        det1 = self._det("SHOP-01", (0, 0, 4000, 4000))
        det2 = self._det("TOILET", (5000, 0, 7000, 3000))
        merged = _merge_detections([det1, det2])
        self.assertEqual(len(merged), 2)

    def test_area_text_filled_from_second_detection(self) -> None:
        det1 = self._det("SHOP-01", (0, 0, 5000, 5000), area_text=None)
        det2 = self._det("SHOP-01", (100, 100, 5100, 5100), area_text="50.91 SQ.M")
        merged = _merge_detections([det1, det2])
        self.assertEqual(merged[0].area_text, "50.91 SQ.M")

    def test_case_insensitive_label_merge(self) -> None:
        det1 = self._det("shop-01", (0, 0, 5000, 5000))
        det2 = self._det("SHOP-01", (100, 100, 5100, 5100))
        merged = _merge_detections([det1, det2])
        self.assertEqual(len(merged), 1)

    def test_non_overlapping_same_label_kept_separate(self) -> None:
        # Same label but bboxes far apart (IoU ~ 0)
        det1 = self._det("SHOP-01", (0, 0, 1000, 1000))
        det2 = self._det("SHOP-01", (50000, 50000, 51000, 51000))
        merged = _merge_detections([det1, det2])
        self.assertEqual(len(merged), 2)

    def test_empty_list_returns_empty(self) -> None:
        self.assertEqual(_merge_detections([]), [])


class TestIou(unittest.TestCase):
    def test_identical_boxes_iou_1(self) -> None:
        self.assertAlmostEqual(_iou((0, 0, 100, 100), (0, 0, 100, 100)), 1.0)

    def test_no_overlap_iou_0(self) -> None:
        self.assertAlmostEqual(_iou((0, 0, 100, 100), (200, 200, 300, 300)), 0.0)

    def test_partial_overlap(self) -> None:
        # Two 100x100 boxes offset by 50 → 50x50 = 2500 intersection, union = 17500
        iou = _iou((0, 0, 100, 100), (50, 50, 150, 150))
        self.assertAlmostEqual(iou, 2500 / 17500, places=4)


class TestDetectRoomsFromImage(unittest.TestCase):
    """Integration-style: ensure detect_rooms_from_image returns [] when server unavailable."""

    def test_returns_empty_when_server_unavailable(self) -> None:
        from vlm.room_detector import detect_rooms_from_image
        from vlm.client import VLMClient

        client = MagicMock(spec=VLMClient)
        client.is_available.return_value = False
        client.base_url = "http://localhost:8080"  # needed by the LOGGER.warning call

        tile = _make_tile()
        result = detect_rooms_from_image([tile], client)
        self.assertEqual(result, [])

    def test_returns_empty_when_no_tiles(self) -> None:
        from vlm.room_detector import detect_rooms_from_image
        from vlm.client import VLMClient

        client = MagicMock(spec=VLMClient)
        client.is_available.return_value = True

        result = detect_rooms_from_image([], client)
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
