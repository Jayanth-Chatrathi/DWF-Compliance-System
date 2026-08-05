"""Tests for design/depiction.py -- turning label occurrences into physical counts.

A submission sheet draws each storey separately and then draws the whole building again in
elevation and section, so a raw label tally counts depictions. Every count the assistant could
give was consequently an "upper bound". These exercise the three rules that resolve it:
labels inside a storey plan belong to that storey, labels outside every plan are another
projection of something already counted, and a vertical element drawn on every storey plan is
one object.
"""

from __future__ import annotations

import unittest

from design.depiction import (
    DepictionAnalysis,
    analyse_depiction,
    apply_depiction,
    infer_view_floors,
    plan_view_boxes,
)
from design.annotations import MEZZANINE_UNLABELLED_WARNING, UNPLACED_WARNING_PREFIX
from design.models import DesignModel, Unit


class _Poly:
    def __init__(self, bounds):
        self.bounds = bounds


# Three storey plans, 100 wide and 100 tall, laid out left to right 200 apart -- the sample's
# arrangement in miniature.
GROUND = (0.0, 0.0, 100.0, 100.0)
MEZZ = (200.0, 0.0, 300.0, 100.0)
FIRST = (400.0, 0.0, 500.0, 100.0)
VIEWS = [GROUND, MEZZ, FIRST]


def _in(view, dx, dy):
    return view[0] + dx, view[1] + dy


def _unit(design, label):
    """Look a unit up by label -- apply_depiction re-sorts the schedule by storey."""
    return next(u for u in design.units if u.label == label)


class TestPlanViewBoxes(unittest.TestCase):
    def test_bounds_are_sorted_left_to_right(self) -> None:
        boxes = plan_view_boxes([_Poly(FIRST), _Poly(GROUND), _Poly(MEZZ)])

        self.assertEqual(boxes, [GROUND, MEZZ, FIRST])

    def test_identical_polygons_collapse(self) -> None:
        """A sheet often carries the plot outline and a setting-out layout over it; a
        label inside both must not be counted twice."""
        boxes = plan_view_boxes([_Poly(GROUND), _Poly(GROUND), _Poly(MEZZ)])

        self.assertEqual(boxes, [GROUND, MEZZ])

    def test_objects_without_bounds_are_skipped(self) -> None:
        self.assertEqual(plan_view_boxes([object(), _Poly(GROUND)]), [GROUND])


class TestPerStoreyCounting(unittest.TestCase):
    def test_labels_are_summed_across_storeys(self) -> None:
        """A bathroom on the mezzanine and one on the first floor are two bathrooms."""
        texts = [("BATH", *_in(GROUND, 10, 10)), ("BATH", *_in(GROUND, 50, 10)),
                 ("BATH", *_in(MEZZ, 10, 10)),
                 ("BATH", *_in(FIRST, 10, 10)), ("BATH", *_in(FIRST, 60, 60))]
        analysis = analyse_depiction(texts, VIEWS)

        bath = analysis.labels["BATH"]
        self.assertEqual(bath.per_view, {0: 2, 1: 1, 2: 2})
        self.assertEqual(bath.physical_count, 5)
        self.assertEqual(bath.basis, "summed_across_storeys")

    def test_labels_outside_every_plan_are_depiction_not_objects(self) -> None:
        """Elevation and section linework re-labels what the plans already show."""
        texts = [("BATH", *_in(GROUND, 10, 10)),
                 ("BATH", 1000.0, 1000.0), ("BATH", 1200.0, 1000.0)]
        analysis = analyse_depiction(texts, VIEWS)

        bath = analysis.labels["BATH"]
        self.assertEqual(bath.occurrences, 3)
        self.assertEqual(bath.depiction_occurrences, 2)
        self.assertEqual(bath.physical_count, 1)

    def test_a_label_only_ever_drawn_in_section_yields_no_count(self) -> None:
        """It is depicted, so it exists -- but no plan places it, so the drawing does
        not say how many there are. Reporting the section tally would be an invention."""
        analysis = analyse_depiction([("PARAPET", 1000.0, 1000.0)], VIEWS)

        parapet = analysis.labels["PARAPET"]
        self.assertEqual(parapet.physical_count, 0)
        self.assertEqual(parapet.basis, "no_plan_view_occurrence")


