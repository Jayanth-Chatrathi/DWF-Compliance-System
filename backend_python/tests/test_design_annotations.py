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

    def _site_plan_like_the_sample(self) -> list:
        """The sample sheet's plot tokens, in their real proportions.

        Neighbours 9901/9902 are labelled along every boundary edge they touch
        (8 each), the subject 9903 is labelled once, and the title block prints
        9904 -- which is itself a genuine identity mismatch, not the subject.
        """
        texts: list = []
        for plot, n in (("9901", 8), ("9902", 8), ("9903", 1), ("9904", 1)):
            texts += [(f"---PLOT {plot} ---", float(i), 0.0, "M") for i in range(n)]
        texts.append(("PLOT 9904 ", 0.0, 5.0, "M"))                      # title block
        texts += [("9904", 0.0, float(i)) + ("M",) for i in range(16)]   # title block, bare
        return texts

    def test_boundary_label_frequency_does_not_elect_the_plot(self) -> None:
        """Frequency was anti-correlated with the answer and put the subject last.

        A parcel label is drawn once per boundary edge, so ranking 4-digit
        tokens by count elects the neighbour with the most shared boundary
        (9901, 8 labels) over the subject (9903, 1 label).
        """
        model = build_design_model(self._site_plan_like_the_sample(), "x.dwg")
        self.assertNotEqual(model.plot_no, "9901")
        self.assertNotEqual(model.plot_no, "9902")

    def test_title_block_is_the_provisional_plot_number(self) -> None:
        model = build_design_model(self._site_plan_like_the_sample(), "x.dwg")
        self.assertEqual(model.plot_no, "9904")
        self.assertEqual(model.plot_no_title_block, "9904")
        self.assertEqual(model.plot_no_source, "title_block")

    def test_survey_parcels_are_reported_separately_from_the_title_block(self) -> None:
        model = build_design_model(self._site_plan_like_the_sample(), "x.dwg")
        self.assertEqual(model.plot_no_parcel_labels, ["9901", "9902", "9903", "9904"])

    def test_subject_plot_stays_reconcilable_even_when_labelled_once(self) -> None:
        """9903 is the certificate's plot; if it drops out of candidates,
        compliance/plot_engine can never adopt it."""
        model = build_design_model(self._site_plan_like_the_sample(), "x.dwg")
        self.assertIn("9903", model.plot_no_candidates)

    def test_ambiguous_plot_identity_is_disclosed(self) -> None:
        model = build_design_model(self._site_plan_like_the_sample(), "x.dwg")
        warning = next((w for w in model.warnings if "Plot number is not established" in w), "")
        self.assertTrue(warning, "an unreconciled plot number must be disclosed, not asserted")
        self.assertIn("provisional", warning)

    def test_unambiguous_drawing_raises_no_plot_warning(self) -> None:
        texts = [("PLOT 9903", 0.0, 0.0, "M")]
        model = build_design_model(texts, "x.dwg")
        self.assertEqual(model.plot_no, "9903")
        self.assertFalse([w for w in model.warnings if "Plot number is not established" in w])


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


class TestLevelsAndHeight(unittest.TestCase):
    """"How tall is the building" is the apex, not the topmost finished floor.

    The sample annotates FFLs at +0.45/+3.90/+7.65/+11.45, slabs at +11.35/+14.10, a parapet at
    +12.80 and its apex at +14.40. Quoting the top FFL (+11.45) is the trap; nothing extracted
    levels at all, so the answer was the height *code* G+M+1 instead of a height.
    """

    LEVELS = [
        ("FFL(+)0.45M", 0.0, 0.0, "M"),
        ("+ 3.90 M FFL", 1.0, 0.0, "M"),
        ("FFL(+)11.45M", 2.0, 0.0, "M"),
        ("RCC(+)14.10M", 3.0, 0.0, "M"),
        ("+ 12.80 M PL", 4.0, 0.0, "M"),
        ("LVL(+)14.40M", 5.0, 0.0, "M"),
    ]

    def test_overall_height_is_the_highest_datum(self) -> None:
        model = build_design_model(self.LEVELS, "x.dwg")
        self.assertEqual(model.building_height_m, 14.40)

    def test_the_top_finished_floor_is_kept_apart_from_the_height(self) -> None:
        model = build_design_model(self.LEVELS, "x.dwg")
        self.assertEqual(model.top_floor_level_m, 11.45)
        self.assertLess(model.top_floor_level_m, model.building_height_m)

    def test_levels_carry_what_kind_of_level_they_are(self) -> None:
        model = build_design_model(self.LEVELS, "x.dwg")
        by_value = {l.value_m: l.marker for l in model.levels}
        self.assertEqual(by_value[11.45], "FFL")
        self.assertEqual(by_value[12.80], "PL")
        self.assertEqual(by_value[14.10], "RCC")

    def test_dimensions_without_a_datum_marker_are_not_levels(self) -> None:
        """"PARKING(5.40M)" and "FOOTPATH(2.95M)" are widths, not levels - no leading +."""
        texts = [("PARKING(5.40M)", 0.0, 0.0, "M"), ("FOOTPATH(2.95M)", 1.0, 0.0, "M"),
                 ("COMMERCIAL PATH 3M WDE", 2.0, 0.0, "M")]
        model = build_design_model(texts, "x.dwg")

        self.assertEqual(model.levels, [])
        self.assertIsNone(model.building_height_m)


