"""Tests for api/routes.py's floor endpoints -- serving the per-storey artifact slices.

The floor key in `/results/{job}/floors/{floor}/{artifact}` is a directory name derived from
drawing text, which makes it attacker-influenced input on a path join, so most of what matters
here is what the lookup refuses. The rest covers the two normal outcomes a run can have: a floor
breakdown, or a stated reason why it has none -- which must not be a 404, since "this run has no
plan views" is an ordinary result the UI has to explain rather than an error.

Skipped unless the API's own dependencies are installed, matching test_api_compliance_flow.py.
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
class _FloorRouteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        from api import routes

        self.routes = routes
        self._tmp = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self._tmp.name)
        self._patch = mock.patch.object(routes, "JOBS_DIR", self.jobs_dir)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.addCleanup(self._tmp.cleanup)

        self.job_id = "job1"
        self.job_dir = self.jobs_dir / self.job_id
        self.job_dir.mkdir(parents=True)
        (self.job_dir / "status.json").write_text(
            json.dumps({"job_id": self.job_id, "status": "completed", "progress": 100,
                        "stage": "Complete", "errors": []}),
            encoding="utf-8",
        )

    def write_floors(self, *keys: str) -> None:
        """A floors/ tree of the shape build_floor_artifacts writes."""
        floors = []
        for key in keys:
            floor_dir = self.job_dir / "floors" / key
            floor_dir.mkdir(parents=True)
            files = []
            for artifact, filename in self.routes.FLOOR_ARTIFACTS.items():
                (floor_dir / filename).write_text(
                    json.dumps({"_floor": {"key": key}, "artifact": artifact}), encoding="utf-8"
                )
                files.append({"artifact": artifact, "filename": filename,
                              "size_bytes": (floor_dir / filename).stat().st_size})
            floors.append({"key": key, "name": key.title(), "kind": "storey", "files": files})
        (self.job_dir / "floors" / "index.json").write_text(
            json.dumps({"job_id": self.job_id, "available": True, "reason": "",
                        "floor_count": len(floors), "floors": floors}),
            encoding="utf-8",
        )


class TestFloorIndex(_FloorRouteTestCase):
    def test_the_index_lists_each_floor_and_its_files(self) -> None:
        self.write_floors("ground", "mezzanine")

        index = self.routes.results_floors(self.job_id, user={})

        self.assertTrue(index["available"])
        self.assertEqual([f["key"] for f in index["floors"]], ["ground", "mezzanine"])

    def test_a_run_without_floors_reports_a_reason_not_an_error(self) -> None:
        """The picker has to say why it is empty. A 404 here would render as a failure for what
        is a normal outcome: an older run, or one whose plot geometry never reconciled."""
        index = self.routes.results_floors(self.job_id, user={})

        self.assertFalse(index["available"])
        self.assertTrue(index["reason"])
        self.assertEqual(index["floors"], [])

    def test_an_unfinished_job_is_still_refused(self) -> None:
        from fastapi import HTTPException

        (self.job_dir / "status.json").write_text(
            json.dumps({"job_id": self.job_id, "status": "processing", "progress": 40,
                        "stage": "Extracting", "errors": []}),
            encoding="utf-8",
        )

        with self.assertRaises(HTTPException) as caught:
            self.routes.results_floors(self.job_id, user={})
        self.assertEqual(caught.exception.status_code, 409)


class TestFloorArtifact(_FloorRouteTestCase):
    def test_a_declared_artifact_is_served(self) -> None:
        self.write_floors("ground")

        payload = self.routes.results_floor_artifact(self.job_id, "ground", "labels", user={})

        self.assertEqual(payload["_floor"]["key"], "ground")
        self.assertEqual(payload["artifact"], "labels")

    def test_an_oversized_slice_returns_a_download_link_instead(self) -> None:
        """The unassigned bucket holds everything drawn outside every plan, which on a sheet
        with elevations and sections is most of the drawing."""
        self.write_floors("unassigned")

        with mock.patch.object(self.routes, "_INLINE_PREVIEW_MAX_BYTES", 1):
            payload = self.routes.results_floor_artifact(self.job_id, "unassigned", "cad_model", user={})

        self.assertTrue(payload["too_large"])
        self.assertEqual(payload["download_url"],
                         f"/results/{self.job_id}/floors/unassigned/cad_model/download")

    def test_a_floor_the_index_does_not_list_is_refused(self) -> None:
        """Existing on disk is not enough: only what this job's own index declares is served."""
        from fastapi import HTTPException

        self.write_floors("ground")
        stray = self.job_dir / "floors" / "smuggled"
        stray.mkdir()
        (stray / "labels.json").write_text(json.dumps({"secret": True}), encoding="utf-8")

        with self.assertRaises(HTTPException) as caught:
            self.routes.results_floor_artifact(self.job_id, "smuggled", "labels", user={})
        self.assertEqual(caught.exception.status_code, 404)

    def test_traversal_out_of_the_floors_directory_is_refused(self) -> None:
        from fastapi import HTTPException

        self.write_floors("ground")
        for floor in ("../..", "..%2f..", "../../../etc", "/etc", "GROUND", "ground/../.."):
            with self.subTest(floor=floor):
                with self.assertRaises(HTTPException) as caught:
                    self.routes.results_floor_artifact(self.job_id, floor, "labels", user={})
                self.assertEqual(caught.exception.status_code, 404)

    def test_an_unknown_artifact_name_is_refused(self) -> None:
        from fastapi import HTTPException

        self.write_floors("ground")
        for artifact in ("input.dwg", "../../status", "relation_graph"):
            with self.subTest(artifact=artifact):
                with self.assertRaises(HTTPException) as caught:
                    self.routes.results_floor_artifact(self.job_id, "ground", artifact, user={})
                self.assertEqual(caught.exception.status_code, 404)

    def test_download_serves_the_file_under_a_job_and_floor_scoped_name(self) -> None:
        self.write_floors("mezzanine")

        response = self.routes.results_floor_artifact_download(
            self.job_id, "mezzanine", "rooms", user={}
        )

        self.assertEqual(response.media_type, "application/json")
        self.assertEqual(response.filename, f"{self.job_id}_mezzanine_rooms.json")
        self.assertEqual(Path(response.path).name, "rooms.json")


