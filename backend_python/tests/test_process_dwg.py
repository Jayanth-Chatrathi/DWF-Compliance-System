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
from unittest import mock

from dxf.entities import NormalizedEntity, NormalizedEntityType
from dxf.parser import DXFParseResult
from process_dwg import _build_cad_model_from_parsed, process_dwg


def _line(entity_id: str, layer: str, length_mm: float) -> NormalizedEntity:
    return NormalizedEntity(
        entity_id=entity_id,
        entity_type=NormalizedEntityType.LINE,
        layer=layer,
        geometry={"start": [0.0, 0.0], "end": [length_mm, 0.0]},
        source={"format": "DWG", "handle": entity_id},
        source_handle=entity_id,
    )


class TestParseConfidenceIsNotFabricated(unittest.TestCase):
    """A line only becomes a WALL when its layer says so, not on length alone.

    The parser has no per-entity confidence to report, but `_build_cad_model_from_parsed` used to
    assert 1.0 for every entity anyway. `EntityClassifier` weights that at 0.30 against a 0.40
    threshold, so the length signal alone (0.22, for anything from 200 mm to 50 m) then pushed any
    line at all over the line: on the sample drawing 54.6% of the 4,977 detected walls were
    furniture, the sheet border, stair treads and level annotations.
    """

    def _classify(self, entities):
        parsed = DXFParseResult(source_path=Path("sample.dwg"), entities=entities)
        model = _build_cad_model_from_parsed(parsed)
        return {w["layer"] for w in model["documents"][0]["walls"]}

    def test_wall_layer_line_is_a_wall(self) -> None:
        self.assertEqual(self._classify([_line("w1", "A-Wall", 3000.0)]), {"A-Wall"})

    def test_non_wall_layer_line_of_wall_length_is_not_a_wall(self) -> None:
        # Same geometry, same length band - only the layer differs. Both were WALL before.
        walls = self._classify([
            _line("w1", "A-Wall", 3000.0),
            _line("f1", "FRAME", 3000.0),          # the drawing sheet border
            _line("u1", "A-Furniture", 3000.0),    # furniture
            _line("s1", "STAIR LINE 1", 3000.0),   # stair treads
        ])
        self.assertEqual(walls, {"A-Wall"})


class TestFailedRunIsNotReportedAsCompleted(unittest.TestCase):
    """`conversion_status` is set to "completed" the moment the DWG *read* succeeds, long before
    the model-building stages. A later stage raising left it there, so the report read as a clean
    run that merely happened to carry an error string - while the artifacts it listed were partial
    or missing. The spatial stage does fail intermittently (see E9), so this is reachable."""

    def test_a_late_stage_exception_marks_the_run_failed(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / "output"
            with mock.patch(
                "process_dwg.build_spatial_model", side_effect=RuntimeError("access violation")
            ):
                report = process_dwg(fixture_path, output_dir=output_dir)

            self.assertEqual(report["conversion_status"], "failed")
            self.assertTrue(any("access violation" in e for e in report["errors"]))

            persisted = json.loads((output_dir / "processing_report.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["conversion_status"], "failed")
            manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["conversion_status"], "failed")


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