class TestUnlabelledDwellings(unittest.TestCase):
    """Flats laid out room by room, with no FLAT-nn label anywhere, are still flats.

    The sample's whole first floor is drawn this way, so `units` listed no homes and the
    assistant concluded the building has no apartments.
    """

    def _model(self, extra=()):
        texts = [("SHOP-01", 0.0, 0.0, "M"), ("GROUND FLOOR PLAN", 0.5, 0.0, "M")]
        texts += [(t, float(i + 2), 0.0, "M") for i, t in enumerate(extra)]
        return build_design_model(texts, "x.dwg")

    def test_dwelling_rooms_are_counted(self) -> None:
        model = self._model(["KITCHEN", "KITCHEN", "BEDROOM", "BEDROOM-01", "HALL"])
        self.assertEqual(model.dwelling_room_counts, {"BEDROOM": 2, "HALL": 1, "KITCHEN": 2})

    def test_more_kitchens_than_labelled_homes_is_warned_about(self) -> None:
        model = self._model(["KITCHEN", "KITCHEN", "KITCHEN", "BEDROOM"])
        self.assertTrue(any("under-reports the homes" in w for w in model.warnings))
        self.assertTrue(any("upper bound" in w for w in model.warnings))

    def test_one_labelled_studio_does_not_suppress_the_warning(self) -> None:
        """The sample labels exactly one home (STUDIO) and leaves ten flats unlabelled."""
        model = self._model(["STUDIO", "KITCHEN", "KITCHEN", "KITCHEN"])

        self.assertIn("studio", [u.kind for u in model.units])
        self.assertTrue(any("under-reports the homes" in w for w in model.warnings))

    def test_a_fully_labelled_scheme_raises_no_warning(self) -> None:
        model = self._model(["FLAT-01", "FLAT-02", "KITCHEN"])
        self.assertFalse(any("under-reports the homes" in w for w in model.warnings))

    def test_a_drawing_with_no_dwelling_rooms_is_silent(self) -> None:
        model = self._model([])
        self.assertEqual(model.dwelling_room_counts, {})
        self.assertFalse(any("under-reports the homes" in w for w in model.warnings))


class TestPrintedHeightCodes(unittest.TestCase):
    """A sheet can state its own storey count twice, differently.

    The sample's title block prints "PROPOSED :- (G+1) BUILDING" and its section prints
    "PROPOSED:- G + M + 1". The old pattern required the M, so it matched only the second and the
    contradiction was invisible - and the one it could not see is the one that is wrong.
    """

    def test_a_code_without_a_mezzanine_is_captured(self) -> None:
        model = build_design_model([("PROPOSED :- (G+1) BUILDING", 0.0, 0.0, "M")], "x.dwg")
        self.assertEqual(model.height_codes_annotated, ["G+1"])

    def test_both_printed_codes_are_captured_and_the_conflict_warned(self) -> None:
        texts = [
            ("GROUND FLOOR PLAN", 0.0, 0.0, "M"),
            ("MEZZANINE FLOOR PLAN", 1.0, 0.0, "M"),
            ("FIRST FLOOR PLAN", 2.0, 0.0, "M"),
            ("PROPOSED :- (G+1) BUILDING", 3.0, 0.0, "M"),
            ("PROPOSED:- G + M + 1", 4.0, 0.0, "M"),
        ]
        model = build_design_model(texts, "x.dwg")

        self.assertEqual(model.height_codes_annotated, ["G+1", "G+M+1"])
        self.assertEqual(model.height_code, "G+M+1")   # what the plans actually draw
        self.assertTrue(any("more than one height code" in w for w in model.warnings))

    def test_a_single_code_raises_no_conflict(self) -> None:
        model = build_design_model([("PROPOSED:- G + M + 1", 0.0, 0.0, "M")], "x.dwg")

        self.assertEqual(model.height_codes_annotated, ["G+M+1"])
        self.assertEqual(model.height_code_annotated, "G+M+1")
        self.assertFalse(any("more than one height code" in w for w in model.warnings))


class TestAbuttingRoadWidth(unittest.TestCase):
    """A corner plot carries one road label per boundary it abuts, and they differ.

    Taking the first match made the answer depend on the order Aspose yielded annotations in,
    which is not stable across a licensed and an unlicensed parse -- the sample read 30 m one way
    and 24 m the other, and only 30 agrees with its certificate.
    """

    ROADS = [
        ("----ROAD 24.00----", 0.0, 0.0, "M"),
        ("----ROAD 18.00----", 1.0, 0.0, "M"),
        ("----ROAD 30.00----", 2.0, 0.0, "M"),
        ("----ROAD 30.00----", 3.0, 0.0, "M"),
        ("----ROAD 30.00----", 4.0, 0.0, "M"),
    ]

    def test_the_modal_road_wins_regardless_of_order(self) -> None:
        for order in (self.ROADS, list(reversed(self.ROADS))):
            with self.subTest(first=order[0][0]):
                self.assertEqual(build_design_model(order, "x.dwg").road_width_m, 30.0)

    def test_a_single_road_label_is_still_read(self) -> None:
        model = build_design_model([("----ROAD 18.00----", 0.0, 0.0, "M")], "x.dwg")

        self.assertEqual(model.road_width_m, 18.0)

    def test_no_road_label_leaves_it_unset(self) -> None:
        self.assertIsNone(build_design_model([("SHOP-01", 0.0, 0.0, "M")], "x.dwg").road_width_m)

    def test_the_commercial_corridor_is_read_the_same_way(self) -> None:
        texts = [("----COMMERCIAL PATH 4M WED----", 0.0, 0.0, "M"),
                 ("----COMMERCIAL PATH 3M WED----", 1.0, 0.0, "M"),
                 ("----COMMERCIAL PATH 3M WED----", 2.0, 0.0, "M")]

        self.assertEqual(build_design_model(texts, "x.dwg").commercial_corridor_width_m, 3.0)


if __name__ == "__main__":
    unittest.main()
