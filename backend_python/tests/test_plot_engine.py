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


def _site(clearances=(3.0, 0.0, 0.0, 1.93), views=None, **overrides) -> SiteGeometry:
    lengths = [30.0, 21.5, 30.0, 21.5]
    overrides.setdefault("view_clearances_m", list(views) if views else [list(clearances)])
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
            [{"edge_length_m": 30.0, "clearance_m": 3.0, "encroachment_m": 0.0},
             {"edge_length_m": 21.5, "clearance_m": 0.0, "encroachment_m": 0.0},
             {"edge_length_m": 30.0, "clearance_m": 0.0, "encroachment_m": 0.0},
             {"edge_length_m": 21.5, "clearance_m": 1.93, "encroachment_m": 0.0}],
        )
        # The headline figure is the genuine shortfall, not the boundary-attached edge -- see
        # TestSetbackBreachDescription for why, and for the case where 0.0 *is* the right answer.
        self.assertEqual(evaluation.evidence["observed_m"], 1.93)
        self.assertIn("6CC601", evaluation.provenance["design"])

    def test_a_zero_clearance_survives_into_the_observed_field(self) -> None:
        """`or`-chaining in the PDF renderer used to drop a measured 0.0 as falsy."""
        site = _site(clearances=(0.0, 0.0, 3.5, 3.2))   # no shortfall, so observed really is 0.0
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertIn("observed_m", evaluation.evidence)
        self.assertEqual(evaluation.evidence["observed_m"], 0.0)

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


class TestSetbackBreachDescription(unittest.TestCase):
    """A party wall and a 1.1 m shortfall are both breaches, but they are not the same finding.

    The engine used to report "2 plot edge(s) are within 3 m" while, in the same sentence,
    quoting the certificate condition that permits one of them to be on the boundary.
    """

    def test_boundary_attached_and_short_edges_are_counted_separately(self) -> None:
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.evidence["edges_short_of_requirement_m"], [1.93])
        self.assertEqual(evaluation.evidence["edges_built_on_boundary"], 1)
        self.assertIn("fall short of the required 3 m", evaluation.evidence["recommendation"])
        self.assertIn("built hard against the boundary", evaluation.evidence["recommendation"])

    def test_observed_reports_the_shortfall_not_the_party_wall(self) -> None:
        """0 m against a boundary the certificate may permit is not the number to headline."""
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.evidence["observed_m"], 1.93)

    def test_a_boundary_edge_still_counts_toward_the_verdict(self) -> None:
        """The exemption is a reviewer's call: nothing is auto-applied, only worded differently."""
        site = _site(clearances=(0.0, 0.0, 3.5, 3.2))
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertEqual(evaluation.evidence["edges_short_of_requirement_m"], [])
        self.assertEqual(evaluation.evidence["edges_built_on_boundary"], 1)
        self.assertEqual(evaluation.evidence["observed_m"], 0.0)

    def test_a_single_boundary_edge_is_absorbed_by_the_frontage_exemption(self) -> None:
        site = _site(clearances=(0.0, 3.0, 3.5, 3.2))
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "PASSED")

    def test_the_annotation_disagreement_note_quotes_the_shortfall(self) -> None:
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=_site()), "R-PLOT-SETBACK")

        self.assertIn("callouts read 3 m but the building measures 1.93 m", evaluation.evidence["recommendation"])


