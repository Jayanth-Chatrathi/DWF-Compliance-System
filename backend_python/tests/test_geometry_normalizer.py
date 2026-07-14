"""Tests for Phase 15C geometry normalization."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from geometry.normalizer import normalize_page_file, normalize_pages_directory


class TestGeometryNormalizer(unittest.TestCase):
    def _write_page(self, path: Path, page_id: str = "page_001") -> None:
        payload = {
            "page_id": page_id,
            "page_name": "Sheet-1",
            "bounding_box": {"min_x": 0, "min_y": 0, "max_x": 1000, "max_y": 1000},
            "layers": ["A-1"],
            "entities": [
                {
                    "entity_id": "L1",
                    "type": "LINE",
                    "geometry": {"start": [0, 0], "end": [10, 0]},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H1"},
                    "dxf_handle": "H1",
                    "original_layer": "A-1",
                    "original_entity_type": "LINE",
                    "source_page": "Sheet-1",
                },
                {
                    "entity_id": "L2",
                    "type": "LINE",
                    "geometry": {"start": [10, 0], "end": [20, 0]},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H2"},
                    "dxf_handle": "H2",
                    "original_layer": "A-1",
                    "original_entity_type": "LINE",
                    "source_page": "Sheet-1",
                },
                {
                    "entity_id": "L3",
                    "type": "LINE",
                    "geometry": {"start": [0, 0], "end": [0, 20]},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H3"},
                    "dxf_handle": "H3",
                    "original_layer": "A-1",
                    "original_entity_type": "LINE",
                    "source_page": "Sheet-1",
                },
                {
                    "entity_id": "P1",
                    "type": "POLYLINE",
                    "geometry": {"points": [[0, 0], [4, 0], [4, 4], [0, 4]], "closed": True},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H4"},
                    "dxf_handle": "H4",
                    "original_layer": "A-1",
                    "original_entity_type": "POLYLINE",
                    "source_page": "Sheet-1",
                },
                {
                    "entity_id": "A1",
                    "type": "ARC",
                    "geometry": {"center": [30, 30], "radius": 5, "start_angle": 0, "end_angle": 90},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H5"},
                    "dxf_handle": "H5",
                    "original_layer": "A-1",
                    "original_entity_type": "ARC",
                    "source_page": "Sheet-1",
                },
                {
                    "entity_id": "C1",
                    "type": "CIRCLE",
                    "geometry": {"center": [60, 60], "radius": 7},
                    "properties": {},
                    "source": {"format": "DXF", "handle": "H6"},
                    "dxf_handle": "H6",
                    "original_layer": "A-1",
                    "original_entity_type": "CIRCLE",
                    "source_page": "Sheet-1",
                },
            ],
            "entity_counts": {"LINE": 3, "POLYLINE": 1, "ARC": 1, "CIRCLE": 1},
            "source_references": ["H1", "H2", "H3", "H4", "H5", "H6"],
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def test_normalize_page_file_computes_metrics_and_relationships(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            page_file = pages / "page_001.json"
            self._write_page(page_file)

            out_dir = root / "normalized"
            normalized = normalize_page_file(page_file, output_dir=out_dir)

            self.assertEqual(normalized.page_id, "page_001")
            self.assertEqual(normalized.entity_counts["LINE"], 3)
            self.assertEqual(normalized.entity_counts["POLYLINE"], 1)
            self.assertTrue((out_dir / "page_001_geometry.json").exists())

            l1 = next(e for e in normalized.entities if e.id == "L1")
            self.assertAlmostEqual(l1.geometry["length"], 10.0)
            self.assertEqual(l1.geometry["orientation"], "HORIZONTAL")
            self.assertIn("L2", l1.relationships["connected_to"])
            self.assertIn("L3", l1.relationships["perpendicular_to"])
            self.assertEqual(l1.source["dxf_handle"], "H1")
            self.assertEqual(l1.source["original_layer"], "A-1")
            self.assertEqual(l1.source["source_page"], "Sheet-1")

            p1 = next(e for e in normalized.entities if e.id == "P1")
            self.assertTrue(p1.geometry["closed"])
            self.assertAlmostEqual(p1.geometry["area"], 16.0)
            self.assertGreater(p1.geometry["perimeter"], 0.0)

    def test_normalize_pages_directory_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            self._write_page(pages / "page_001.json")

            out_dir = root / "normalized"
            first = normalize_pages_directory(pages, output_dir=out_dir)
            second = normalize_pages_directory(pages, output_dir=out_dir)

            self.assertEqual(len(first), 1)
            self.assertEqual(first[0].to_dict(), second[0].to_dict())

    def test_relationship_benchmark_statistics_emitted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            page_file = pages / "page_001.json"
            self._write_page(page_file)

            out_dir = root / "normalized"
            events = []

            def cb(name, details):
                events.append((name, details))

            _ = normalize_page_file(page_file, output_dir=out_dir, progress_callback=cb)

            bench = [d for n, d in events if n == "Relationship benchmark statistics"]
            self.assertTrue(bench)
            self.assertIn("index_backend", bench[0])
            self.assertIn("comparisons", bench[0])
            self.assertIn("index_query_time_seconds", bench[0])

    def test_normalize_pages_directory_multiprocess_matches_single_worker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()

            # Reuse deterministic fixture content across multiple pages to validate merge ordering.
            self._write_page(pages / "page_001.json", page_id="page_001")
            self._write_page(pages / "page_002.json", page_id="page_002")

            single_out = root / "normalized_single"
            multi_out = root / "normalized_multi"

            single = normalize_pages_directory(pages, output_dir=single_out, max_workers=1)
            multi = normalize_pages_directory(pages, output_dir=multi_out, max_workers=2)

            self.assertEqual([p.page_id for p in single], [p.page_id for p in multi])
            self.assertEqual([p.to_dict() for p in single], [p.to_dict() for p in multi])


if __name__ == "__main__":
    unittest.main()
