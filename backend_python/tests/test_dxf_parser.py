"""Integration-style tests for DXF parser using fixture files."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from dxf.parser import EzdxfParser


class TestDxfParserFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = Path(__file__).parent / "fixtures" / "sample_entities.dxf"
        self.assertTrue(self.fixture.exists(), f"Missing fixture: {self.fixture}")

    def test_extracts_required_entity_types(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(self.fixture)

        self.assertFalse(result.errors, f"Unexpected parser errors: {result.errors}")
        found = {e.entity_type.value for e in result.entities}

        required = {
            "LINE",
            "LWPOLYLINE",
            "POLYLINE",
            "ARC",
            "CIRCLE",
            "SPLINE",
            "TEXT",
            "MTEXT",
            "DIMENSION",
            "BLOCK",
            "INSERT",
            "HATCH",
        }
        missing = required - found
        self.assertFalse(missing, f"Missing required types: {sorted(missing)}")

    def test_metadata_and_source_fields_present(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(self.fixture)
        self.assertFalse(result.errors)

        self.assertTrue(result.layers.layers)
        line_entities = [e for e in result.entities if e.entity_type.value == "LINE"]
        self.assertTrue(line_entities)

        sample = line_entities[0]
        self.assertIn("color", sample.properties)
        self.assertIn("linetype", sample.properties)
        self.assertIn("handle", sample.properties)
        self.assertIn("object_id", sample.properties)
        self.assertTrue(sample.source)
        self.assertEqual(sample.source.get("format"), "DXF")
        self.assertIn("handle", sample.source)

    def test_writes_dxf_semantic_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dxf = Path(tmp) / "input.dxf"
            tmp_dxf.write_bytes(self.fixture.read_bytes())

            parser = EzdxfParser(write_semantic_output=True)
            result = parser.parse(tmp_dxf)
            self.assertFalse(result.errors)

            semantic_path = Path(tmp) / "dxf_semantic.json"
            self.assertTrue(semantic_path.exists())

            payload = json.loads(semantic_path.read_text(encoding="utf-8"))
            self.assertIn("entities", payload)
            self.assertGreater(len(payload["entities"]), 0)

            entity = payload["entities"][0]
            self.assertIn("entity_id", entity)
            self.assertIn("type", entity)
            self.assertIn("layer", entity)
            self.assertIn("geometry", entity)
            self.assertIn("properties", entity)
            self.assertIn("source", entity)
            self.assertEqual(entity["source"]["format"], "DXF")


if __name__ == "__main__":
    unittest.main()
