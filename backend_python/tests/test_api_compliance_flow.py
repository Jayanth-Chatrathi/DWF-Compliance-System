"""Tests for api/routes.py's compliance step -- the bridge between the two orchestrators.

`process_dwg` runs with skip_compliance=True (its engine answers a different question), so the
municipal report comes from the LangGraph flow. This module covers the wiring around that call:
it must not clobber `process_dwg`'s artifacts, must not fail a good extraction, must land the
report where the DB/UI already look for it, and must hand the flow the extraction directory so
the setback and coverage rules can be measured from the drawing's own plot geometry.

Skipped unless the API's own dependencies are installed, since `backend_python/`'s suite otherwise
has no reason to import `api/`.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HAS_API_DEPS = all(importlib.util.find_spec(m) is not None for m in ("fastapi", "jwt", "supabase"))

if _HAS_API_DEPS and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


@unittest.skipUnless(_HAS_API_DEPS, "api dependencies (fastapi/PyJWT/supabase) not installed")
class TestComplianceFlowWiring(unittest.TestCase):
    def setUp(self) -> None:
        from api import routes

        self.routes = routes
        self._tmp = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self._tmp.name)
        self._patch = mock.patch.object(routes, "JOBS_DIR", self.jobs_dir)
        self._patch.start()

        self.job_id = "job1"
        self.job_dir = self.jobs_dir / self.job_id
        self.job_dir.mkdir(parents=True)
        (self.job_dir / "input.dwg").write_bytes(b"dwg")
        # process_dwg writes its own run_manifest.json; the flow writes one too.
        (self.job_dir / "run_manifest.json").write_text(
            json.dumps({"owner": "process_dwg", "conversion_status": "completed"}), encoding="utf-8"
        )

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()

    def _fake_flow(self, report_summary=None, *, write_site_geometry=False, write_design=False, calls=None):
        """Stand-in for flow.run_flow that writes the artifacts into the job_dir it is given."""

        def run_flow(input_path, job_dir=None, backend="cache", **kw):
            if calls is not None:
                calls.append({"input_path": input_path, "job_dir": job_dir, "backend": backend, **kw})
            d = Path(job_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / "compliance_report.json").write_text(
                json.dumps({"summary": report_summary or {"verdict": "CONDITIONAL"}}), encoding="utf-8"
            )
            (d / "compliance_report.pdf").write_bytes(b"%PDF-1.4 fake")
            (d / "run_manifest.json").write_text(json.dumps({"owner": "flow"}), encoding="utf-8")
            if write_site_geometry:
                (d / "site_geometry.json").write_text(json.dumps({"plot_area_sqm": 645.0}), encoding="utf-8")
            if write_design:
                (d / "design.json").write_text(json.dumps({"units": [], "total_unit_area_sqm": 377.38}),
                                                encoding="utf-8")
            return {"report": mock.Mock(summary=report_summary or {"verdict": "CONDITIONAL"})}

        return run_flow

    def _install_flow(self, run_flow):
        return mock.patch.dict(sys.modules, {"flow": mock.Mock(run_flow=run_flow)})

    def test_report_and_pdf_land_where_the_db_and_ui_look(self) -> None:
        with self._install_flow(self._fake_flow()):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertTrue((self.job_dir / "compliance_report.json").exists())
        self.assertTrue((self.job_dir / "compliance_report.pdf").exists())

    def test_process_dwg_run_manifest_is_not_clobbered(self) -> None:
        """Both orchestrators write run_manifest.json; the Data Viewer expects process_dwg's."""
        with self._install_flow(self._fake_flow()):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        manifest = json.loads((self.job_dir / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["owner"], "process_dwg")
        # the flow's own manifest stays in its subdirectory
        self.assertEqual(
            json.loads((self.job_dir / "compliance" / "run_manifest.json").read_text(encoding="utf-8"))["owner"],
            "flow",
        )

    def test_flow_failure_is_non_fatal(self) -> None:
        """A missing Gemini key or an un-OCR-able drawing must not discard a successful extraction."""
        def boom(*a, **kw):
            raise RuntimeError("no planning-conditions certificate recognized")

        with self._install_flow(boom):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertFalse((self.job_dir / "compliance_report.json").exists())
        events = json.loads((self.job_dir / "events.json").read_text(encoding="utf-8"))["events"]
        warnings = [e for e in events if e["level"] == "warning" and e["stage"] == "Compliance"]
        self.assertTrue(warnings, "a skipped report must be reported, not silent")
        self.assertIn("no planning-conditions certificate", warnings[0]["message"])

    def test_can_be_disabled_by_env(self) -> None:
        import os

        with mock.patch.dict(os.environ, {"DWG_COMPLIANCE_FLOW": "0"}, clear=False):
            with self._install_flow(self._fake_flow()):
                self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")
        self.assertFalse((self.job_dir / "compliance_report.json").exists())

    def test_extraction_dir_is_handed_to_the_flow(self) -> None:
        """process_dwg has finished by now, so its artifacts are what back the measured rules."""
        calls = []
        with self._install_flow(self._fake_flow(calls=calls)):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertEqual(len(calls), 1)
        self.assertEqual(Path(calls[0]["extraction_dir"]), self.job_dir)
        # ...and it is not the directory the flow writes into, or it would clobber the extraction.
        self.assertNotEqual(Path(calls[0]["job_dir"]), self.job_dir)

    def test_site_geometry_is_copied_up_when_the_flow_measured_one(self) -> None:
        with self._install_flow(self._fake_flow(write_site_geometry=True)):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertTrue((self.job_dir / "site_geometry.json").exists())

    def test_design_json_is_copied_up_so_rag_can_read_it(self) -> None:
        """design.json (the unit schedule with per-floor areas) previously stayed in the flow's
        compliance/ subdirectory and was invisible to rag/chunker.py, which reads only job_dir -
        the same treatment site_geometry.json already gets."""
        with self._install_flow(self._fake_flow(write_design=True)):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertTrue((self.job_dir / "design.json").exists())
        design = json.loads((self.job_dir / "design.json").read_text(encoding="utf-8"))
        self.assertEqual(design["total_unit_area_sqm"], 377.38)

    def test_absent_design_json_is_not_an_error(self) -> None:
        with self._install_flow(self._fake_flow(write_design=False)):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertFalse((self.job_dir / "design.json").exists())
        self.assertTrue((self.job_dir / "compliance_report.json").exists())

    def test_absent_site_geometry_is_not_an_error(self) -> None:
        """No reconcilable plot geometry is a normal outcome, not a failed report."""
        with self._install_flow(self._fake_flow(write_site_geometry=False)):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        self.assertFalse((self.job_dir / "site_geometry.json").exists())
        self.assertTrue((self.job_dir / "compliance_report.json").exists())

    def test_verdict_is_surfaced_as_an_event(self) -> None:
        with self._install_flow(self._fake_flow({"verdict": "COMPLIANT", "passed": 7})):
            self.routes._run_compliance_flow(self.job_id, self.job_dir, self.job_dir / "input.dwg")

        events = json.loads((self.job_dir / "events.json").read_text(encoding="utf-8"))["events"]
        messages = [e["message"] for e in events if e["stage"] == "Compliance"]
        self.assertTrue(any("COMPLIANT" in m for m in messages), messages)


@unittest.skipUnless(_HAS_API_DEPS, "api dependencies (fastapi/PyJWT/supabase) not installed")
class TestArtifactExposure(unittest.TestCase):
    def test_report_and_pdf_are_both_downloadable(self) -> None:
        from api import routes

        self.assertEqual(routes._RAW_ARTIFACTS["compliance_report"], "compliance_report.json")
        self.assertEqual(routes._RAW_ARTIFACTS["compliance_report_pdf"], "compliance_report.pdf")

    def test_measured_geometry_behind_the_findings_is_downloadable(self) -> None:
        """The report asserts a measured setback; the polygons behind it must be auditable."""
        from api import routes

        self.assertEqual(routes._RAW_ARTIFACTS["site_geometry"], "site_geometry.json")

    def test_design_unit_schedule_is_downloadable(self) -> None:
        """The unit schedule backs the RAG design_summary chunk; it should be auditable the
        same way site_geometry.json (which backs the measured setback/coverage chunks) is."""
        from api import routes

        self.assertEqual(routes._RAW_ARTIFACTS["design"], "design.json")

    def test_pdf_is_not_served_as_json(self) -> None:
        """A PDF served as application/json downloads as an unopenable file."""
        from api import routes

        self.assertEqual(routes._ARTIFACT_MEDIA_TYPES[".pdf"], "application/pdf")
        self.assertEqual(routes._ARTIFACT_MEDIA_TYPES[".json"], "application/json")


if __name__ == "__main__":
    unittest.main()