class TestVerticalElements(unittest.TestCase):
    def test_a_lift_on_every_storey_plan_is_one_lift(self) -> None:
        """A lift shaft passes through the storeys it serves. Summing gives one lift
        per floor -- the sample's 5 LIFT labels for a single lift."""
        texts = [("LIFT", *_in(view, 40, 40)) for view in VIEWS]
        texts += [("LIFT", 1000.0, 1000.0), ("LIFT", 1200.0, 1000.0)]  # sections
        analysis = analyse_depiction(texts, VIEWS)

        lift = analysis.labels["LIFT"]
        self.assertEqual(lift.occurrences, 5)
        self.assertEqual(lift.physical_count, 1)
        self.assertEqual(lift.basis, "one_per_building_vertical_element")

    def test_two_lifts_per_storey_are_two_lifts(self) -> None:
        texts = []
        for view in VIEWS:
            texts += [("LIFT", *_in(view, 40, 40)), ("LIFT", *_in(view, 60, 40))]
        analysis = analyse_depiction(texts, VIEWS)

        self.assertEqual(analysis.labels["LIFT"].physical_count, 2)

    def test_stairs_and_shafts_are_treated_the_same_way(self) -> None:
        texts = []
        for token in ("STAIR", "SHAFT", "ELEVATOR"):
            texts += [(token, *_in(view, 40, 40)) for view in VIEWS]
        analysis = analyse_depiction(texts, VIEWS)

        for token in ("STAIR", "SHAFT", "ELEVATOR"):
            self.assertEqual(analysis.labels[token].physical_count, 1, token)

    def test_a_word_merely_containing_a_vertical_token_is_not_vertical(self) -> None:
        """Matching is on whole words: "UPLIFTED" contains "LIFT" but is not a lift.

        Each view is given a distinguishing label so the duplicate-view rule (identical
        content at identical offsets) does not collapse them first.
        """
        texts = []
        for index, view in enumerate(VIEWS):
            texts.append(("UPLIFTED", *_in(view, 40, 40)))
            texts.append((f"ROOM-{index}", *_in(view, 10, 10)))
        analysis = analyse_depiction(texts, VIEWS)

        self.assertEqual(analysis.labels["UPLIFTED"].physical_count, 3)
        self.assertEqual(analysis.labels["UPLIFTED"].basis, "summed_across_storeys")

    def test_a_vertical_token_as_a_whole_word_is_vertical(self) -> None:
        texts = []
        for index, view in enumerate(VIEWS):
            texts.append(("LIFT LOBBY", *_in(view, 40, 40)))
            texts.append((f"ROOM-{index}", *_in(view, 10, 10)))
        analysis = analyse_depiction(texts, VIEWS)

        self.assertEqual(analysis.labels["LIFT LOBBY"].physical_count, 1)


class TestDuplicateViews(unittest.TestCase):
    def test_the_same_storey_drawn_twice_is_counted_once(self) -> None:
        """Two plans of one storey would otherwise be summed as two storeys."""
        texts = [("BATH", *_in(GROUND, 10, 10)), ("KITCHEN", *_in(GROUND, 50, 50))]
        texts += [("BATH", *_in(MEZZ, 10, 10)), ("KITCHEN", *_in(MEZZ, 50, 50))]
        analysis = analyse_depiction(texts, VIEWS)

        self.assertEqual(analysis.duplicate_view_count, 1)
        self.assertEqual(analysis.plan_view_count, 2)
        self.assertEqual(analysis.labels["BATH"].physical_count, 1)

    def test_storeys_that_differ_are_kept_apart(self) -> None:
        texts = [("BATH", *_in(GROUND, 10, 10))]
        texts += [("BATH", *_in(MEZZ, 10, 10)), ("BATH", *_in(MEZZ, 70, 70))]
        analysis = analyse_depiction(texts, VIEWS)

        self.assertEqual(analysis.duplicate_view_count, 0)
        self.assertEqual(analysis.labels["BATH"].physical_count, 3)

    def test_empty_views_are_not_treated_as_duplicates_of_each_other(self) -> None:
        """Two views both holding no labels is not evidence they draw the same thing."""
        analysis = analyse_depiction([("BATH", *_in(GROUND, 10, 10))], VIEWS)

        self.assertEqual(analysis.duplicate_view_count, 0)


class TestViewFloorNaming(unittest.TestCase):
    def test_tenancy_labels_name_the_storey_they_are_drawn_on(self) -> None:
        texts = [("SHOP-01", *_in(GROUND, 10, 10)), ("MEZZANINE-01", *_in(MEZZ, 10, 10))]
        analysis = analyse_depiction(texts, VIEWS)
        floors = infer_view_floors(analysis.labels, {"SHOP-": "ground", "MEZZANINE-": "mezzanine"})

        self.assertEqual(floors, {0: "ground", 1: "mezzanine"})


