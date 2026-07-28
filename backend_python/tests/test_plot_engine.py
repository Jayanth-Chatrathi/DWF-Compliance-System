"""Tests for compliance/plot_engine.py -- the municipal plot rules behind the PDF report.

The focus is the split between measured and annotation-derived findings. Every rule has to work
without `SiteGeometry` (that is what a job with no usable extraction gets, and what every job got
before the geometry was wired in) and has to *change its answer* when the geometry contradicts
the callouts -- which on the sample submission it does: the modal SETBACK callout reads 3 m while
two plot edges measure under 3 m of clear distance.
"""

from __future__ import annotations

import unittest

from compliance.plot_engine import evaluate_plot_compliance
from design.models import DesignModel, SetbackAnnotation, Unit
from design.site_geometry import PlotEdge, SiteGeometry
from guidelines.models import PlanningRules, PlotInfo

ADJACENCY_CONDITION = "Adjacent to the neighboring plot as shown in the statement"


def _design(**overrides) -> DesignModel:
    model = DesignModel(
        source_drawing="input.dwg",
        plot_no="9903",
        plot_no_candidates=["9901", "9903"],
        floors_present=["ground", "mezzanine", "first"],
        occupiable_floors=["ground", "mezzanine", "first"],
        height_code="G+M+1",
        uses_present=["commercial", "residential"],
        units=[Unit(label="SHOP-01", kind="commercial", floor="ground", area_sqm=50.91)],
        setbacks=[SetbackAnnotation(label="SETBACK", value_m=3.0, block="*D1")],
        annotated_setback_m=3.0,
        commercial_corridor_width_m=3.0,
    )
    for key, value in overrides.items():
        setattr(model, key, value)
    return model


def _rules(**overrides) -> PlanningRules:
    rules = PlanningRules(
        plot=PlotInfo(plot_no="9903", area_sqm=645.0, dimensions_m={"front": 30.0, "side": 21.5}),
        permitted_use=["commercial", "office", "residential"],
        permitted_floors=["ground", "mezzanine", "first"],
        height_code="G+M+1",
        setback_side_m=3.0,
        setback_rear_m=3.0,
        conditions=[ADJACENCY_CONDITION, "Finishing category according to the approved conditions manual"],
    )
    for key, value in overrides.items():
        setattr(rules, key, value)
    return rules


def _site(clearances=(3.0, 0.0, 0.0, 1.93), **overrides) -> SiteGeometry:
    lengths = [30.0, 21.5, 30.0, 21.5]
    site = SiteGeometry(
        source="/jobs/x/dxf_semantic.json",
        plot_area_sqm=645.0,
        plot_side_lengths_m=lengths,
        footprint_area_sqm=557.03,
        built_up_area_sqm=518.64,
        coverage_pct=80.41,
        edges=[PlotEdge(index=i, length_m=lengths[i], clearance_m=c) for i, c in enumerate(clearances)],
        plot_layer="plot",
        plot_entity_id="6CC601",
        footprint_layer="plot",
        footprint_entity_id="6CC602",
        match_method="certificate-area",
        corroborated=True,
        view_count=8,
        built_up_spread_sqm=(499.5, 518.64),
    )
    for key, value in overrides.items():
        setattr(site, key, value)
    return site


def _find(report, rule_id):
    return next(e for e in report.evaluations if e.rule_id == rule_id)


