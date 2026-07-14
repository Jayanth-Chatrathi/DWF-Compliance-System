"""Architecture tests for DXF package interfaces."""

from __future__ import annotations

import unittest
from pathlib import Path

from dxf.entities import NormalizedEntity, NormalizedEntityType
from dxf.geometry import Point2D, bounds_from_points
from dxf.parser import EzdxfParser


class TestDxfGeometry(unittest.TestCase):
    def test_bounds_from_points(self) -> None:
        bounds = bounds_from_points([Point2D(0, 1), Point2D(10, 5), Point2D(-1, -2)])
        self.assertIsNotNone(bounds)
        assert bounds is not None
        self.assertEqual(bounds.min_x, -1)
        self.assertEqual(bounds.max_y, 5)

    def test_bounds_empty_returns_none(self) -> None:
        self.assertIsNone(bounds_from_points([]))


class TestDxfInterfaces(unittest.TestCase):
    def test_normalized_entity_dataclass(self) -> None:
        entity = NormalizedEntity(
            entity_id="e1",
            entity_type=NormalizedEntityType.LINE,
            layer="A-WALL",
            geometry={"start": [0, 0], "end": [10, 0]},
        )
        self.assertEqual(entity.entity_type, NormalizedEntityType.LINE)
        self.assertEqual(entity.layer, "A-WALL")

    def test_parser_returns_error_for_missing_file(self) -> None:
        parser = EzdxfParser(write_semantic_output=False)
        result = parser.parse(Path("sample_missing_file.dxf"))
        self.assertTrue(result.errors)


if __name__ == "__main__":
    unittest.main()
