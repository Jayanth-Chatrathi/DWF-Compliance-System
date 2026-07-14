"""Unit tests for CloudConvert API integration layer (mocked)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from conversion.cloudconvert import CloudConvertClient, CloudConvertConfig
from conversion.models import ConversionRequest, ConversionStatus


class _MockResponse:
    def __init__(self, payload=None, chunks=None):
        self._payload = payload or {}
        self._chunks = chunks or []

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=8192):
        _ = chunk_size
        for chunk in self._chunks:
            yield chunk


class TestCloudConvertClient(unittest.TestCase):
    def setUp(self) -> None:
        self.session = MagicMock()
        self.client = CloudConvertClient(
            config=CloudConvertConfig(api_key="test-key", poll_interval_seconds=0.0),
            session=self.session,
        )

    def _job_payload(self):
        return {
            "id": "job-123",
            "status": "waiting",
            "tasks": [
                {
                    "id": "task-import",
                    "name": "import-file",
                    "operation": "import/upload",
                    "result": {
                        "form": {
                            "url": "https://upload.example.com",
                            "parameters": {"expires": "x", "signature": "y"},
                        }
                    },
                },
                {
                    "id": "task-convert",
                    "name": "convert-file",
                    "operation": "convert",
                },
                {
                    "id": "task-export",
                    "name": "export-file",
                    "operation": "export/url",
                    "result": {
                        "files": [
                            {
                                "filename": "output.dxf",
                                "url": "https://download.example.com/output.dxf",
                            }
                        ]
                    },
                },
            ],
        }

    def test_create_conversion_job(self) -> None:
        self.session.post.return_value = _MockResponse({"data": self._job_payload()})

        job = self.client.create_conversion_job()

        self.assertEqual(job["id"], "job-123")
        self.session.post.assert_called_once()
        url = self.session.post.call_args.args[0]
        self.assertTrue(url.endswith("/jobs"))
        payload = self.session.post.call_args.kwargs["json"]
        self.assertEqual(payload["tasks"]["convert-file"]["input_format"], "dwf")
        self.assertEqual(payload["tasks"]["convert-file"]["output_format"], "dxf")

    def test_upload_file(self) -> None:
        self.session.post.return_value = _MockResponse({})
        import_task = self._job_payload()["tasks"][0]

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "drawing.dwf"
            source.write_bytes(b"DWF DATA")
            self.client.upload_file(import_task, source)

        self.session.post.assert_called_once()
        self.assertEqual(self.session.post.call_args.args[0], "https://upload.example.com")
        kwargs = self.session.post.call_args.kwargs
        self.assertIn("data", kwargs)
        self.assertIn("files", kwargs)
        self.assertIn("file", kwargs["files"])

    def test_wait_for_completion(self) -> None:
        waiting = {"data": {"id": "job-123", "status": "processing", "tasks": []}}
        finished = {"data": {"id": "job-123", "status": "finished", "tasks": []}}
        self.session.get.side_effect = [_MockResponse(waiting), _MockResponse(finished)]

        job = self.client.wait_for_completion("job-123")

        self.assertEqual(job["status"], "finished")
        self.assertEqual(self.session.get.call_count, 2)

    def test_download_result(self) -> None:
        job = self._job_payload()
        self.session.get.return_value = _MockResponse({}, chunks=[b"abc", b"def"])

        with tempfile.TemporaryDirectory() as tmp:
            out = self.client.download_result(job, Path(tmp))
            self.assertTrue(out.exists())
            self.assertEqual(out.read_bytes(), b"abcdef")
            self.assertEqual(out.name, "output.dxf")

    def test_convert_end_to_end_mocked(self) -> None:
        self.session.post.side_effect = [
            _MockResponse({"data": self._job_payload()}),  # create job
            _MockResponse({}),  # upload
        ]
        finished = {"data": {**self._job_payload(), "status": "finished"}}
        self.session.get.side_effect = [
            _MockResponse(finished),  # wait_for_completion
            _MockResponse({}, chunks=[b"dxf-bytes"]),  # download
        ]

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.dwf"
            source.write_bytes(b"source")
            result = self.client.convert(ConversionRequest(source_path=source))

        self.assertEqual(result.status, ConversionStatus.COMPLETED)
        self.assertTrue(result.ok)
        self.assertIsNotNone(result.output_path)


if __name__ == "__main__":
    unittest.main()
