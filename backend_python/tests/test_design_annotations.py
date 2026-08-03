"""Unit tests for design/annotations.py -- the pure text-analysis half of the design reader.

These exercise the behaviours that changed when the pipeline moved from a CloudConvert-converted
DXF to reading the DWG directly (see design/dwg_reader.py): dimension values arrive as separate
synthetic annotations, and a raw drawing exposes the neighbouring plots' labels too.
"""

from __future__ import annotations

import unittest

from design.annotations import build_design_model, clean_text


class TestCleanText(unittest.TestCase):
    def test_strips_inline_formatting_codes(self) -> None:
        # These arrive verbatim from a raw DWG read; ezdxf's plain_text() used to hide them.
        self.assertEqual(clean_text(r"{\fVerdana|b0|i0|c0|p34;GROUND FLOOR PLAN}"), "GROUND FLOOR PLAN")
        self.assertEqual(clean_text(r"\A1;SETBACK"), "SETBACK")
        self.assertEqual(clean_text(r"\pxi-3,l4,t4;____ ROAD 60.96____"), "____ ROAD 60.96____")

    def test_collapses_whitespace_and_paragraph_breaks(self) -> None:
        self.assertEqual(clean_text("SHOP\\P 01   B"), "SHOP 01 B")


class TestPlotNumberSelection(unittest.TestCase):
    def test_explicit_plot_label_outranks_bare_numbers(self) -> None:
        texts = [("PLOT 9903", 0.0, 0.0, "M")]
        texts += [("9901", float(i), 0.0, "M") for i in range(20)]  # neighbour, labelled on the site plan
        model = build_design_model(texts, "x.dwg")
        self.assertEqual(model.plot_no, "9903")

    def test_bare_numbers_still_used_when_nothing_is_labelled(self) -> None:
        texts = [("9903", float(i), 0.0, "M") for i in range(3)] + [("9901", 0.0, 1.0, "M")]
        model = build_design_model(texts, "x.dwg")
        self.assertEqual(model.plot_no, "9903")

    def test_neighbours_remain_candidates_for_certificate_reconciliation(self) -> None:
        """The certificate is authoritative, so every plausible plot must stay reconcilable."""
        texts = [("PLOT 9901", 0.0, 0.0, "M"), ("PLOT 9902", 1.0, 0.0, "M"), ("9903", 2.0, 0.0, "M")]
        model = build_design_model(texts, "x.dwg")
        self.assertIn("9903", model.plot_no_candidates)


class TestSetbackResolution(unittest.TestCase):
    def test_pairs_setback_label_with_dimension_value_in_same_block(self) -> None:
        # Mirrors the real DWG shape: each dimension renders into its own anonymous *D block
        # holding the label, and its measurement is supplied as a synthetic numeric annotation.
        texts = []
        for i, value in enumerate(["3", "3", "3", "2"]):
            block = f"*D{i}"
            texts.append(("SETBACK", 0.0, 0.0, block))
            texts.append((value, 0.1, 0.0, block))
        model = build_design_model(texts, "x.dwg")
        self.assertEqual(model.annotated_setback_m, 3.0)
        self.assertEqual(len(model.setbacks), 4)

    def test_modal_value_wins_over_stray_nearby_numbers(self) -> None:
        texts = [("SETBACK", 0.0, 0.0, "*D1"), ("3", 0.1, 0.0, "*D1"),
                 ("SETBACK", 0.0, 0.0, "*D2"), ("3", 0.1, 0.0, "*D2"),
                 ("SETBACK", 0.0, 0.0, "*D3"), ("5", 0.1, 0.0, "*D3")]
        self.assertEqual(build_design_model(texts, "x.dwg").annotated_setback_m, 3.0)

    def test_unresolvable_setback_is_warned_not_guessed(self) -> None:
        model = build_design_model([("SETBACK", 0.0, 0.0, "*D1")], "x.dwg")
        self.assertIsNone(model.annotated_setback_m)
        self.assertTrue(any("SETBACK is annotated" in w for w in model.warnings))


class TestUnitsAndUses(unittest.TestCase):
    def test_pairs_units_with_nearest_area_and_infers_floor_from_block(self) -> None:
        texts = [
            ("GROUND FLOOR PLAN", 0.0, 5.0, "B1"),
            ("SHOP-01", 0.0, 0.0, "B1"),
            ("50.91 SQM", 0.2, 0.0, "B1"),
            ("STUDIO", 10.0, 0.0, "B1"),
            ("31.0 SQM", 10.2, 0.0, "B1"),
        ]
        model = build_design_model(texts, "x.dwg")
        by_label = {u.label: u for u in model.units}
        self.assertEqual(by_label["SHOP-01"].area_sqm, 50.91)
        self.assertEqual(by_label["SHOP-01"].kind, "commercial")
        self.assertEqual(by_label["SHOP-01"].floor, "ground")
        self.assertTrue(model.studios_present)
        self.assertIn("commercial", model.uses_present)

    def test_height_code_derived_from_floors_present(self) -> None:
        texts = [("GROUND FLOOR PLAN", 0.0, 0.0, "B"), ("MEZZANINE FLOOR PLAN", 0.0, 1.0, "B"),
                 ("FIRST FLOOR PLAN", 0.0, 2.0, "B"), ("ROOF PLAN", 0.0, 3.0, "B")]
        model = build_design_model(texts, "x.dwg")
        self.assertEqual(model.height_code, "G+M+1")
        self.assertNotIn("roof", model.occupiable_floors)


