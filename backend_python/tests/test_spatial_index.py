"""Tests for Phase 17 spatial index."""

from __future__ import annotations

import unittest

from spatial.bounds import Bounds
from spatial.index import SpatialIndex


class TestSpatialIndex(unittest.TestCase):
    def test_insert_and_intersects_contains(self) -> None:
        idx = SpatialIndex(cell_size=10.0)
        idx.insert("a", Bounds(0, 0, 10, 10))
        idx.insert("b", Bounds(20, 20, 30, 30))

        hit = sorted(idx.intersects(Bounds(5, 5, 15, 15)))
        self.assertEqual(hit, ["a"])

        inside = sorted(idx.contains(Bounds(-1, -1, 12, 12)))
        self.assertEqual(inside, ["a"])

    def test_update_remove_nearest_within_radius(self) -> None:
        idx = SpatialIndex(cell_size=10.0)
        idx.insert("a", Bounds(0, 0, 1, 1))
        idx.insert("b", Bounds(10, 10, 12, 12))

        near = idx.within_radius((0.0, 0.0), 2.0)
        self.assertIn("a", near)
        self.assertNotIn("b", near)

        nn = idx.nearest((9.9, 10.1), limit=1)
        self.assertEqual(len(nn), 1)
        self.assertEqual(nn[0], "b")

        idx.update("b", Bounds(100, 100, 101, 101))
        near2 = idx.within_radius((10.0, 10.0), 3.0)
        self.assertNotIn("b", near2)

        idx.remove("a")
        hit = idx.intersects(Bounds(-5, -5, 5, 5))
        self.assertNotIn("a", hit)

        stats = idx.stats.to_dict()
        self.assertGreaterEqual(stats["query_count"], 4)


if __name__ == "__main__":
    unittest.main()
