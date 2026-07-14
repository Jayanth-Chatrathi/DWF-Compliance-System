"""Tests for DXF document segmentation (Phase 15B)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import ezdxf

from dxf.pages import segment_dxf_pages


class TestDxfPages(unittest.TestCase):
    def test_multiple_layouts_are_segmented(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dxf_path = root / "multi_layouts.dxf"
            output_dir = root / "out" / "pages"

            doc = ezdxf.new("R2010")
            l1 = doc.layouts.new("Sheet-A")
            l2 = doc.layouts.new("Sheet-B")
            l1.add_line((0, 0), (10, 0))
            l2.add_circle((20, 20), 3)
            doc.saveas(dxf_path)

            result = segment_dxf_pages(dxf_path, output_dir=output_dir)

            self.assertEqual(len(result.pages), 2)
            names = {p.page_name for p in result.pages}
            self.assertIn("Sheet-A", names)
            self.assertIn("Sheet-B", names)

            page_file = output_dir / "page_001.json"
            self.assertTrue(page_file.exists())
            payload = json.loads(page_file.read_text(encoding="utf-8"))
            self.assertIn("entities", payload)
            self.assertIn("entity_counts", payload)
            self.assertIn("source_references", payload)

    def test_paperspace_entities_preserve_provenance_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dxf_path = root / "paperspace.dxf"
            output_dir = root / "pages"

            doc = ezdxf.new("R2010")
            paper = doc.layouts.new("Paper-1")
            paper.add_text("ROOM 101", dxfattribs={"height": 2.5})
            doc.saveas(dxf_path)

            result = segment_dxf_pages(dxf_path, output_dir=output_dir)

            self.assertEqual(len(result.pages), 1)
            page = result.pages[0]
            self.assertEqual(page.page_name, "Paper-1")
            self.assertGreater(len(page.entities), 0)

            ent = page.entities[0]
            self.assertIn("dxf_handle", ent)
            self.assertIn("original_layer", ent)
            self.assertIn("original_entity_type", ent)
            self.assertEqual(ent["source_page"], "Paper-1")

    def test_spatial_separation_fallback_clusters_entities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dxf_path = root / "spatial_fallback.dxf"
            output_dir = root / "pages"

            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "A-1"})
            msp.add_circle((100000, 100000), 50, dxfattribs={"layer": "A-2"})
            doc.saveas(dxf_path)

            result = segment_dxf_pages(dxf_path, output_dir=output_dir, cluster_distance=1000.0)

            self.assertEqual(len(result.pages), 2)
            for idx in range(1, 3):
                self.assertTrue((output_dir / f"page_{idx:03d}.json").exists())

            all_layers = {layer for page in result.pages for layer in page.layers}
            self.assertIn("A-1", all_layers)
            self.assertIn("A-2", all_layers)


if __name__ == "__main__":
    unittest.main()