class TestSetbackFromGeometry(unittest.TestCase):
    def test_measured_breach_fails_even_though_the_callout_passes(self) -> None:
        """The headline case: 24 callouts read 3 m, the building sits on two boundaries."""
        annotated = _find(evaluate_plot_compliance(_design(), _rules()), "R-PLOT-SETBACK")
        measured = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(annotated.status, "PASSED")
        self.assertEqual(measured.status, "FAILED")
        self.assertGreater(measured.confidence, annotated.confidence)

    def test_one_edge_is_exempted_as_the_road_frontage(self) -> None:
        """The conditions exempt the front, and geometry cannot say which edge that is."""
        site = _site(clearances=(0.0, 3.0, 3.5, 3.0))  # only the (unknown) frontage is tight
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "PASSED")
        self.assertEqual(evaluation.evidence["frontage_exempt_clearance_m"], 0.0)
        self.assertEqual(evaluation.evidence["regulated_clearances_m"], [3.0, 3.0, 3.5])

    def test_two_tight_edges_fail_under_every_frontage_assignment(self) -> None:
        site = _site(clearances=(0.0, 2.0, 3.0, 3.0))
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertIn("whichever edge is the road frontage", evaluation.evidence["recommendation"])

    def test_every_measured_clearance_is_reported_as_evidence(self) -> None:
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(
            evaluation.evidence["measured_clearances_m"],
            [{"edge_length_m": 30.0, "clearance_m": 3.0}, {"edge_length_m": 21.5, "clearance_m": 0.0},
             {"edge_length_m": 30.0, "clearance_m": 0.0}, {"edge_length_m": 21.5, "clearance_m": 1.93}],
        )
        self.assertEqual(evaluation.evidence["observed_m"], 0.0)
        self.assertIn("6CC601", evaluation.provenance["design"])

    def test_a_zero_clearance_survives_into_the_observed_field(self) -> None:
        """`or`-chaining in the PDF renderer used to drop a measured 0.0 as falsy."""
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertIn("observed_m", evaluation.evidence)
        self.assertIsNotNone(evaluation.evidence["observed_m"])

    def test_disagreement_with_the_callouts_is_called_out(self) -> None:
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.evidence["annotated_setback_m"], 3.0)
        self.assertIn("not the minimum clear setback", evaluation.evidence["recommendation"])

    def test_boundary_adjacency_condition_is_surfaced_not_applied(self) -> None:
        """It may exempt the zero-clearance edges, but that is a human's call, not the engine's."""
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertEqual(evaluation.evidence["adjacency_conditions"], [ADJACENCY_CONDITION])
        self.assertIn(ADJACENCY_CONDITION, evaluation.evidence["recommendation"])

    def test_unrelated_conditions_are_not_read_as_adjacency_permission(self) -> None:
        rules = _rules(conditions=[
            "Submit preliminary design for study according to the approved manual (QR Code attached)",
            "Ensure window height matches the adjacent building in height, color, and architectural style",
            "Coordinate with the neighbor immediately before design",
        ])
        evaluation = _find(evaluate_plot_compliance(_design(), rules, site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.evidence["adjacency_conditions"], [])


class TestSetbackFallback(unittest.TestCase):
    def test_without_geometry_the_modal_callout_is_used_at_medium_confidence(self) -> None:
        evaluation = _find(evaluate_plot_compliance(_design(), _rules()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "PASSED")
        self.assertEqual(evaluation.confidence, 0.6)
        self.assertIn("SETBACK callouts", evaluation.evidence["method"])
        self.assertIn("not_measured_because", evaluation.evidence)

    def test_a_callout_below_the_requirement_still_fails(self) -> None:
        evaluation = _find(
            evaluate_plot_compliance(_design(annotated_setback_m=1.5), _rules()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")

    def test_no_requirement_and_no_measurement_warns(self) -> None:
        rules = _rules(setback_side_m=None, setback_rear_m=None)
        evaluation = _find(evaluate_plot_compliance(_design(), rules), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "WARNING")

    def test_geometry_without_a_stated_requirement_still_falls_back(self) -> None:
        """Nothing to test the measurement against, so it must not be reported as a verdict."""
        rules = _rules(setback_side_m=None, setback_rear_m=None)
        evaluation = _find(evaluate_plot_compliance(_design(), rules, site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "WARNING")
        self.assertEqual(evaluation.confidence, 0.4)


class TestCoverage(unittest.TestCase):
    def test_measured_coverage_replaces_not_applicable(self) -> None:
        without = _find(evaluate_plot_compliance(_design(), _rules()), "R-PLOT-COVERAGE")
        with_geometry = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-COVERAGE")

        self.assertEqual(without.status, "NOT_APPLICABLE")
        self.assertEqual(with_geometry.status, "WARNING")
        self.assertEqual(with_geometry.evidence["observed_pct"], 80.41)
        self.assertEqual(with_geometry.evidence["built_up_area_sqm"], 518.64)
        self.assertEqual(with_geometry.evidence["plot_area_sqm"], 645.0)

    def test_it_stays_informational_because_no_limit_is_stated(self) -> None:
        """The coverage cap lives in the area-requirements manual, not the plot conditions."""
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-COVERAGE")

        self.assertEqual(evaluation.status, "WARNING")
        self.assertIn("approved", evaluation.evidence["required"])

    def test_annotated_percentage_is_kept_alongside_the_measurement(self) -> None:
        design = _design(built_up_pct=79.0)
        evaluation = _find(evaluate_plot_compliance(design, _rules(), site=_site()), "R-PLOT-COVERAGE")

        self.assertEqual(evaluation.evidence["annotated_pct"], 79.0)
        self.assertEqual(evaluation.evidence["observed_pct"], 80.41)


class TestPlotCorroboration(unittest.TestCase):
    def test_matching_geometry_and_certificate_pass(self) -> None:
        evaluation = _find(
            evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-AREA-CORROBORATION")

        self.assertEqual(evaluation.status, "PASSED")
        self.assertEqual(evaluation.evidence["measured_area_sqm"], 645.0)
        self.assertEqual(evaluation.evidence["certificate_area_sqm"], 645.0)

    def test_no_geometry_warns_rather_than_passing_silently(self) -> None:
        """A DWG embeds the neighbours' certificates too, so an unchecked pairing is a real risk."""
        evaluation = _find(evaluate_plot_compliance(_design(), _rules()), "R-PLOT-AREA-CORROBORATION")

        self.assertEqual(evaluation.status, "WARNING")
        self.assertLess(evaluation.confidence, 0.5)

    def test_uncorroborated_layer_name_match_warns(self) -> None:
        site = _site(match_method="layer-name", corroborated=False)
        evaluation = _find(
            evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-AREA-CORROBORATION")

        self.assertEqual(evaluation.status, "WARNING")


class TestReportShape(unittest.TestCase):
    def test_eight_rules_are_emitted_with_or_without_geometry(self) -> None:
        for site in (None, _site()):
            report = evaluate_plot_compliance(_design(), _rules(), site=site)
            self.assertEqual(len(report.evaluations), 8)
            self.assertEqual(report.summary["total"], 8)
            self.assertEqual(
                report.summary["passed"] + report.summary["failed"]
                + report.summary["warning"] + report.summary["not_applicable"],
                8,
            )

    def test_measured_breach_drives_the_overall_verdict(self) -> None:
        self.assertEqual(evaluate_plot_compliance(_design(), _rules()).summary["verdict"], "CONDITIONAL")
        self.assertEqual(
            evaluate_plot_compliance(_design(), _rules(), site=_site()).summary["verdict"],
            "NON_COMPLIANT",
        )

    def test_rule_ids_are_stable(self) -> None:
        """The RAG chunker and the frontend key off these; renaming one is a breaking change."""
        report = evaluate_plot_compliance(_design(), _rules(), site=_site())

        self.assertEqual(
            [e.rule_id for e in report.evaluations],
            ["R-PLOT-HEIGHT", "R-PLOT-USE", "R-PLOT-MEZZ-USE", "R-PLOT-SETBACK", "R-PLOT-PARKING",
             "R-PLOT-CORRIDOR-FRONTAGE", "R-PLOT-COVERAGE", "R-PLOT-AREA-CORROBORATION"],
        )

    def test_certificate_plot_number_is_adopted_when_corroborated(self) -> None:
        design = _design(plot_no="9901", plot_no_candidates=["9901", "9903"])
        evaluate_plot_compliance(design, _rules(), site=_site())

        self.assertEqual(design.plot_no, "9903")


if __name__ == "__main__":
    unittest.main()
