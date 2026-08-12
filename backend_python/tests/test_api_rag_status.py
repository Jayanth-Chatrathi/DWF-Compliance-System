"""Tests for /rag/status/{job_id} and /chat/{job_id}'s readiness check.

data/jobs/{job_id}/ (including rag_status.json) is scratch space subject to a TTL sweep once a
job's durable data is captured elsewhere: compliance_report -> Postgres, chunks -> Weaviate (see
api/routes.py's comment above _JOB_TTL_HOURS). Both routes used to gate purely on the local
job_dir/rag_status.json existing, so a job past the TTL looked permanently un-ingested ("waiting
for pipeline to complete before indexing") even though its chunks were still in Weaviate and it
was fully queryable. _rag_readiness must fall back to Weaviate once the local file is gone.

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
class TestRagReadiness(unittest.TestCase):
    def setUp(self) -> None:
        from api import routes

        self.routes = routes
        self._tmp = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self._tmp.name)
        self._jobs_patch = mock.patch.object(routes, "JOBS_DIR", self.jobs_dir)
        self._jobs_patch.start()
        self.job_id = "job1"

    def tearDown(self) -> None:
        self._jobs_patch.stop()
        self._tmp.cleanup()

    def _make_job_dir(self, *, rag_status=None) -> Path:
        job_dir = self.jobs_dir / self.job_id
        job_dir.mkdir(parents=True)
        if rag_status is not None:
            (job_dir / "rag_status.json").write_text(json.dumps(rag_status), encoding="utf-8")
        return job_dir

    def test_local_status_file_is_used_when_present(self) -> None:
        """The common case (job just processed): no Weaviate round trip needed."""
        self._make_job_dir(rag_status={"status": "ready", "chunk_count": 5})
        with mock.patch.object(self.routes, "_rag_chunk_count", side_effect=AssertionError("must not be called")):
            result = self.routes._rag_readiness(self.job_id)

        self.assertEqual(result.status, "ready")
        self.assertEqual(result.chunk_count, 5)

    def test_falls_back_to_weaviate_once_the_local_dir_is_swept(self) -> None:
        """No job_dir at all (TTL-swept) but Weaviate still has the job's chunks."""
        with mock.patch.object(self.routes, "_rag_chunk_count", return_value=42):
            result = self.routes._rag_readiness(self.job_id)

        self.assertEqual(result.status, "ready")
        self.assertEqual(result.chunk_count, 42)

    def test_a_job_with_no_data_anywhere_still_404s(self) -> None:
        with mock.patch.object(self.routes, "_rag_chunk_count", return_value=0):
            with self.assertRaises(self.routes.HTTPException) as ctx:
                self.routes._rag_readiness(self.job_id)

        self.assertEqual(ctx.exception.status_code, 404)

    def test_job_dir_present_but_no_rag_status_yet_is_not_started_without_a_weaviate_check(self) -> None:
        """Mid-processing, before the RAG stage has run - not a sweep case at all."""
        self._make_job_dir(rag_status=None)
        with mock.patch.object(self.routes, "_rag_chunk_count", return_value=0):
            result = self.routes._rag_readiness(self.job_id)

        self.assertEqual(result.status, "not_started")


@unittest.skipUnless(_HAS_API_DEPS, "api dependencies (fastapi/PyJWT/supabase) not installed")
class TestChatSurvivesSweep(unittest.TestCase):
    def setUp(self) -> None:
        from api import routes
        from api.models import ChatRequest

        self.routes = routes
        self.ChatRequest = ChatRequest
        self._tmp = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self._tmp.name)
        self._jobs_patch = mock.patch.object(routes, "JOBS_DIR", self.jobs_dir)
        self._jobs_patch.start()
        self._db_patch = mock.patch.object(routes.db, "is_configured", return_value=False)
        self._db_patch.start()
        self.job_id = "job1"

    def tearDown(self) -> None:
        self._jobs_patch.stop()
        self._db_patch.stop()
        self._tmp.cleanup()

    def _fake_engine(self):
        engine_instance = mock.Mock()
        engine_instance.query.return_value = {"answer": "42 rooms.", "sources": [], "model": "command-a-03-2025"}
        engine_cls = mock.Mock(return_value=engine_instance)
        return mock.patch.dict(sys.modules, {"rag.engine": mock.Mock(RAGEngine=engine_cls)})

    def test_chat_answers_for_a_job_whose_local_dir_was_swept(self) -> None:
        """The bug: /chat/{job_id} used to 404 the instant job_dir was gone, even though the
        job's chunks were still in Weaviate and fully queryable."""
        request = self.ChatRequest(message="how many rooms total?")
        with mock.patch.object(self.routes, "_rag_chunk_count", return_value=10), self._fake_engine():
            response = self.routes.chat(self.job_id, request, user={}, org_id="org1")

        self.assertEqual(response.answer, "42 rooms.")

    def test_chat_still_404s_for_a_job_that_truly_does_not_exist(self) -> None:
        request = self.ChatRequest(message="how many rooms total?")
        with mock.patch.object(self.routes, "_rag_chunk_count", return_value=0):
            with self.assertRaises(self.routes.HTTPException) as ctx:
                self.routes.chat(self.job_id, request, user={}, org_id="org1")

        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
