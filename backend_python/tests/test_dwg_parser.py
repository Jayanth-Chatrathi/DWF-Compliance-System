"""Unit tests for dwg/parser.py (AsposeDwgParser) using sample_entities.dxf as a stand-in for a
real DWG - Aspose.CAD reads both formats through the same object model, see dwg/parser.py's module
docstring for what was verified live against the library."""

from __future__ import annotations

import unittest
from pathlib import Path

from dwg.parser import (
    AsposeDwgParser,
    _is_catalogable_block,
    _is_layout_block,
    release_image,
)
from dxf.entities import NormalizedEntityType


class TestAsposeDwgParser(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

    def test_parses_without_errors(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertEqual(result.errors, [])
        self.assertGreater(len(result.entities), 0)

    def test_extracts_core_primitive_types(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        types = {e.entity_type for e in result.entities}
        for expected in [
            NormalizedEntityType.LINE,
            NormalizedEntityType.LWPOLYLINE,
            NormalizedEntityType.POLYLINE,
            NormalizedEntityType.ARC,
            NormalizedEntityType.CIRCLE,
            NormalizedEntityType.TEXT,
            NormalizedEntityType.INSERT,
        ]:
            self.assertIn(expected, types, f"missing {expected}")

    def test_insert_is_expanded_with_transformed_geometry(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        expanded = [e for e in result.entities if e.entity_id.startswith("EXP:")]
        self.assertGreater(len(expanded), 0, "expected block INSERT to be expanded into child entities")
        for entity in expanded:
            self.assertIn("expanded_from_insert", entity.evidence)
            self.assertIn("expanded_from_block", entity.properties)

    def test_unit_assumption_warning_present(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertEqual(result.source_unit, "UNITLESS_ASSUMED_MM")
        self.assertTrue(any("could not be resolved" in w for w in result.warnings))

    def test_unsupported_entity_produces_warning_not_crash(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        self.assertTrue(any("Unsupported DWG entity type" in w for w in result.warnings))

    def test_missing_file_reports_error(self) -> None:
        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(Path("this_file_does_not_exist.dwg"))
        self.assertGreater(len(result.errors), 0)
        self.assertEqual(result.entities, [])

    def test_write_semantic_json(self) -> None:
        import json
        import tempfile

        parser = AsposeDwgParser(write_semantic_output=False)
        result = parser.parse(self.fixture_path)
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "dwg_semantic.json"
            parser.write_semantic_json(result, out_path)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["entity_count"], len(result.entities))
            self.assertIn("layers", payload)
            self.assertIn("entities", payload)


class TestImageRelease(unittest.TestCase):
    """`aspose.cad.Image` is a context manager and has no `dispose()`.

    `design/dwg_reader.py` called `image.dispose()` inside a bare `except Exception: pass`, so it
    raised AttributeError on every run and the drawing was never released; `dwg/parser.py` did not
    attempt release at all. Both held a whole DWG's native/.NET object graph alive for the rest of
    the process.
    """

    class _Image:
        def __init__(self, disposed=False, boom=None):
            self.disposed = disposed
            self.exited = False
            self._boom = boom

        def __exit__(self, *exc):
            if self._boom:
                raise self._boom
            self.exited = True

    def test_a_live_image_is_released_via_the_context_manager(self) -> None:
        image = self._Image()
        release_image(image)
        self.assertTrue(image.exited)

    def test_an_already_disposed_image_is_left_alone(self) -> None:
        image = self._Image(disposed=True)
        release_image(image)
        self.assertFalse(image.exited)

    def test_a_release_failure_is_swallowed_but_not_silent(self) -> None:
        """It must not mask the real error being propagated, but it must be visible in the log -
        the old bare `except: pass` is why a permanently-broken release went unnoticed."""
        image = self._Image(boom=RuntimeError("native handle gone"))
        with self.assertLogs("dwg.parser", level="WARNING") as logged:
            release_image(image)
        self.assertIn("native handle gone", "\n".join(logged.output))

    def test_dispose_is_not_used_because_it_does_not_exist(self) -> None:
        """A `dispose()`-only object must still be released, not silently skipped."""
        calls = []

        class DisposeOnly:
            disposed = False

            def dispose(self):
                calls.append("dispose")

        with self.assertLogs("dwg.parser", level="WARNING"):
            release_image(DisposeOnly())
        self.assertEqual(calls, [])


class TestAnonymousBlocksAreCatalogued(unittest.TestCase):
    """`*U####` blocks are anonymous *definitions*, not layout containers.

    The catalog used to skip every name starting with `*`, which reads as "skip model/paper space"
    but also threw away AutoCAD's anonymous blocks. On the sample drawing 70 of the 104 door
    INSERTs place `*U####` blocks, so they expanded to nothing, logged "INSERT references missing
    block definition", and - since the normalizer drops INSERTs once expanded - disappeared from
    every artifact. Two thirds of the doors were absent.
    """

    def test_layout_containers_are_recognised(self) -> None:
        for name in ("*Model_Space", "*model_space", "*Paper_Space", "*Paper_Space0"):
            self.assertTrue(_is_layout_block(name), name)
        for name in ("*U2730", "*D3733", "DOOR-A1"):
            self.assertFalse(_is_layout_block(name), name)

    def test_named_blocks_are_always_catalogued(self) -> None:
        self.assertTrue(_is_catalogable_block("DOOR-A1", set()))

    def test_layout_containers_are_never_catalogued(self) -> None:
        # Cataloguing model space would duplicate the entire drawing as a block definition.
        self.assertFalse(_is_catalogable_block("*Model_Space", {"*Model_Space"}))
        self.assertFalse(_is_catalogable_block("*Paper_Space0", set()))

    def test_anonymous_block_is_catalogued_when_an_insert_places_it(self) -> None:
        self.assertTrue(_is_catalogable_block("*U2730", {"*U2730"}))

    def test_unreferenced_anonymous_block_is_skipped(self) -> None:
        # The 3,342 *D#### dimension blocks on the sample: no INSERT references one, a DIMENSION
        # owns its block directly. Cataloguing them would normalize 24,779 entities for nothing.
        self.assertFalse(_is_catalogable_block("*D3733", {"*U2730"}))


if __name__ == "__main__":
    unittest.main()
