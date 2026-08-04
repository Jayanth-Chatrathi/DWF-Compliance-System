"""Tests for design/site_geometry.py -- measuring the plot from the extraction artifacts.

The fixture mirrors the shape of the real sample submission: a 30 x 21.5 m plot with the
building outline set back 3 m from one long edge and 2 m from one short edge, and built right up
to the other two. That combination is the whole point of measuring rather than reading callouts,
so it is what these tests assert against.

Everything here is synthetic. Geometry is expressed in millimetres because that is what
`dwg/parser.py` normalizes a drawing to, and `dxf_semantic.json` records the fact in
`units.canonical_unit`.
"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from design.site_geometry import build_site_geometry, read_site_geometry

# 30 m x 21.5 m = 645 m2, the sample plot.
PLOT = [(0.0, 0.0), (30000.0, 0.0), (30000.0, 21500.0), (0.0, 21500.0)]
# Set back 3 m from the left edge and 2 m from the bottom; flush with the right and top edges.
FOOTPRINT = [(3000.0, 2000.0), (30000.0, 2000.0), (30000.0, 21500.0), (3000.0, 21500.0)]
PLOT_AREA_SQM = 645.0
FOOTPRINT_AREA_SQM = 526.5


def _entity(entity_id: str, layer: str, points: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    return {
        "entity_id": entity_id,
        "type": "LWPOLYLINE",
        "layer": layer,
        "geometry": {"points": [[x, y, 0.0] for x, y in points], "closed": True},
    }


def _semantic(entities: List[Dict[str, Any]], canonical_unit: str = "MILLIMETERS") -> Dict[str, Any]:
    return {
        "source_file": "input.dwg",
        "units": {"canonical_unit": canonical_unit, "scale_to_mm": 1000.0},
        "entities": entities,
    }


def _default_semantic() -> Dict[str, Any]:
    return _semantic([
        _entity("plot-1", "plot", PLOT),
        _entity("foot-1", "plot", FOOTPRINT),
    ])


def _rotate(points: Sequence[Tuple[float, float]], degrees: float) -> List[Tuple[float, float]]:
    rad = math.radians(degrees)
    cos, sin = math.cos(rad), math.sin(rad)
    return [(x * cos - y * sin, x * sin + y * cos) for x, y in points]


class TestMeasurement(unittest.TestCase):
    def test_measures_plot_footprint_and_coverage(self) -> None:
        site = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)

        self.assertIsNotNone(site)
        self.assertAlmostEqual(site.plot_area_sqm, PLOT_AREA_SQM, places=2)
        self.assertAlmostEqual(site.footprint_area_sqm, FOOTPRINT_AREA_SQM, places=2)
        self.assertAlmostEqual(site.built_up_area_sqm, FOOTPRINT_AREA_SQM, places=2)
        self.assertAlmostEqual(site.coverage_pct, 100 * FOOTPRINT_AREA_SQM / PLOT_AREA_SQM, places=2)

    def test_reports_clear_distance_to_every_plot_edge(self) -> None:
        """The finding the SETBACK callouts cannot give: per-edge clear distance."""
        site = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(sorted(site.clearances_m()), [0.0, 0.0, 2.0, 3.0])
        self.assertEqual(sorted(e.length_m for e in site.edges), [21.5, 21.5, 30.0, 30.0])
        self.assertEqual(site.min_clearance_m, 0.0)

    def test_clearances_are_rotation_invariant(self) -> None:
        """A site plan draws the plot at whatever angle suits the sheet; distances do not change."""
        rotated = _semantic([
            _entity("plot-1", "plot", _rotate(PLOT, 26.5)),
            _entity("foot-1", "plot", _rotate(FOOTPRINT, 26.5)),
        ])
        site = build_site_geometry(rotated, plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(sorted(round(c, 3) for c in site.clearances_m()), [0.0, 0.0, 2.0, 3.0])
        self.assertAlmostEqual(site.plot_area_sqm, PLOT_AREA_SQM, places=1)

    def test_outline_may_oversail_the_boundary(self) -> None:
        """The sample's outline projects past the front boundary, so containment cannot be strict."""
        oversailing = [(3000.0, -1200.0), (30000.0, -1200.0), (30000.0, 21500.0), (3000.0, 21500.0)]
        site = build_site_geometry(
            _semantic([_entity("plot-1", "plot", PLOT), _entity("foot-1", "plot", oversailing)]),
            plot_area_sqm=PLOT_AREA_SQM,
        )

        self.assertIsNotNone(site)
        # Coverage counts only the part inside the plot, not the projection.
        self.assertLess(site.built_up_area_sqm, site.footprint_area_sqm)
        self.assertAlmostEqual(site.built_up_area_sqm, 27.0 * 21.5, places=1)


