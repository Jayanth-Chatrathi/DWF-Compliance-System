"""Integration tests for process_dwg.py's process_dwg() (Aspose.CAD-backed DWG pipeline).

Uses tests/fixtures/sample_entities.dxf as the source file: AsposeDwgParser reads DXF and DWG
alike (Aspose.CAD is a multi-format CAD library, not DWG-only - see dwg/parser.py's module
docstring), so this fixture exercises the exact same read/normalize/expand code path a real DWG
would, without needing a binary .dwg checked into the repo.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from process_dwg import process_dwg


class TestProcessDwgIntegration(unittest.TestCase):
    def test_process_dwg_success_writes_all_outputs(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            output_dir = tmp_path / "output"
            regulations_path = tmp_path / "ocr_rules.json"
            regulations_path.write_text(
                json.dumps({"thresholds": {"door_min_width": 950}}, indent=2),
                encoding="utf-8",
            )

            report = process_dwg(
                fixture_path,
                output_dir=output_dir,
                regulation_rules_path=regulations_path,
            )

            self.assertEqual(report["conversion_status"], "completed")
            self.assertEqual(report["errors"], [])
            self.assertGreater(report["entity_counts"]["normalized_entities"], 0)
            self.assertGreater(report["entity_counts"]["cad_total_entities"], 0)
            self.assertGreaterEqual(report["entity_counts"]["segmented_pages"], 1)
            self.assertGreaterEqual(report["entity_counts"]["normalized_page_entities"], 1)
            self.assertGreater(report["processing_time_seconds"], 0)
            self.assertGreater(len(report["layers_detected"]), 0)

            self.assertTrue((output_dir / "dxf_semantic.json").exists())
            self.assertTrue((output_dir / "entity_registry.json").exists())
            self.assertTrue((output_dir / "semantic" / "page_semantic.json").exists())
            self.assertTrue((output_dir / "cad_model.json").exists())
            self.assertTrue((output_dir / "relation_graph.json").exists())
            self.assertTrue((output_dir / "building_spatial_model.json").exists())
            self.assertTrue((output_dir / "building_knowledge_model.json").exists())
            self.assertTrue((output_dir / "knowledge_graph.json").exists())
            self.assertTrue((output_dir / "compliance_report.json").exists())
            self.assertTrue((output_dir / "spatial_debug.json").exists())
            self.assertTrue((output_dir / "processing_report.json").exists())
            self.assertTrue((output_dir / "run_manifest.json").exists())
            self.assertFalse((output_dir / "converted.dxf").exists())

            persisted = json.loads((output_dir / "processing_report.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["conversion_status"], "completed")
            self.assertEqual(persisted["inputs"]["regulation_rules"], str(regulations_path))

            manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["conversion_status"], "completed")
            self.assertIn("runtime_settings", manifest)
            self.assertIn("relation_graph", manifest["artifacts"])

            page_semantic = json.loads((output_dir / "semantic" / "page_semantic.json").read_text(encoding="utf-8"))
            self.assertIn("entity_registry", page_semantic)
            self.assertIn("entity_ids", page_semantic["pages"][0])
            self.assertNotIn("entities", page_semantic["pages"][0])

    def test_process_dwg_missing_file_writes_failure_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing_path = tmp_path / "does_not_exist.dwg"
            output_dir = tmp_path / "output"

            report = process_dwg(missing_path, output_dir=output_dir)

            self.assertGreater(len(report["errors"]), 0)
            self.assertEqual(report["entity_counts"]["normalized_entities"], 0)
            self.assertTrue((output_dir / "processing_report.json").exists())

    def test_process_dwg_respects_spatial_and_worker_settings(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            output_dir = tmp_path / "output"

            report = process_dwg(
                fixture_path,
                output_dir=output_dir,
                spatial_index_backend="grid",
                normalize_workers=1,
            )

            self.assertEqual(report["conversion_status"], "completed")
            self.assertEqual(report["errors"], [])
            manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["runtime_settings"]["spatial_index_backend"], "grid")
            self.assertEqual(manifest["runtime_settings"]["normalize_workers"], 1)


if __name__ == "__main__":
    unittest.main()