class TestEncroachmentIsNotAZeroSetback(unittest.TestCase):
    """A building that crosses its boundary and one built neatly against it both measure
    0.0 m clear, because a clearance is a distance and cannot go negative. They are
    different findings and the report used to give them the same words -- and offer the
    party-wall condition as the explanation for an outline 2.075 m over the line.
    """

    def _encroaching_site(self) -> SiteGeometry:
        # Edge 1 is crossed; edge 2 sits exactly on the boundary without crossing.
        site = _site(clearances=(3.0, 0.0, 0.0, 1.93))
        site.edges[1].encroachment_m = 2.075
        site.edges[1].encroachment_width_m = 18.5
        site.encroachment_area_sqm = 38.39
        return site

    def test_encroaching_edge_is_reported_as_an_encroachment(self) -> None:
        evaluation = _find(
            evaluate_plot_compliance(_design(), _rules(), site=self._encroaching_site()),
            "R-PLOT-SETBACK",
        )

        self.assertEqual(
            evaluation.evidence["encroaching_edges"],
            [{"edge_index": 1, "beyond_boundary_m": 2.075, "along_edge_m": 18.5}],
        )
        self.assertEqual(evaluation.evidence["encroachment_area_sqm"], 38.39)
        self.assertIn("crosses 1 plot edge", evaluation.evidence["recommendation"])
        self.assertIn("2.075 m beyond the boundary", evaluation.evidence["recommendation"])

    def test_party_wall_condition_is_not_offered_for_the_encroachment(self) -> None:
        """Permission to build up to a boundary is not permission to build across it."""
        evaluation = _find(
            evaluate_plot_compliance(_design(), _rules(), site=self._encroaching_site()),
            "R-PLOT-SETBACK",
        )

        self.assertIn("NOT explained by a party-wall/adjacency condition",
                      evaluation.evidence["recommendation"])

    def test_the_genuine_boundary_edge_keeps_its_party_wall_reading(self) -> None:
        """Edge 2 touches without crossing, so the adjacency condition still applies to it."""
        evaluation = _find(
            evaluate_plot_compliance(_design(), _rules(), site=self._encroaching_site()),
            "R-PLOT-SETBACK",
        )

        recommendation = evaluation.evidence["recommendation"]
        self.assertIn("built hard against the boundary (0 m) without crossing it", recommendation)
        self.assertIn(ADJACENCY_CONDITION, recommendation)

    def test_the_front_projection_clause_is_cited_not_the_adjacency_one(self) -> None:
        rules = _rules(setback_front_note="بروز جمالي أو مظلات وفق الكتيب المعتمد")
        evaluation = _find(
            evaluate_plot_compliance(_design(), rules, site=self._encroaching_site()),
            "R-PLOT-SETBACK",
        )

        recommendation = evaluation.evidence["recommendation"]
        self.assertIn("بروز جمالي أو مظلات وفق الكتيب المعتمد", recommendation)
        self.assertIn("decorative projections and canopies rather than floor area", recommendation)

    def test_an_encroachment_cannot_be_absorbed_by_the_frontage_exemption(self) -> None:
        """The tightest edge is set aside as the presumed road frontage. A frontage
        exemption permits a projection over the street, never occupation of a
        neighbouring plot, so it must not turn an encroachment into a PASS."""
        site = _site(clearances=(0.0, 3.0, 3.5, 3.2))
        site.edges[0].encroachment_m = 1.2
        site.edges[0].encroachment_width_m = 4.0
        site.encroachment_area_sqm = 4.8

        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertIn("crosses 1 plot edge", evaluation.evidence["recommendation"])

    def test_a_compliant_site_reports_no_encroachment(self) -> None:
        site = _site(clearances=(3.0, 3.1, 3.5, 3.2))
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "PASSED")
        self.assertEqual(evaluation.evidence["encroaching_edges"], [])


class TestSetbackUsesTheBindingView(unittest.TestCase):
    """Coverage picks the largest storey; a setback binds on the tightest one."""

    VIEWS = [
        [3.0, 0.0, 0.0, 3.0],      # roof
        [3.0, 0.0, 0.0, 1.93],     # the view coverage was measured on
        [3.187, 0.0, 0.0, 1.914],  # tighter storey - this must drive the verdict
    ]

    def test_tightest_view_drives_the_evaluation(self) -> None:
        site = _site(clearances=(3.0, 0.0, 0.0, 1.93), views=self.VIEWS)
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.evidence["binding_clearances_m"], [0.0, 0.0, 1.914, 3.187])
        self.assertEqual(evaluation.evidence["observed_m"], 1.914)
        self.assertEqual(evaluation.evidence["views_measured"], site.view_count)

    def test_coverage_view_is_still_reported_for_reconciliation(self) -> None:
        """Both numbers appear, so a reviewer can see which view produced which."""
        site = _site(clearances=(3.0, 0.0, 0.0, 1.93), views=self.VIEWS)
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual([e["clearance_m"] for e in evaluation.evidence["measured_clearances_m"]],
                         [3.0, 0.0, 0.0, 1.93])

    def test_a_pass_requires_every_view_to_pass(self) -> None:
        site = _site(clearances=(3.2, 3.0, 0.0, 3.1), views=[[3.2, 3.0, 0.0, 3.1], [3.2, 1.0, 0.0, 3.1]])
        evaluation = _find(evaluate_plot_compliance(_design(), _rules(), site=site), "R-PLOT-SETBACK")

        self.assertEqual(evaluation.status, "FAILED")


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