# The outline crosses the bottom edge by 1.2 m over 27 m of its 30 m length: 32.4 m2 outside.
OVERSAILING = [(3000.0, -1200.0), (30000.0, -1200.0), (30000.0, 21500.0), (3000.0, 21500.0)]


class TestEncroachment(unittest.TestCase):
    """`edge.distance(footprint)` is a magnitude, so it bottoms out at 0.0: a building
    crossing the boundary and one built exactly on it were indistinguishable. The sample's
    outline oversails by 2.075 m across 18.5 m -- 38.39 m2 on land outside the plot -- and
    was reported as "0.000 m clearance, built hard against the boundary".
    """

    def _oversailing_site(self, plot=PLOT, footprint=OVERSAILING):
        return build_site_geometry(
            _semantic([_entity("plot-1", "plot", plot), _entity("foot-1", "plot", footprint)]),
            plot_area_sqm=PLOT_AREA_SQM,
        )

    def test_crossed_edge_reports_depth_and_width(self) -> None:
        site = self._oversailing_site()

        crossed = site.encroaching_edges()
        self.assertEqual(len(crossed), 1)
        self.assertAlmostEqual(crossed[0].encroachment_m, 1.2, places=3)
        self.assertAlmostEqual(crossed[0].encroachment_width_m, 27.0, places=3)

    def test_total_area_outside_the_plot_is_reported(self) -> None:
        site = self._oversailing_site()

        self.assertAlmostEqual(site.encroachment_area_sqm, 27.0 * 1.2, places=2)
        self.assertAlmostEqual(
            site.encroachment_area_sqm, site.footprint_area_sqm - site.built_up_area_sqm, places=2
        )

    def test_crossed_edge_still_measures_zero_clearance(self) -> None:
        """clearance_m keeps its meaning (clear distance); encroachment is the new fact."""
        site = self._oversailing_site()

        self.assertEqual(site.encroaching_edges()[0].clearance_m, 0.0)

    def test_touching_without_crossing_is_not_an_encroachment(self) -> None:
        """The default fixture is flush with the right and top edges -- 0.0 m clear, but
        entirely inside the plot. That is a party wall, not an encroachment."""
        site = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(site.encroaching_edges(), [])
        self.assertEqual(site.encroachment_area_sqm, 0.0)
        self.assertIn(0.0, site.clearances_m())

    def test_encroachment_is_rotation_invariant(self) -> None:
        site = self._oversailing_site(_rotate(PLOT, 26.5), _rotate(OVERSAILING, 26.5))

        crossed = site.encroaching_edges()
        self.assertEqual(len(crossed), 1)
        self.assertAlmostEqual(crossed[0].encroachment_m, 1.2, places=2)
        self.assertAlmostEqual(crossed[0].encroachment_width_m, 27.0, places=2)

    def test_clockwise_plot_ring_measures_the_same(self) -> None:
        """The outward normal depends on ring orientation; a drawing may wind either way."""
        site = self._oversailing_site(list(reversed(PLOT)), OVERSAILING)

        crossed = site.encroaching_edges()
        self.assertEqual(len(crossed), 1)
        self.assertAlmostEqual(crossed[0].encroachment_m, 1.2, places=3)

    def test_encroachment_is_disclosed_as_a_warning(self) -> None:
        site = self._oversailing_site()

        warning = next((w for w in site.warnings if "beyond the plot boundary" in w), "")
        self.assertTrue(warning, "an encroachment must be surfaced, not left in a field")
        self.assertIn("not a zero setback", warning)

    def test_ignores_an_outline_mostly_outside_the_plot(self) -> None:
        """A neighbouring building drawn alongside must not be mistaken for this plot's."""
        neighbour = [(28000.0, 0.0), (58000.0, 0.0), (58000.0, 21500.0), (28000.0, 21500.0)]
        site = build_site_geometry(
            _semantic([_entity("plot-1", "plot", PLOT), _entity("foot-1", "plot", neighbour)]),
            plot_area_sqm=PLOT_AREA_SQM,
        )

        self.assertIsNone(site)

    def test_every_view_is_measured_not_just_the_coverage_one(self) -> None:
        """A setback binds on the tightest storey, which need not be the largest by area.

        The second storey here is *narrower* (451 m² vs 526.5 m², so coverage keeps the first)
        but sits 1 m from the bottom boundary instead of 2 m, so it is the binding case.
        """
        narrower = [(8000.0, 1000.0), (30000.0, 1000.0), (30000.0, 21500.0), (8000.0, 21500.0)]
        semantic = _semantic([
            _entity("plot-a", "plot", PLOT),
            _entity("foot-a", "plot", FOOTPRINT),                                # 526.5 m², clearances 2/3
            _entity("plot-b", "plot", [(x + 50000.0, y) for x, y in PLOT]),
            _entity("foot-b", "plot", [(x + 50000.0, y) for x, y in narrower]),   # 451 m², clearance 1
        ])
        site = build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(len(site.view_clearances_m), 2)
        # Coverage keeps the greatest extent...
        self.assertAlmostEqual(site.built_up_area_sqm, FOOTPRINT_AREA_SQM, places=2)
        self.assertEqual(sorted(site.clearances_m()), [0.0, 0.0, 2.0, 3.0])
        # ...while the setback sees the tighter storey (1 m beats 2 m once the frontage is exempt).
        self.assertEqual(site.binding_clearances_m(), [0.0, 0.0, 1.0, 8.0])

    def test_binding_clearances_fall_back_to_the_measured_view(self) -> None:
        """Older SiteGeometry values carry no per-view data; they must still evaluate."""
        site = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)
        site.view_clearances_m = []

        self.assertEqual(site.binding_clearances_m(), sorted(site.clearances_m()))

    def test_binding_clearances_is_empty_without_any_geometry(self) -> None:
        from design.site_geometry import SiteGeometry

        self.assertEqual(SiteGeometry().binding_clearances_m(), [])

    def test_largest_built_extent_across_views_is_used(self) -> None:
        """A sheet redraws the plot per floor; coverage is measured on the largest one.

        Deliberately *not* "the ground floor": on the real sample the mezzanine outline beats the
        ground floor by 0.64 m2, and the floor-plan titles all share one coordinate inside an
        unplaced block, so a view cannot be tied to a storey.
        """
        upper = [(6000.0, 4000.0), (30000.0, 4000.0), (30000.0, 21500.0), (6000.0, 21500.0)]
        semantic = _semantic([
            _entity("plot-a", "plot", PLOT),
            _entity("foot-a", "plot", upper),
            _entity("plot-b", "plot", [(x + 50000.0, y) for x, y in PLOT]),
            _entity("foot-b", "plot", [(x + 50000.0, y) for x, y in FOOTPRINT]),
        ])
        site = build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(site.view_count, 2)
        self.assertAlmostEqual(site.built_up_area_sqm, FOOTPRINT_AREA_SQM, places=2)
        self.assertEqual(site.built_up_spread_sqm[1], site.built_up_area_sqm)

    def test_is_deterministic(self) -> None:
        first = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)
        second = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(first.to_dict(), second.to_dict())


