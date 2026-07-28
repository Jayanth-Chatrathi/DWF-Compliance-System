"""Tests for api/routes.py's compliance step -- the bridge between the two orchestrators.

`process_dwg` runs with skip_compliance=True (its engine answers a different question), so the
municipal report comes from the LangGraph flow. This module covers the wiring around that call:
it must not clobber `process_dwg`'s artifacts, must not fail a good extraction, and must land the
report where the DB/UI already look for it.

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

    def _fake_flow(self, report_summary=None):
        """Stand-in for flow.run_flow that writes the artifacts into the job_dir it is given."""

        def run_flow(input_path, job_dir=None, backend="cache", **kw):
            d = Path(job_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / "compliance_report.json").write_text(
                json.dumps({"summary": report_summary or {"verdict": "CONDITIONAL"}}), encoding="utf-8"
            )
            (d / "compliance_report.pdf").write_bytes(b"%PDF-1.4 fake")
            (d / "run_manifest.json").write_text(json.dumps({"owner": "flow"}), encoding="utf-8")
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

    def test_pdf_is_not_served_as_json(self) -> None:
        """A PDF served as application/json downloads as an unopenable file."""
        from api import routes

        self.assertEqual(routes._ARTIFACT_MEDIA_TYPES[".pdf"], "application/pdf")
        self.assertEqual(routes._ARTIFACT_MEDIA_TYPES[".json"], "application/json")


if __name__ == "__main__":
    unittest.main()