class TestUnitFloorAttribution(unittest.TestCase):
    """A sheet drawn in model space puts its plans, sections and elevations in one block, so
    "lowest floor word anywhere in this block" is unanswerable -- on the sample DWG it put all
    ten units, MEZZANINE-01..04 included, on the ground floor."""

    # The sample's model space, reduced: one plan title, a roof plan title, and the level datum
    # stack from the sections beside it.
    SHEET = [
        ("GROUND FLOOR PLAN", 54.0, 3.0, "*Model_Space"),
        ("ROOF PLAN", 54.0, 3.0, "*Model_Space"),
        ("GROUND LVL", 676.0, 70.0, "*Model_Space"),
        ("MEZZANINE LVL", 676.0, 75.0, "*Model_Space"),
        ("FIRST FLR LVL", 676.0, 79.0, "*Model_Space"),
        ("SHOP-01", 546.0, 142.0, "*Model_Space"),
        ("AREA=50.91SQ.M", 546.1, 141.6, "*Model_Space"),
        ("MEZZANINE-01", 596.0, 141.0, "*Model_Space"),
        ("AREA=27.58SQ.M", 596.1, 140.7, "*Model_Space"),
    ]

    def test_a_level_datum_does_not_relocate_a_unit(self) -> None:
        """MEZZ/FIRST LVL mark elevations on a section; only the plan title attributes units."""
        by_label = {u.label: u for u in build_design_model(self.SHEET, "x.dwg").units}

        self.assertEqual(by_label["SHOP-01"].floor, "ground")

    def test_a_unit_naming_its_own_storey_beats_the_plan_title(self) -> None:
        """The regression itself: MEZZANINE-01 sits on the sheet titled GROUND FLOOR PLAN."""
        by_label = {u.label: u for u in build_design_model(self.SHEET, "x.dwg").units}

        self.assertEqual(by_label["MEZZANINE-01"].floor, "mezzanine")

    def test_level_datums_still_count_toward_which_floors_exist(self) -> None:
        """Attribution ignores them, but the height code is derived from them and must not lose
        storeys that only ever appear as a section's level markers."""
        model = build_design_model(self.SHEET, "x.dwg")

        self.assertEqual(model.floors_present, ["ground", "mezzanine", "first", "roof"])
        self.assertEqual(model.height_code, "G+M+1")

    def test_two_titled_plans_in_one_block_leave_the_floor_unspecified(self) -> None:
        texts = [("GROUND FLOOR PLAN", 0.0, 5.0, "B1"), ("FIRST FLOOR PLAN", 0.0, 6.0, "B1"),
                 ("SHOP-01", 0.0, 0.0, "B1"), ("50.91 SQM", 0.2, 0.0, "B1")]
        model = build_design_model(texts, "x.dwg")

        self.assertEqual(model.units[0].floor, "")
        self.assertTrue(any("No single floor-plan title" in w for w in model.warnings))


class TestUnitAreaPairing(unittest.TestCase):
    """8 AREA callouts for 10 labelled units on the sample sheet: nearest-callout-wins had to
    hand two of them a neighbour's figure, and inflated the reported total by 70.59 m²."""

    def test_a_unit_without_its_own_callout_does_not_take_the_neighbours(self) -> None:
        # STORE sits above SHOP-01 with no callout of its own; SHOP-01's is 0.4 from SHOP-01
        # and 12.0 from STORE, so a plain nearest lookup gave STORE 50.91 as well.
        texts = [
            ("SHOP-01", 546.9, 142.0, "M"),
            ("AREA=50.91SQ.M", 546.1, 141.6, "M"),
            ("STORE", 547.1, 153.6, "M"),
        ]
        by_label = {u.label: u for u in build_design_model(texts, "x.dwg").units}

        self.assertEqual(by_label["SHOP-01"].area_sqm, 50.91)
        self.assertIsNone(by_label["STORE"].area_sqm)

    def test_the_total_excludes_areas_that_were_never_labelled(self) -> None:
        texts = [
            ("SHOP-01", 546.9, 142.0, "M"),
            ("AREA=50.91SQ.M", 546.1, 141.6, "M"),
            ("SHOP-02", 542.3, 142.0, "M"),
            ("AREA=55.83SQ.M", 541.5, 141.6, "M"),
            ("STORE", 547.1, 153.6, "M"),
        ]
        model = build_design_model(texts, "x.dwg")

        self.assertEqual(model.total_unit_area_sqm, 106.74)
        self.assertTrue(any("No AREA callout of their own" in w for w in model.warnings))

    def test_a_far_off_duplicate_label_claims_nothing(self) -> None:
        """The same unit is re-labelled in the elevations, 100+ units from any callout."""
        texts = [
            ("MEZZANINE-01", 596.8, 141.1, "M"),
            ("AREA=27.58SQ.M", 596.6, 140.7, "M"),
            ("SHOP-01", 605.8, 30.5, "M"),      # elevation copy
        ]
        by_label = {u.label: u for u in build_design_model(texts, "x.dwg").units}

        self.assertEqual(by_label["MEZZANINE-01"].area_sqm, 27.58)
        self.assertIsNone(by_label["SHOP-01"].area_sqm)

    def test_a_callout_belonging_to_no_unit_is_left_alone(self) -> None:
        """Service spaces carry bare "6 SQM" labels that belong to no tenancy."""
        texts = [
            ("SHOP-01", 546.9, 142.0, "M"),
            ("AREA=50.91SQ.M", 546.1, 141.6, "M"),
            ("6 SQM", 598.8, 148.6, "M"),
        ]
        model = build_design_model(texts, "x.dwg")

        self.assertEqual([u.area_sqm for u in model.units], [50.91])


if __name__ == "__main__":
    unittest.main()
