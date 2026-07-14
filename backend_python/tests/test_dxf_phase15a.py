"""Phase 15A integration tests for complete DXF extraction coverage."""

from __future__ import annotations

import unittest
from pathlib import Path

from dxf.entities import NormalizedEntityType
from dxf.parser import DXFParseResult, EzdxfParser


class _FakeDxfAttrs:
    handle = "ML1"
    layer = "A-TEST"
    color = 256
    linetype = "BYLAYER"
    lineweight = -1
    insert = (10.0, 20.0, 0.0)


class _FakeMLeader:
    dxf = _FakeDxfAttrs()

    @staticmethod
    def dxftype() -> str:
        return "MLEADER"


class TestDxfPhase15A(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = Path(__file__).parent / "fixtures" / "phase15a_expansion.dxf"
        self.assertTrue(self.fixture.exists(), f"Missing fixture: {self.fixture}")

    def test_block_insert_expansion_outputs_real_geometry(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(self.fixture)

        self.assertFalse(result.errors)
        self.assertFalse(result.warnings)

        expanded = [
            e for e in result.entities if "expanded_from_insert" in e.evidence
        ]
        self.assertTrue(expanded, "Expected expanded entities from INSERT references")

        expanded_types = {e.entity_type.value for e in expanded}
        self.assertIn("LINE", expanded_types)
        self.assertIn("CIRCLE", expanded_types)
        self.assertIn("TEXT", expanded_types)

    def test_insert_transform_and_provenance_are_preserved(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(self.fixture)
        self.assertFalse(result.errors)

        expanded_lines = [
            e
            for e in result.entities
            if e.entity_type == NormalizedEntityType.LINE
            and e.properties.get("expanded_from_block") == "PH15_BLOCK"
        ]
        self.assertTrue(expanded_lines)
        line = expanded_lines[0]

        start = line.geometry.get("start")
        end = line.geometry.get("end")
        self.assertIsNotNone(start)
        self.assertIsNotNone(end)

        self.assertAlmostEqual(start[0], 100.0, places=3)
        self.assertAlmostEqual(start[1], 200.0, places=3)
        self.assertAlmostEqual(end[0], 114.142136, places=3)
        self.assertAlmostEqual(end[1], 214.142136, places=3)

        self.assertIn("insert_handle", line.properties)
        self.assertIn("insert_location", line.properties)
        self.assertIn("insert_scale", line.properties)
        self.assertIn("provenance", line.properties)
        self.assertEqual(line.properties["provenance"]["block_name"], "PH15_BLOCK")

    def test_extended_entities_and_image_non_geometric_handling(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(self.fixture)
        self.assertFalse(result.errors)

        found = {e.entity_type.value for e in result.entities}
        self.assertIn("ELLIPSE", found)
        self.assertIn("SPLINE", found)
        self.assertIn("LEADER", found)
        self.assertIn("SOLID", found)
        self.assertIn("TRACE", found)
        self.assertIn("IMAGE", found)

        images = [e for e in result.entities if e.entity_type == NormalizedEntityType.IMAGE]
        self.assertTrue(images)
        image = images[0]
        self.assertEqual(image.properties.get("category"), "NON_GEOMETRIC")
        self.assertTrue(image.properties.get("ignored"))

    def test_mleader_is_normalized_not_unsupported(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = DXFParseResult(source_path=Path("fake.dxf"))

        normalized = parser._normalize_entity(_FakeMLeader(), result)  # pylint: disable=protected-access

        self.assertIsNotNone(normalized)
        self.assertEqual(normalized.entity_type, NormalizedEntityType.MLEADER)
        self.assertFalse(result.warnings)


if __name__ == "__main__":
    unittest.main()