class TestMezzanineUseRestriction(unittest.TestCase):
    """The one condition on this certificate a drawing can outright disprove.

    The plot permits residential; the mezzanine clause withholds it on that floor alone. Reading
    unit labels, this rule could only ever answer "use not labelled" and warn -- on a drawing that
    draws three kitchens and a studio on the mezzanine plan. The per-storey placement resolved by
    design/depiction.py is what turns that into a finding.
    """

    def _resolved(self, **overrides) -> DesignModel:
        """A design whose storey plans were resolved (what apply_depiction leaves behind)."""
        return _design(view_floors={"0": "ground", "1": "mezzanine", "2": "first"}, **overrides)

    @staticmethod
    def _restricted(**overrides) -> PlanningRules:
        """The sample's certificate: residential plot-wide, withheld on the mezzanine."""
        return _rules(mezzanine_residential_allowed=False, **overrides)

    def test_dwellings_on_the_mezzanine_fail_the_rule(self) -> None:
        design = self._resolved(dwellings_by_floor={"ground": 1, "mezzanine": 3, "first": 6})
        evaluation = _find(evaluate_plot_compliance(design, self._restricted()), "R-PLOT-MEZZ-USE")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertEqual(evaluation.evidence["mezzanine_dwellings"], 3)
        self.assertIn("3 dwelling(s)", evaluation.evidence["observed"])

    def test_a_studio_on_the_mezzanine_fails_even_with_no_kitchen(self) -> None:
        """A studio's kitchenette is not always labelled KITCHEN, so the unit itself has to count."""
        design = self._resolved(
            units=[Unit(label="STUDIO", kind="studio", floor="mezzanine", area_sqm=None)],
        )
        evaluation = _find(evaluate_plot_compliance(design, self._restricted()), "R-PLOT-MEZZ-USE")

        self.assertEqual(evaluation.status, "FAILED")
        self.assertEqual(evaluation.evidence["mezzanine_home_units"], ["STUDIO"])

    def test_a_studio_on_another_floor_does_not_fail_it(self) -> None:
        """Scope is the point of this rule: the plot-wide permission covers every other storey."""
        design = self._resolved(
            units=[Unit(label="STUDIO", kind="studio", floor="ground", area_sqm=None)],
        )
        evaluation = _find(evaluate_plot_compliance(design, self._restricted()), "R-PLOT-MEZZ-USE")

        self.assertEqual(evaluation.status, "PASSED")

    def test_a_resolved_mezzanine_with_no_dwelling_passes(self) -> None:
        evaluation = _find(evaluate_plot_compliance(self._resolved(), self._restricted()), "R-PLOT-MEZZ-USE")

        self.assertEqual(evaluation.status, "PASSED")
        self.assertEqual(evaluation.evidence["observed"], "no dwelling drawn on the mezzanine plan")

    def test_unresolved_storey_plans_still_warn(self) -> None:
        """The fallback: no plan views means nothing can be said, and silence is not a pass."""
        evaluation = _find(evaluate_plot_compliance(_design(), self._restricted()), "R-PLOT-MEZZ-USE")

        self.assertEqual(evaluation.status, "WARNING")
        self.assertIn("storey plans", evaluation.evidence["observed"])

    def test_an_unrestricted_mezzanine_is_not_applicable(self) -> None:
        design = self._resolved(dwellings_by_floor={"mezzanine": 3})
        rules = _rules(mezzanine_residential_allowed=True)

        self.assertEqual(_find(evaluate_plot_compliance(design, rules), "R-PLOT-MEZZ-USE").status,
                         "NOT_APPLICABLE")

    def test_no_mezzanine_floor_is_not_applicable(self) -> None:
        design = self._resolved(floors_present=["ground", "first"])

        self.assertEqual(_find(evaluate_plot_compliance(design, self._restricted()), "R-PLOT-MEZZ-USE").status,
                         "NOT_APPLICABLE")

    def test_the_breach_reaches_the_overall_verdict(self) -> None:
        """Without geometry the report was only ever CONDITIONAL, so this was invisible."""
        design = self._resolved(dwellings_by_floor={"mezzanine": 3})

        self.assertEqual(evaluate_plot_compliance(design, self._restricted()).summary["verdict"],
                         "NON_COMPLIANT")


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

    def test_adopting_the_certificate_records_it_as_the_source(self) -> None:
        """Provenance separates a reconciled plot number from the drawing's guess.

        The drawing cannot elect its own subject plot -- its title block and the
        survey's parcel labels routinely disagree -- so a consumer needs to know
        whether plot_no survived reconciliation or is still provisional.
        """
        design = _design(plot_no="9904", plot_no_candidates=["9904", "9903"])
        design.plot_no_source = "title_block"
        evaluate_plot_compliance(design, _rules(), site=_site())

        self.assertEqual(design.plot_no, "9903")
        self.assertEqual(design.plot_no_source, "certificate")

    def test_uncorroborated_certificate_plot_leaves_the_drawing_value_alone(self) -> None:
        design = _design(plot_no="9904", plot_no_candidates=["9904", "9902"])
        design.plot_no_source = "title_block"
        evaluate_plot_compliance(design, _rules(), site=_site())

        self.assertEqual(design.plot_no, "9904")
        self.assertEqual(design.plot_no_source, "title_block")


if __name__ == "__main__":
    unittest.main()
