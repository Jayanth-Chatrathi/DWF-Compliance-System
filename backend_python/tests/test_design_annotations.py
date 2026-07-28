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


if __name__ == "__main__":
    unittest.main()