class TestPlotSelection(unittest.TestCase):
    def test_certificate_area_selects_and_corroborates_the_plot(self) -> None:
        site = build_site_geometry(_default_semantic(), plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(site.match_method, "certificate-area")
        self.assertTrue(site.corroborated)
        self.assertEqual(site.warnings, [])

    def test_certificate_dimensions_select_the_plot_when_no_area_is_stated(self) -> None:
        site = build_site_geometry(_default_semantic(), plot_dimensions_m=[30.0, 21.5])

        self.assertEqual(site.match_method, "certificate-dimensions")
        self.assertTrue(site.corroborated)

    def test_layer_name_fallback_is_flagged_as_uncorroborated(self) -> None:
        """Without a certificate figure the measurement is still reported, but not vouched for."""
        site = build_site_geometry(_default_semantic())

        self.assertEqual(site.match_method, "layer-name")
        self.assertFalse(site.corroborated)
        self.assertTrue(any("layer name only" in w for w in site.warnings))

    def test_a_plot_sized_polygon_wins_over_a_boundary_layer_name(self) -> None:
        """The certificate outranks the layer name: a drawing may name any layer 'site'."""
        semantic = _semantic([
            _entity("decoy", "site boundary", [(0.0, 0.0), (99000.0, 0.0), (99000.0, 99000.0), (0.0, 99000.0)]),
            _entity("plot-1", "A-Wall", PLOT),
            _entity("foot-1", "A-Wall", FOOTPRINT),
        ])
        site = build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(site.plot_entity_id, "plot-1")
        self.assertEqual(site.match_method, "certificate-area")

    def test_no_matching_plot_yields_nothing_rather_than_a_guess(self) -> None:
        semantic = _semantic([_entity("foot-1", "A-Wall", FOOTPRINT)])

        self.assertIsNone(build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM))

    def test_plot_without_any_outline_inside_it_yields_nothing(self) -> None:
        semantic = _semantic([_entity("plot-1", "plot", PLOT)])

        self.assertIsNone(build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM))


