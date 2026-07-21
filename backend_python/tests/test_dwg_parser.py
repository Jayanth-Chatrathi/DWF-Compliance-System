"""Unit tests for dwg/parser.py (AsposeDwgParser) using sample_entities.dxf as a stand-in for a
real DWG - Aspose.CAD reads both formats through the same object model, see dwg/parser.py's module
docstring for what was verified live against the library."""

from __future__ import annotations

import unittest
from pathlib import Path

from dwg.parser import AsposeDwgParser
from dxf.entities import NormalizedEntityType


class TestAsposeDwgParser(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

    def test_parses_without_errors(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertEqual(result.errors, [])
        self.assertGreater(len(result.entities), 0)

    def test_extracts_core_primitive_types(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        types = {e.entity_type for e in result.entities}
        for expected in [
            NormalizedEntityType.LINE,
            NormalizedEntityType.LWPOLYLINE,
            NormalizedEntityType.POLYLINE,
            NormalizedEntityType.ARC,
            NormalizedEntityType.CIRCLE,
            NormalizedEntityType.TEXT,
            NormalizedEntityType.INSERT,
        ]:
            self.assertIn(expected, types, f"missing {expected}")

    def test_insert_is_expanded_with_transformed_geometry(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        expanded = [e for e in result.entities if e.entity_id.startswith("EXP:")]
        self.assertGreater(len(expanded), 0, "expected block INSERT to be expanded into child entities")
        for entity in expanded:
            self.assertIn("expanded_from_insert", entity.evidence)
            self.assertIn("expanded_from_block", entity.properties)

    def test_unit_assumption_warning_present(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertEqual(result.source_unit, "UNITLESS_ASSUMED_MM")
        self.assertTrue(any("could not be resolved" in w for w in result.warnings))

    def test_unsupported_entity_produces_warning_not_crash(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertTrue(any("Unsupported DWG entity type" in w for w in result.warnings))

    def test_missing_file_reports_error(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(Path("this_file_does_not_exist.dwg"))
        self.assertGreater(len(result.errors), 0)
        self.assertEqual(result.entities, [])

    def test_write_semantic_json(self) -> None:
        import json
        import tempfile

        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "dwg_semantic.json"
            parser.write_semantic_json(result, out_path)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["entity_count"], len(result.entities))
            self.assertIn("layers", payload)
            self.assertIn("entities", payload)


if __name__ == "__main__":
    unittest.main()
