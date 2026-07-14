"""Integration tests for process_dwf.py using mocked CloudConvert responses."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from conversion.cloudconvert import CloudConvertClient, CloudConvertConfig
from dxf.parser import EzdxfParser
from process_dwf import process_dwf


class _MockResponse:
    def __init__(self, payload=None, chunks=None, status_code=200):
        self._payload = payload or {}
        self._chunks = chunks or []
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=8192):
        _ = chunk_size
        for chunk in self._chunks:
            yield chunk


class TestProcessDwfIntegration(unittest.TestCase):
    def _job_payload(self):
        return {
            "id": "job-xyz",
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
                                "filename": "converted.dxf",
                                "url": "https://download.example.com/converted.dxf",
                            }
                        ]
                    },
                },
            ],
        }

    def test_process_dwf_success_writes_all_outputs(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"
        dxf_bytes = fixture_path.read_bytes()

        session = MagicMock()
        client = CloudConvertClient(
            config=CloudConvertConfig(api_key="test-key", poll_interval_seconds=0.0),
            session=session,
        )

        session.post.side_effect = [
            _MockResponse({"data": self._job_payload()}),
            _MockResponse({}),
        ]
        finished = {"data": {**self._job_payload(), "status": "finished"}}
        session.get.side_effect = [
            _MockResponse(finished),
            _MockResponse({}, chunks=[dxf_bytes]),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dwf_path = tmp_path / "drawing.dwf"
            output_dir = tmp_path / "output"
            regulations_path = tmp_path / "ocr_rules.json"
            dwf_path.write_bytes(b"dummy dwf")
            regulations_path.write_text(
                json.dumps({"thresholds": {"door_min_width": 950}}, indent=2),
                encoding="utf-8",
            )

            report = process_dwf(
                dwf_path,
                output_dir=output_dir,
                conversion_client=client,
                dxf_parser=EzdxfParser(write_semantic_output=True, output_filename="dxf_semantic.json"),
                regulation_rules_path=regulations_path,
            )

            self.assertEqual(report["conversion_status"], "completed")
            self.assertEqual(report["errors"], [])
            self.assertGreater(report["entity_counts"]["normalized_entities"], 0)
            self.assertGreater(report["entity_counts"]["cad_total_entities"], 0)
            self.assertGreaterEqual(report["entity_counts"]["segmented_pages"], 1)
            self.assertGreaterEqual(report["entity_counts"]["normalized_page_entities"], 1)
            self.assertGreater(report["processing_time_seconds"], 0)
            self.assertGreater(len(report["layers_detected"]), 0)

            self.assertTrue((output_dir / "converted.dxf").exists())
            self.assertTrue((output_dir / "dxf_semantic.json").exists())
            self.assertTrue((output_dir / "entity_registry.json").exists())
            self.assertTrue((output_dir / "semantic" / "page_semantic.json").exists())
            self.assertTrue((output_dir / "cad_model.json").exists())
            self.assertTrue((output_dir / "relation_graph.json").exists())
            self.assertTrue((output_dir / "building_spatial_model.json").exists())
            self.assertTrue((output_dir / "building_knowledge_model.json").exists())
            self.assertTrue((output_dir / "knowledge_graph.json").exists())
            self.assertTrue((output_dir / "compliance_report.json").exists())
            self.assertTrue((output_dir / "spatial_debug.json").exists())
            self.assertTrue((output_dir / "processing_report.json").exists())
            self.assertTrue((output_dir / "run_manifest.json").exists())

            persisted = json.loads((output_dir / "processing_report.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["conversion_status"], "completed")
            self.assertEqual(persisted["inputs"]["regulation_rules"], str(regulations_path))

            manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["conversion_status"], "completed")
            self.assertIn("runtime_settings", manifest)
            self.assertIn("relation_graph", manifest["artifacts"])

            page_semantic = json.loads((output_dir / "semantic" / "page_semantic.json").read_text(encoding="utf-8"))
            self.assertIn("entity_registry", page_semantic)
            self.assertIn("entity_ids", page_semantic["pages"][0])
            self.assertNotIn("entities", page_semantic["pages"][0])

    def test_process_dwf_conversion_failure_writes_report(self) -> None:
        session = MagicMock()
        client = CloudConvertClient(
            config=CloudConvertConfig(api_key="test-key", poll_interval_seconds=0.0),
            session=session,
        )

        session.post.side_effect = [
            _MockResponse({"data": self._job_payload()}),
            _MockResponse({}),
        ]
        failed = {"data": {**self._job_payload(), "status": "failed"}}
        session.get.side_effect = [_MockResponse(failed)]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dwf_path = tmp_path / "drawing.dwf"
            output_dir = tmp_path / "output"
            dwf_path.write_bytes(b"dummy dwf")

            report = process_dwf(dwf_path, output_dir=output_dir, conversion_client=client)

            self.assertEqual(report["conversion_status"], "failed")
            self.assertGreater(len(report["errors"]), 0)
            self.assertEqual(report["entity_counts"]["normalized_entities"], 0)
            self.assertTrue((output_dir / "processing_report.json").exists())

    def test_process_dwf_can_reuse_preconverted_dxf(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "sample_entities.dxf"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dwf_path = tmp_path / "drawing.dwf"
            output_dir = tmp_path / "output"
            dwf_path.write_bytes(b"dummy dwf")

            report = process_dwf(
                dwf_path,
                output_dir=output_dir,
                dxf_parser=EzdxfParser(write_semantic_output=True, output_filename="dxf_semantic.json"),
                preconverted_dxf_path=fixture_path,
                spatial_index_backend="grid",
                normalize_workers=1,
            )

            self.assertEqual(report["conversion_status"], "completed")
            self.assertEqual(report["errors"], [])
            manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["runtime_settings"]["spatial_index_backend"], "grid")
            self.assertEqual(manifest["runtime_settings"]["normalize_workers"], 1)
            self.assertEqual(manifest["runtime_settings"]["preconverted_dxf"], str(fixture_path))


if __name__ == "__main__":
    unittest.main()
