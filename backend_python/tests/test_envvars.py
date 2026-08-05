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


class TestLoadDotenv(unittest.TestCase):
    """`.env` used to be read by a private helper inside api/main.py, so only the API server
    got these settings. A CLI run therefore had no ASPOSE_CAD_LICENSE_PATH and parsed in
    Aspose.CAD's evaluation mode, which truncates the drawing to a fraction of its entities
    (2,175 of 27,971 on the sample) -- too little for any plot boundary to reconcile, so every
    geometry-measured finding silently vanished while the run still reported success.
    """

    def _write(self, root, body: str):
        (root / ".env").write_text(body, encoding="utf-8")

    def test_values_reach_the_environment(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root, "ASPOSE_CAD_LICENSE_PATH=C:\\lic\\a.lic\nDWG_ASSUMED_UNIT=m\n")
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertTrue(envvars.load_dotenv(root))
                self.assertEqual(os.environ["ASPOSE_CAD_LICENSE_PATH"], "C:\\lic\\a.lic")
                self.assertEqual(os.environ["DWG_ASSUMED_UNIT"], "m")

    def test_comments_blanks_and_malformed_lines_are_skipped(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root, "# a comment\n\nNOT_A_PAIR\nDWG_ASSUMED_UNIT=cm\n")
            with mock.patch.dict(os.environ, {}, clear=True):
                envvars.load_dotenv(root)
                self.assertEqual(os.environ["DWG_ASSUMED_UNIT"], "cm")
                self.assertNotIn("NOT_A_PAIR", os.environ)

    def test_quotes_are_stripped(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root, 'DWG_ASSUMED_UNIT="m"\n')
            with mock.patch.dict(os.environ, {}, clear=True):
                envvars.load_dotenv(root)
                self.assertEqual(os.environ["DWG_ASSUMED_UNIT"], "m")

    def test_override_can_be_turned_off(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root, "DWG_ASSUMED_UNIT=cm\n")
            env = {"DWG_ASSUMED_UNIT": "m", "DWG_DOTENV_OVERRIDE": "0"}
            with mock.patch.dict(os.environ, env, clear=True):
                envvars.load_dotenv(root)
                self.assertEqual(os.environ["DWG_ASSUMED_UNIT"], "m")

    def test_missing_file_is_not_an_error(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(envvars.load_dotenv(Path(tmp)))

    def test_cli_entry_points_load_it(self) -> None:
        """The regression this guards: a CLI that does not read .env is not the same
        pipeline as the API, and the difference is invisible in its output."""
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for name in ("run_flow.py", "process_dwg.py"):
            text = (root / name).read_text(encoding="utf-8")
            with self.subTest(entry_point=name):
                self.assertIn("load_dotenv", text)


class TestUnlicensedParseIsAnnounced(unittest.TestCase):
    def test_missing_license_path_warns(self) -> None:
        """Evaluation mode does not fail, it silently returns part of the drawing."""
        import dwg.parser as parser_module
        from dxf.parser import DXFParseResult
        from pathlib import Path

        result = DXFParseResult(source_path=Path("x.dwg"))
        with mock.patch.dict(os.environ, {}, clear=True):
            parser_module._LICENSE_APPLIED = False
            parser_module._apply_license_if_configured(mock.MagicMock(), result)

        self.assertTrue(any("evaluation mode" in w for w in result.warnings))
        self.assertTrue(any("truncates" in w for w in result.warnings))

    def test_every_dwg_load_site_applies_the_licence(self) -> None:
        """The regression this guards: one job read the same DWG under two licensing states.

        Each Aspose entry point runs in its own `run_isolated` child process, so the
        apply-once flag in dwg/parser.py does not carry across. Only that module applied the
        licence, which left the compliance flow's design read and the certificate raster
        extraction in evaluation mode -- and evaluation mode does not fail, it changes which
        block owns an annotation, which is what unit floor attribution is grouped by.
        """
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for name in ("dwg/parser.py", "design/dwg_reader.py", "dwg/ole_rasters.py"):
            text = (root / name).read_text(encoding="utf-8")
            with self.subTest(module=name):
                self.assertIn("Image.load", text, f"{name} is no longer a DWG load site")
                self.assertIn("apply_license", text)


if __name__ == "__main__":
    unittest.main()