class TestDegradesSafely(unittest.TestCase):
    def test_non_millimetre_geometry_is_declined(self) -> None:
        """Every conversion here divides by 1000; a different unit would scale silently."""
        semantic = _default_semantic()
        semantic["units"]["canonical_unit"] = "METERS"

        self.assertIsNone(build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM))

    def test_sub_polygon_noise_is_ignored(self) -> None:
        """Furniture and hatch fragments produce thousands of tiny faces."""
        semantic = _default_semantic()
        semantic["entities"].append(_entity("noise", "A-Furniture", [(1.0, 1.0), (5.0, 1.0), (5.0, 5.0)]))
        site = build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM)

        self.assertEqual(site.footprint_entity_id, "foot-1")

    def test_malformed_entities_do_not_abort_the_measurement(self) -> None:
        semantic = _default_semantic()
        semantic["entities"] = [
            {"entity_id": "bad-1", "type": "LWPOLYLINE", "layer": "plot"},              # no geometry
            {"entity_id": "bad-2", "type": "LINE", "layer": "plot", "geometry": {"points": "nope"}},
            {"entity_id": "bad-3", "type": "LWPOLYLINE", "layer": "plot",
             "geometry": {"points": [[0.0, 0.0], [1.0, 1.0]]}},                          # under 3 points
        ] + semantic["entities"]

        self.assertIsNotNone(build_site_geometry(semantic, plot_area_sqm=PLOT_AREA_SQM))

    def test_missing_directory_or_artifact_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(read_site_geometry(None))
            self.assertIsNone(read_site_geometry(Path(tmp) / "nope"))
            self.assertIsNone(read_site_geometry(tmp))  # exists, but holds no dxf_semantic.json

    def test_unreadable_artifact_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dxf_semantic.json").write_text("{not json", encoding="utf-8")

            self.assertIsNone(read_site_geometry(tmp))

    def test_reads_from_an_extraction_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dxf_semantic.json").write_text(
                json.dumps(_default_semantic()), encoding="utf-8"
            )
            site = read_site_geometry(tmp, plot_area_sqm=PLOT_AREA_SQM)

            self.assertIsNotNone(site)
            self.assertTrue(site.source.endswith("dxf_semantic.json"))
            self.assertAlmostEqual(site.plot_area_sqm, PLOT_AREA_SQM, places=2)


if __name__ == "__main__":
    unittest.main()