@unittest.skipUnless(_HAS_API_DEPS, "api dependencies (fastapi/PyJWT/supabase) not installed")
class TestPipelineWiring(_FloorRouteTestCase):
    def test_a_partition_failure_does_not_discard_the_run(self) -> None:
        """Same contract as the compliance flow and RAG ingestion: this is a debugging view of
        an extraction that has already succeeded."""
        def boom(*a, **kw):
            raise RuntimeError("site_geometry.json is not valid JSON")

        with mock.patch.dict(sys.modules, {"floors": mock.Mock(build_floor_artifacts=boom)}):
            self.routes._build_floor_artifacts(self.job_id, self.job_dir)

        events = json.loads((self.job_dir / "events.json").read_text(encoding="utf-8"))["events"]
        warnings = [e for e in events if e["level"] == "warning" and e["stage"] == "Floors"]
        self.assertTrue(warnings, "a skipped breakdown must be reported, not silent")
        self.assertIn("not valid JSON", warnings[0]["message"])

    def test_the_floors_written_are_surfaced_as_an_event(self) -> None:
        index = {"available": True, "floor_count": 2,
                 "floors": [{"key": "ground"}, {"key": "mezzanine"}]}

        with mock.patch.dict(sys.modules, {"floors": mock.Mock(build_floor_artifacts=lambda *a, **k: index)}):
            self.routes._build_floor_artifacts(self.job_id, self.job_dir)

        events = json.loads((self.job_dir / "events.json").read_text(encoding="utf-8"))["events"]
        messages = [e["message"] for e in events if e["stage"] == "Floors"]
        self.assertTrue(any("2 floor(s)" in m for m in messages), messages)

    def test_a_run_with_no_plan_views_says_so_without_warning(self) -> None:
        index = {"available": False, "floor_count": 0, "floors": [], "reason": "no plot geometry"}

        with mock.patch.dict(sys.modules, {"floors": mock.Mock(build_floor_artifacts=lambda *a, **k: index)}):
            self.routes._build_floor_artifacts(self.job_id, self.job_dir)

        events = json.loads((self.job_dir / "events.json").read_text(encoding="utf-8"))["events"]
        floors_events = [e for e in events if e["stage"] == "Floors"]
        self.assertEqual([e["level"] for e in floors_events], ["info"])
        self.assertEqual(floors_events[0]["details"]["reason"], "no plot geometry")


if __name__ == "__main__":
    unittest.main()