class TestApplyToDesignModel(unittest.TestCase):
    def _analysis(self):
        texts = [("SHOP-01", *_in(GROUND, 10, 10)), ("KITCHEN", *_in(GROUND, 20, 20)),
                 ("MEZZANINE-01", *_in(MEZZ, 10, 10)),
                 ("KITCHEN", *_in(MEZZ, 20, 20)), ("KITCHEN", *_in(MEZZ, 40, 40)),
                 ("KITCHEN", *_in(FIRST, 20, 20)), ("KITCHEN", *_in(FIRST, 60, 60)),
                 ("LIFT", *_in(GROUND, 80, 80)), ("LIFT", *_in(MEZZ, 80, 80)),
                 ("LIFT", *_in(FIRST, 80, 80))]
        analysis = analyse_depiction(texts, VIEWS)
        analysis.view_floors = infer_view_floors(
            analysis.labels, {"SHOP-": "ground", "MEZZANINE-": "mezzanine"}
        )
        return analysis

    def _design(self):
        return DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine", "first"],
            dwelling_room_counts={"KITCHEN": 5},
        )

    def test_unnamed_storey_plan_is_named_by_elimination(self) -> None:
        """The sample's first floor carries no tenancy label at all, so nothing but
        elimination can identify its plan."""
        design = self._design()
        apply_depiction(design, self._analysis())

        self.assertEqual(design.view_floors, {"0": "ground", "1": "mezzanine", "2": "first"})

    def test_dwellings_are_reported_per_storey(self) -> None:
        design = self._design()
        apply_depiction(design, self._analysis())

        self.assertEqual(design.dwellings_by_floor, {"ground": 1, "mezzanine": 2, "first": 2})

    def test_dwelling_room_counts_become_physical_counts(self) -> None:
        design = self._design()
        apply_depiction(design, self._analysis())

        self.assertEqual(design.dwelling_room_counts["KITCHEN"], 5)

    def test_physical_counts_reach_the_model(self) -> None:
        design = self._design()
        apply_depiction(design, self._analysis())

        self.assertEqual(design.label_physical_counts["LIFT"], 1)
        self.assertEqual(design.label_physical_counts["KITCHEN"], 5)

    def test_elimination_does_not_fire_when_two_storeys_are_unnamed(self) -> None:
        """Guessing between two candidates would be a coin flip stated as a fact."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine", "first"],
            dwelling_room_counts={"KITCHEN": 3},
        )
        texts = [("KITCHEN", *_in(view, 20, 20)) for view in VIEWS]
        analysis = analyse_depiction(texts, VIEWS)
        apply_depiction(design, analysis)

        self.assertEqual(design.view_floors, {})

    def test_no_views_leaves_the_model_untouched(self) -> None:
        """A job with no reconcilable plot geometry keeps the raw label tallies, which
        the chunker then presents as upper bounds."""
        design = self._design()
        apply_depiction(design, DepictionAnalysis())

        self.assertEqual(design.label_physical_counts, {})
        self.assertEqual(design.dwelling_room_counts, {"KITCHEN": 5})

    def test_a_missing_design_is_tolerated(self) -> None:
        apply_depiction(None, self._analysis())  # must not raise


class TestUnitsArePlacedByTheirPlanView(unittest.TestCase):
    """Which storey a unit is on, from the plan it is drawn in rather than from a block vote.

    `build_design_model` can only read floor-plan titles out of a label's *owning block*, and a
    sheet drawn in model space puts every storey's plan in one block -- so it either attributes
    the whole schedule to one storey or declines for all of them, depending on how Aspose
    apportions entities to blocks. The sample's STUDIO came out on the ground floor that way. It
    is drawn on the mezzanine, where the permit prohibits residential.
    """

    def _analysis(self, *texts):
        analysis = analyse_depiction(list(texts), VIEWS)
        analysis.view_floors = infer_view_floors(
            analysis.labels, {"SHOP-": "ground", "MEZZANINE-": "mezzanine"}
        )
        return analysis

    def test_a_unit_is_moved_to_the_storey_it_is_drawn_on(self) -> None:
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            units=[Unit(label="STUDIO", kind="studio", floor="ground", area_sqm=None)],
        )
        # As the sample draws it: MEZZANINE-01 names the view, and STUDIO sits inside it
        # carrying no storey in its own name.
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("MEZZANINE-01", *_in(MEZZ, 10, 10)),
            ("STUDIO", *_in(MEZZ, 50, 50)),
        ))

        self.assertEqual(_unit(design, "STUDIO").floor, "mezzanine")

    def test_a_unit_in_an_unnamed_view_is_left_alone(self) -> None:
        """No name for the view means no answer -- placing it would be a guess."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            units=[Unit(label="STUDIO", kind="studio", floor="ground", area_sqm=None)],
        )
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("STUDIO", *_in(MEZZ, 50, 50)),
        ))

        self.assertEqual(_unit(design, "STUDIO").floor, "ground")

    def test_a_unit_with_no_floor_at_all_is_placed(self) -> None:
        """What a licensed parse leaves behind: the block names three plans, so text declines."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            units=[Unit(label="SHOP-01", kind="commercial", floor="", area_sqm=50.91)],
        )
        apply_depiction(design, self._analysis(("SHOP-01", *_in(GROUND, 10, 10))))

        self.assertEqual(_unit(design, "SHOP-01").floor, "ground")

    def test_a_unit_drawn_across_two_storeys_is_left_alone(self) -> None:
        """Genuinely ambiguous, and a guess here decides a compliance verdict."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            units=[Unit(label="STORE", kind="commercial", floor="ground", area_sqm=None)],
        )
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("MEZZANINE-01", *_in(MEZZ, 10, 10)),
            ("STORE", *_in(GROUND, 40, 40)), ("STORE", *_in(MEZZ, 40, 40)),
        ))

        self.assertEqual(_unit(design, "STORE").floor, "ground")

    def test_a_unit_only_drawn_in_elevation_is_left_alone(self) -> None:
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground"],
            units=[Unit(label="SHOP-02", kind="commercial", floor="ground", area_sqm=None)],
        )
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("SHOP-02", 9000.0, 9000.0),
        ))

        self.assertEqual(_unit(design, "SHOP-02").floor, "ground")

    def test_a_unit_contradicting_its_own_name_is_reported(self) -> None:
        """A MEZZANINE-nn drawn on the ground plan is a defect, not something to resolve quietly."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            units=[Unit(label="MEZZANINE-09", kind="mezzanine_unit", floor="mezzanine")],
        )
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("MEZZANINE-09", *_in(GROUND, 50, 50)),
        ))

        self.assertEqual(_unit(design, "MEZZANINE-09").floor, "ground")
        self.assertTrue(any("contradicts itself" in w for w in design.warnings))

    def test_the_unplaced_warning_is_dropped_once_the_plans_place_them(self) -> None:
        """An artifact carrying both the answer and 'there is no answer' is worse than neither."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground"],
            units=[Unit(label="SHOP-01", kind="commercial", floor="", area_sqm=50.91)],
            warnings=[UNPLACED_WARNING_PREFIX + "SHOP-01. Their floor is left unspecified."],
        )
        apply_depiction(design, self._analysis(("SHOP-01", *_in(GROUND, 10, 10))))

        self.assertEqual(design.warnings, [])

    def test_the_mezzanine_caveat_is_dropped_once_the_plans_are_resolved(self) -> None:
        """It would otherwise contradict the compliance finding built from the same figures."""
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            warnings=[MEZZANINE_UNLABELLED_WARNING],
        )
        apply_depiction(design, self._analysis(("SHOP-01", *_in(GROUND, 10, 10))))

        self.assertEqual(design.warnings, [])

    def test_the_mezzanine_caveat_survives_when_no_view_resolved(self) -> None:
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine"],
            warnings=[MEZZANINE_UNLABELLED_WARNING],
        )
        apply_depiction(design, DepictionAnalysis())

        self.assertEqual(design.warnings, [MEZZANINE_UNLABELLED_WARNING])

    def test_units_still_unplaced_keep_a_warning(self) -> None:
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground"],
            units=[Unit(label="SHOP-01", kind="commercial", floor="", area_sqm=50.91),
                   Unit(label="STORE", kind="commercial", floor="", area_sqm=None)],
            warnings=[UNPLACED_WARNING_PREFIX + "SHOP-01, STORE. Their floor is left unspecified."],
        )
        apply_depiction(design, self._analysis(
            ("SHOP-01", *_in(GROUND, 10, 10)), ("STORE", 9000.0, 9000.0),
        ))

        self.assertEqual(len(design.warnings), 1)
        self.assertIn("STORE", design.warnings[0])
        self.assertNotIn("SHOP-01", design.warnings[0])


