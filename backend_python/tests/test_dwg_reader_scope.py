"""Unit tests for design/dwg_reader.py's traversal -- which parts of a DWG count as "the drawing".

The rule under test: only geometry actually *placed* in the drawing contributes annotations, i.e.
model space, paper-space layouts, and blocks reachable from them through INSERT references. The
sample submission DWG defines 4,012 blocks but places only 188; reading every block definition
pulled in three other buildings' floor plans and inflated the report (32 units / 2,616 m² instead
of the plot's 10 units / 306.79 m²).

Aspose's object model is stubbed here: these tests cover the traversal rules, not Aspose's parsing
(which `test_dwg_parser.py` and the real-DWG integration test in `test_ole_rasters.py` cover).
"""

from __future__ import annotations

import unittest
from unittest import mock

import design.dwg_reader as dwg_reader
from design.dwg_reader import MODEL_SPACE, iter_dwg_annotations


class _Ent:
    """A stub entity: text, insert, dimension, or inert."""

    _next_handle = [0]

    def __init__(self, kind: str, handle=None, **kw) -> None:
        self.kind = kind
        for k, v in kw.items():
            setattr(self, k, v)
        if handle is None:
            _Ent._next_handle[0] += 1
            handle = f"h{_Ent._next_handle[0]}"
        self.object_handle = handle


class _Block:
    def __init__(self, entities) -> None:
        self.entities = entities


class _BlockTable:
    def __init__(self, mapping) -> None:
        self._m = dict(mapping)

    @property
    def keys_typed(self):
        return list(self._m)

    @property
    def values_typed(self):
        return list(self._m.values())


class _Image:
    def __init__(self, entities, blocks) -> None:
        self.entities = entities
        self.block_entities = _BlockTable(blocks)


def _stub_helpers():
    """Patch the three Aspose-dependent accessors with pure functions over _Ent."""
    return (
        mock.patch.object(dwg_reader, "_annotation",
                          side_effect=lambda e, owner: (e.text, 0.0, 0.0, owner)
                          if getattr(e, "kind", "") == "text" else None),
        mock.patch.object(dwg_reader, "_insert_target",
                          side_effect=lambda e: getattr(e, "target", None)
                          if getattr(e, "kind", "") == "insert" else None),
        mock.patch.object(dwg_reader, "_dimension_measurement",
                          side_effect=lambda e: (e.block, e.value, 0.0, 0.0)
                          if getattr(e, "kind", "") == "dim" else None),
    )


def _collect(image):
    patches = _stub_helpers()
    for p in patches:
        p.start()
    try:
        return list(iter_dwg_annotations(image))
    finally:
        for p in patches:
            p.stop()


class TestPlacedGeometryScope(unittest.TestCase):
    def test_unreferenced_block_definitions_are_excluded(self) -> None:
        """The core rule: a block nobody inserts is not part of the drawing."""
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("text", text="PLACED")]),
                "ORPHAN": _Block([_Ent("text", text="OTHER-BUILDING")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertIn("PLACED", texts)
        self.assertNotIn("OTHER-BUILDING", texts)

    def test_follows_insert_references_transitively(self) -> None:
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("insert", target="SHEET")]),
                "SHEET": _Block([_Ent("text", text="SHEET-TEXT"), _Ent("insert", target="NESTED")]),
                "NESTED": _Block([_Ent("text", text="NESTED-TEXT")]),
                "ORPHAN": _Block([_Ent("text", text="ORPHAN-TEXT")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertIn("SHEET-TEXT", texts)
        self.assertIn("NESTED-TEXT", texts)
        self.assertNotIn("ORPHAN-TEXT", texts)

    def test_paper_space_layouts_are_roots(self) -> None:
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([]),
                "*Paper_Space": _Block([_Ent("text", text="LAYOUT-0")]),
                "*Paper_Space3": _Block([_Ent("text", text="LAYOUT-3")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertIn("LAYOUT-0", texts)
        self.assertIn("LAYOUT-3", texts)

    def test_cad_image_entities_are_merged_and_deduplicated_by_handle(self) -> None:
        """CadImage.entities overlaps the *Model_Space block; the same entity must count once."""
        shared = _Ent("text", handle="SHARED", text="ONCE")
        image = _Image(entities=[shared], blocks={MODEL_SPACE: _Block([shared])})
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertEqual(texts.count("ONCE"), 1)

    def test_block_inserted_twice_is_not_walked_twice(self) -> None:
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("insert", target="STAMP"), _Ent("insert", target="STAMP")]),
                "STAMP": _Block([_Ent("text", text="STAMP-TEXT")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertEqual(texts.count("STAMP-TEXT"), 1)

    def test_self_referential_blocks_terminate(self) -> None:
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("insert", target="LOOP")]),
                "LOOP": _Block([_Ent("text", text="LOOP-TEXT"), _Ent("insert", target="LOOP")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertEqual(texts.count("LOOP-TEXT"), 1)

    def test_falls_back_to_all_blocks_when_nothing_is_placed(self) -> None:
        """An empty design is worse than an over-read one, so the traversal has a safety net."""
        image = _Image(entities=[], blocks={"ODD_LAYOUT": _Block([_Ent("text", text="CONTENT")])})
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertIn("CONTENT", texts)


class TestDimensionPairing(unittest.TestCase):
    def test_placed_dimension_yields_label_and_value_in_the_same_block(self) -> None:
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("dim", block="*D1", value=3.0)]),
                "*D1": _Block([_Ent("text", text="SETBACK")]),
            },
        )
        got = {(t, owner) for t, _, _, owner in _collect(image)}
        self.assertIn(("SETBACK", "*D1"), got)
        self.assertIn(("3", "*D1"), got)

    def test_dimension_inside_an_unplaced_block_is_ignored(self) -> None:
        # Model space carries an annotation so the traversal finds something and the
        # all-blocks fallback stays disengaged -- otherwise this would not test the scope rule.
        image = _Image(
            entities=[],
            blocks={
                MODEL_SPACE: _Block([_Ent("text", text="ANCHOR")]),
                "ORPHAN": _Block([_Ent("dim", block="*D9", value=99.0)]),
                "*D9": _Block([_Ent("text", text="SETBACK")]),
            },
        )
        texts = [t for t, _, _, _ in _collect(image)]
        self.assertIn("ANCHOR", texts)
        self.assertNotIn("99", texts)
        self.assertNotIn("SETBACK", texts)

    def test_measurement_formatting_is_bare_and_matchable(self) -> None:
        self.assertEqual(dwg_reader._format_measurement(3.0), "3")
        self.assertEqual(dwg_reader._format_measurement(12.4500), "12.45")
        self.assertEqual(dwg_reader._format_measurement(0.0), "0")


if __name__ == "__main__":
    unittest.main()
