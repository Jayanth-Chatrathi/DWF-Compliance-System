"""Tests for layer-name based entity classification (cad/layer_classifier.py)."""

from __future__ import annotations

import unittest

from cad.layer_classifier import classify_by_layer


class TestLayerClassificationRanking(unittest.TestCase):
    """The rule that wins must not depend on the rule dict's declaration order."""

    def test_hatch_of_walls_is_a_hatch_not_a_wall(self) -> None:
        """"HATCH (WALL)" names hatching, with "(WALL)" as the qualifier.

        The WALL family is declared first in LAYER_CLASSIFICATION_RULES, and
        the old first-match-wins loop therefore matched the generic
        (?:WALL|WALLS|WALLLINE) rule and returned WALL without ever reaching
        the HATCH rules. 42 entities on the sample drawing.
        """
        entity_type, confidence, _ = classify_by_layer("HATCH (WALL)")
        self.assertEqual(entity_type, "HATCH")
        self.assertGreaterEqual(confidence, 0.40)

    def test_leftmost_token_is_the_head_noun(self) -> None:
        # Qualifier trails the element in both directions.
        self.assertEqual(classify_by_layer("A-WALL-EXTR")[0], "WALL")
        self.assertEqual(classify_by_layer("HATCH (WALL)")[0], "HATCH")

    def test_confidence_breaks_a_positional_tie(self) -> None:
        """Both the DOOR and SYMBOL rules match "A-SYMM-DOOR" at position 0."""
        entity_type, confidence, _ = classify_by_layer("A-SYMM-DOOR")
        self.assertEqual(entity_type, "DOOR")
        self.assertAlmostEqual(confidence, 0.70)

    def test_more_specific_wall_rule_wins_at_equal_position(self) -> None:
        # A-WALL-EXT matches both the general A-WALL rule (0.70) and the
        # exterior-specific one (0.75); the specific one is the right answer.
        self.assertEqual(classify_by_layer("A-WALL-EXT"), ("WALL", 0.75, r'A[_-]?WALL[_-]?(?:EXT|EXTR|EXTERIOR)'))


class TestAbbreviatedDoorLayers(unittest.TestCase):
    def test_a_dor_is_a_door(self) -> None:
        """Every other DOOR rule requires the literal "DOOR", so "A-DOR"
        matched nothing at all. 18 entities on the sample drawing."""
        entity_type, confidence, _ = classify_by_layer("A-DOR")
        self.assertEqual(entity_type, "DOOR")
        self.assertGreaterEqual(confidence, 0.40)

    def test_a_drs_is_a_door(self) -> None:
        self.assertEqual(classify_by_layer("A-DRS")[0], "DOOR")

    def test_corridor_is_not_a_door(self) -> None:
        """The DOR abbreviation is anchored so it can't match inside a word."""
        self.assertIsNone(classify_by_layer("CORRIDOR")[0])

    def test_spelled_out_door_layers_still_classify(self) -> None:
        self.assertEqual(classify_by_layer("A-Door")[0], "DOOR")
        self.assertEqual(classify_by_layer("A-DOORS M")[0], "DOOR")
        self.assertEqual(classify_by_layer("A-DOOR-INT")[0], "DOOR")


class TestFurnitureLayers(unittest.TestCase):
    def test_furniture_without_the_symm_prefix_classifies(self) -> None:
        """A-Furniture is the sample drawing's single largest layer (4,325
        entities) and matched nothing: the furniture rule required a SYMM
        prefix ("A-SYMM-FUTN")."""
        entity_type, confidence, _ = classify_by_layer("A-Furniture")
        self.assertEqual(entity_type, "SYMBOL")
        self.assertGreaterEqual(confidence, 0.40)

    def test_bare_furniture_layer_classifies(self) -> None:
        self.assertEqual(classify_by_layer("FURNITURES")[0], "SYMBOL")

    def test_symm_furniture_still_classifies(self) -> None:
        self.assertEqual(classify_by_layer("A-SYMM-FUTN")[0], "SYMBOL")


class TestUnchangedClassifications(unittest.TestCase):
    """Guard the classifications that were already correct."""

    CASES = {
        "A-WALL": "WALL",
        "A-WALLS": "WALL",
        "C-WALL": "WALL",
        "WALL": "WALL",
        "A-WINDOW": "WINDOW",
        "WINDOW": "WINDOW",
        "A-ROOM": "ROOM",
        "A-ANNO-DIMS": "DIMENSION",
        "DIM IN": "DIMENSION",
        "TEXT 1": "TEXT",
        "A-HATCH-FLOOR": "HATCH",
        "HATCH": "HATCH",
    }

    def test_known_layers_keep_their_type(self) -> None:
        for layer, expected in self.CASES.items():
            with self.subTest(layer=layer):
                self.assertEqual(classify_by_layer(layer)[0], expected)

    def test_unarchitectural_layers_stay_unclassified(self) -> None:
        # Returning None here is what keeps sheet borders and annotation
        # linework out of the wall count.
        for layer in ("FRAME", "0", "BOUNDARY LINE", "STAIR LINE 1", "ARROW", "TAG", "Defpoints"):
            with self.subTest(layer=layer):
                self.assertIsNone(classify_by_layer(layer)[0])

    def test_empty_and_non_string_input(self) -> None:
        self.assertEqual(classify_by_layer(""), (None, 0.0, ''))
        self.assertEqual(classify_by_layer(None), (None, 0.0, ''))  # type: ignore[arg-type]
        self.assertEqual(classify_by_layer(42), (None, 0.0, ''))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