class TestSampleGroundTruth(unittest.TestCase):
    """The sample submission's own figures, in the proportions the drawing has them.

    These are the counts the sheet's ground truth states, and the reason this module
    exists: every one of them used to be reported as an upper bound several times too
    large. Miniaturised from the real coordinates -- three storey plans plus a band of
    elevation/section labels outside every plan.
    """

    def _sample(self):
        # bathrooms per storey: 2 / 4 / 7 = 13; kitchens 1 / 3 / 6 = 10; one lift, drawn
        # on each storey plan; four shops, all on the ground floor.
        counts = {"BATH": (2, 4, 7), "KITCHEN": (1, 3, 6), "BEDROOM": (0, 3, 7)}
        texts = []
        for label, per_view in counts.items():
            for view_index, count in enumerate(per_view):
                for n in range(count):
                    texts.append((label, *_in(VIEWS[view_index], 5 + n * 8, 5 + view_index * 7)))
        for view in VIEWS:
            texts.append(("LIFT", *_in(view, 90, 90)))
        for n in range(4):
            texts.append((f"SHOP-0{n + 1}", *_in(GROUND, 5 + n * 8, 80)))
        texts.append(("MEZZANINE-01", *_in(MEZZ, 60, 80)))
        texts.append(("STUDIO", *_in(MEZZ, 75, 80)))
        # Elevation/section band: the same rooms drawn again, outside every plan.
        for label, count in (("BATH", 3), ("KITCHEN", 2), ("LIFT", 2), ("BEDROOM", 2)):
            for n in range(count):
                texts.append((label, 1000.0 + n * 10, 1000.0))
        return texts

    def _resolved(self):
        analysis = analyse_depiction(self._sample(), VIEWS)
        analysis.view_floors = infer_view_floors(
            analysis.labels, {"SHOP-": "ground", "MEZZANINE-": "mezzanine"}
        )
        design = DesignModel(
            source_drawing="input.dwg",
            occupiable_floors=["ground", "mezzanine", "first"],
            dwelling_room_counts={"KITCHEN": 12, "BEDROOM": 14},
            # What the block vote produces on this sheet: every tenancy label shares one block,
            # so they all inherit the ground floor -- the studio included.
            units=[Unit(label="SHOP-01", kind="commercial", floor="ground", area_sqm=50.91),
                   Unit(label="MEZZANINE-01", kind="mezzanine_unit", floor="mezzanine"),
                   Unit(label="STUDIO", kind="studio", floor="ground", area_sqm=None)],
        )
        apply_depiction(design, analysis)
        return analysis, design

    def test_bathrooms(self) -> None:
        """16 BATH labels, 13 bathrooms, 7 of them on the first floor."""
        analysis, _ = self._resolved()

        bath = analysis.labels["BATH"]
        self.assertEqual(bath.occurrences, 16)
        self.assertEqual(bath.physical_count, 13)
        self.assertEqual(bath.per_view[2], 7)

    def test_lifts(self) -> None:
        """5 LIFT labels, 1 lift."""
        analysis, _ = self._resolved()

        self.assertEqual(analysis.labels["LIFT"].occurrences, 5)
        self.assertEqual(analysis.labels["LIFT"].physical_count, 1)

    def test_dwellings(self) -> None:
        """12 KITCHEN labels; 10 dwellings, distributed 1 / 3 / 6."""
        _, design = self._resolved()

        self.assertEqual(design.dwellings_by_floor, {"ground": 1, "mezzanine": 3, "first": 6})
        self.assertEqual(sum(design.dwellings_by_floor.values()), 10)

    def test_shops(self) -> None:
        analysis, _ = self._resolved()

        shops = [k for k in analysis.labels if k.startswith("SHOP-")]
        self.assertEqual(len(shops), 4)
        self.assertTrue(all(analysis.labels[s].physical_count == 1 for s in shops))

    def test_the_studio_is_on_the_mezzanine(self) -> None:
        analysis, design = self._resolved()

        self.assertEqual(list(analysis.labels["STUDIO"].per_view), [1])
        self.assertEqual(design.view_floors["1"], "mezzanine")
        # The point of the whole exercise: the unit schedule has to agree, because the mezzanine
        # clause is evaluated against it. Asserting only the analysis let the model keep saying
        # ground.
        studio = next(u for u in design.units if u.label == "STUDIO")
        self.assertEqual(studio.floor, "mezzanine")


if __name__ == "__main__":
    unittest.main()
