"""Unit tests for envvars.py -- the DWF_* -> DWG_* setting rename and its legacy fallback.

The fallback exists so an existing local `.env` does not silently stop applying. That matters most
for the unit override: a silently-ignored `DWF_DWG_ASSUMED_UNIT` drops geometry back to the default
millimetre assumption, which is the 1000x unit-scale bug in wiki/known-issues-history.md.
"""

from __future__ import annotations

import logging
import os
import unittest
from unittest import mock

import envvars
from envvars import LEGACY_NAMES, getenv


class TestLegacyFallback(unittest.TestCase):
    def setUp(self) -> None:
        envvars.reset_warnings()

    def test_current_name_is_used_when_set(self) -> None:
        with mock.patch.dict(os.environ, {"DWG_SPATIAL_INDEX_BACKEND": "rtree"}, clear=True):
            self.assertEqual(getenv("DWG_SPATIAL_INDEX_BACKEND"), "rtree")

    def test_legacy_name_still_applies(self) -> None:
        with mock.patch.dict(os.environ, {"DWF_SPATIAL_INDEX_BACKEND": "grid"}, clear=True):
            self.assertEqual(getenv("DWG_SPATIAL_INDEX_BACKEND"), "grid")

    def test_current_name_wins_over_legacy(self) -> None:
        env = {"DWG_SPATIAL_INDEX_BACKEND": "rtree", "DWF_SPATIAL_INDEX_BACKEND": "grid"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(getenv("DWG_SPATIAL_INDEX_BACKEND"), "rtree")

    def test_default_returned_when_neither_is_set(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(getenv("DWG_SPATIAL_INDEX_BACKEND", "auto"), "auto")
            self.assertIsNone(getenv("DWG_SPATIAL_INDEX_BACKEND"))

    def test_unmapped_name_behaves_like_os_getenv(self) -> None:
        with mock.patch.dict(os.environ, {"SOME_OTHER_VAR": "x"}, clear=True):
            self.assertEqual(getenv("SOME_OTHER_VAR"), "x")
            self.assertEqual(getenv("NOT_SET_ANYWHERE", "fallback"), "fallback")

    def test_empty_legacy_value_is_honoured_not_treated_as_unset(self) -> None:
        """An explicit empty value is a real setting; it must not silently become the default."""
        with mock.patch.dict(os.environ, {"DWF_NORMALIZE_WORKERS": ""}, clear=True):
            self.assertEqual(getenv("DWG_NORMALIZE_WORKERS", "1"), "")

    def test_legacy_use_warns_once_per_variable(self) -> None:
        with mock.patch.dict(os.environ, {"DWF_JOB_TTL_HOURS": "48"}, clear=True):
            with self.assertLogs("envvars", level=logging.WARNING) as captured:
                getenv("DWG_JOB_TTL_HOURS")
                getenv("DWG_JOB_TTL_HOURS")
        self.assertEqual(len(captured.output), 1)
        self.assertIn("DWF_JOB_TTL_HOURS", captured.output[0])
        self.assertIn("DWG_JOB_TTL_HOURS", captured.output[0])

    def test_every_mapping_is_a_dwf_to_dwg_rename(self) -> None:
        for current, legacy in LEGACY_NAMES.items():
            self.assertTrue(current.startswith("DWG_"), current)
            self.assertTrue(legacy.startswith("DWF_"), legacy)


class TestCallSitesUseTheHelper(unittest.TestCase):
    """Guard against a call site drifting back to a bare os.getenv on a renamed variable."""

    def test_no_module_reads_a_legacy_name_directly(self) -> None:
        import pathlib

        backend = pathlib.Path(__file__).resolve().parents[1]
        root = backend.parent
        offenders = []
        for path in list(backend.rglob("*.py")) + list((root / "api").rglob("*.py")):
            if path.name in {"envvars.py", "test_envvars.py"} or "tests" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for legacy in LEGACY_NAMES.values():
                if legacy in text:
                    offenders.append(f"{path.relative_to(root)}: {legacy}")
        self.assertEqual(offenders, [], f"legacy env names still referenced: {offenders}")

    def test_assumed_unit_override_reads_through_the_fallback(self) -> None:
        from dwg.parser import _resolve_unit_scale_to_mm

        envvars.reset_warnings()
        with mock.patch.dict(os.environ, {"DWF_DWG_ASSUMED_UNIT": "m"}, clear=True):
            scale, warning = _resolve_unit_scale_to_mm()
        self.assertEqual(scale, 1000.0)
        self.assertIsNone(warning)

        with mock.patch.dict(os.environ, {"DWG_ASSUMED_UNIT": "cm"}, clear=True):
            self.assertEqual(_resolve_unit_scale_to_mm()[0], 10.0)


if __name__ == "__main__":
    unittest.main()
