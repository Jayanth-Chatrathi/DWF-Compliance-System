"""Tests for rag/chunker.py -- what the chat assistant can actually quote, and what it costs.

Compliance chunks: two engines emit `compliance_report.json` in the same shape but with
different evidence keys (see compliance/plot_engine.py's docstring): `engine.py`'s egress rules
use bare `measured`/`required` in millimetres, `plot_engine.py`'s municipal rules use
`observed_m`/`required_m` in metres and `observed_pct` for coverage. The chunker read only the
first pair, so every measured plot finding reached the retriever as a bare status with no
number attached.

CAD chunks: the chunker uses two fields of `cad_model.json` -- layer names and text labels --
which on a real job are 0.63 MB of a 2,831 MB file. It now reads them from the digest
`process_dwg.py` writes into `cad_model_summary.json`, and must produce byte-identical chunks
either way so that re-ingesting a job processed before the digest existed still works.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from rag.chunker import JobChunker


def _chunks_for(evaluations, summary=None):
    with tempfile.TemporaryDirectory() as tmp:
        job_dir = Path(tmp)
        (job_dir / "compliance_report.json").write_text(
            json.dumps({
                "summary": summary or {"total": len(evaluations), "passed": 0, "failed": 0,
                                       "warning": 0, "not_applicable": 0},
                "evaluations": evaluations,
            }),
            encoding="utf-8",
        )
        return JobChunker("job1", job_dir)._chunk_compliance()


def _evaluation(rule_id, evidence, status="FAILED"):
    return {
        "rule_id": rule_id,
        "rule_name": rule_id.replace("-", " ").title(),
        "status": status,
        "entity": "plot 9903",
        "page_id": None,
        "evidence": evidence,
        "confidence": 0.85,
    }


class TestComplianceChunkDetail(unittest.TestCase):
    def test_metre_evidence_reaches_the_chunk_text(self) -> None:
        """A measured setback is the whole point of the finding; it must be quotable."""
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})])

        self.assertIn("Measured 0.0m, required 3.0m.", chunks[0].text)

    def test_millimetre_evidence_still_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([_evaluation("R-DOOR-MIN-WIDTH", {"measured": 850.0, "required": 900.0})])

        self.assertIn("Measured 850.0mm, required 900.0mm.", chunks[0].text)

    def test_percentage_evidence_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-COVERAGE", {"observed_pct": 80.41, "required": "per approved manual"},
                        status="WARNING")
        ])

        self.assertIn("Measured 80.41%.", chunks[0].text)

    def test_reason_is_used_when_there_is_nothing_measured(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-MEZZ-USE", {"reason": "no mezzanine floor in design"},
                        status="NOT_APPLICABLE")
        ])

        self.assertIn("Reason: no mezzanine floor in design.", chunks[0].text)

    def test_a_finding_with_no_numbers_still_chunks(self) -> None:
        chunks = _chunks_for([_evaluation("R-PLOT-USE", {"method": "unit labels"}, status="PASSED")])

        self.assertEqual(len(chunks), 2)  # the finding plus the summary
        self.assertIn("R-PLOT-USE", chunks[0].text)

    def test_a_measured_zero_is_not_dropped_as_missing(self) -> None:
        """`0.0` is falsy; a building on the boundary is exactly what must not go unreported."""
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})])

        self.assertIn("Measured 0.0m", chunks[0].text)


class TestCadModelChunks(unittest.TestCase):
    LAYERS = {"A-Wall": {"purpose": "WALL"}, "plot": {"purpose": "UNKNOWN"}}
    LABELS = [
        {"entity_id": "e1", "text_content": "SHOP-01", "evidence": ["primitive_is_text"]},
        {"entity_id": "e2", "text_content": "AREA=50.91SQ.M"},
        {"entity_id": "e3", "text_content": "SHOP-01"},          # repeated across views
        {"entity_id": "e4", "text_content": "   "},              # whitespace only
    ]

    def _job(self, tmp, *, full=False, digest=False):
        job_dir = Path(tmp)
        if full:
            (job_dir / "cad_model.json").write_text(json.dumps({
                "documents": [{
                    "source_file": "input.dwg", "entity_count": 4,
                    "layer_table": self.LAYERS, "text_labels": self.LABELS,
                    # The sections nothing reads, and which make the real file multi-gigabyte.
                    "topology": {"wall_relationships": [{"entity_id_a": "a", "entity_id_b": "b"}]},
                    "evidence_records": [{"entity_id": "e1", "predicted": "TEXT"}],
                }],
            }), encoding="utf-8")
        if digest:
            (job_dir / "cad_model_summary.json").write_text(json.dumps({
                "total_entities": 4, "document_count": 1, "global_type_counts": {}, "warning_count": 0,
                "documents": [{
                    "source_file": "input.dwg", "entity_count": 4, "type_counts": {},
                    "layer_names": list(self.LAYERS), "text_labels": ["SHOP-01", "AREA=50.91SQ.M"],
                }],
            }), encoding="utf-8")
        return JobChunker("job1", job_dir)

    def test_digest_and_full_file_produce_identical_chunks(self) -> None:
        """A job ingested before the digest existed must chunk exactly the same way."""
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            legacy = self._job(a, full=True)._chunk_cad_model()
            digest = self._job(b, digest=True)._chunk_cad_model()

        self.assertEqual([c.text for c in legacy], [c.text for c in digest])
        self.assertEqual([c.metadata for c in legacy], [c.metadata for c in digest])

    def test_digest_is_preferred_over_the_multi_gigabyte_file(self) -> None:
        """Both present: the digest must win, or the saving never materialises."""
        with tempfile.TemporaryDirectory() as tmp:
            job = self._job(tmp, full=True, digest=True)
            # Make reading the full file fail loudly, so preferring it cannot pass silently.
            (Path(tmp) / "cad_model.json").write_text("{ not json", encoding="utf-8")

            chunks = job._chunk_cad_model()

        self.assertEqual(len(chunks), 2)
        self.assertIn("SHOP-01", chunks[1].text)

    def test_labels_are_deduplicated_and_blanks_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("Total 2 unique label(s)", labels.text)

    def test_layer_names_are_chunked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, digest=True)._chunk_cad_model()

        layers = next(c for c in chunks if c.metadata["chunk_type"] == "layer_summary")
        self.assertIn("A-Wall", layers.text)
        self.assertIn("Total 2 layer(s)", layers.text)

    def test_no_cad_artifacts_at_all_yields_no_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_cad_model(), [])

    def test_digest_without_documents_falls_back_to_the_full_file(self) -> None:
        """cad_model_summary.json predates the digest on jobs between the two changes."""
        with tempfile.TemporaryDirectory() as tmp:
            job = self._job(tmp, full=True)
            (Path(tmp) / "cad_model_summary.json").write_text(
                json.dumps({"total_entities": 4, "document_count": 1}), encoding="utf-8")

            chunks = job._chunk_cad_model()

        self.assertEqual(len(chunks), 2)
        self.assertIn("SHOP-01", chunks[1].text)


class TestComplianceSummaryChunk(unittest.TestCase):
    def test_failed_rules_are_named_in_the_summary(self) -> None:
        chunks = _chunks_for(
            [_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})],
            summary={"total": 8, "passed": 4, "failed": 1, "warning": 3, "not_applicable": 0},
        )
        summary = chunks[-1]

        self.assertEqual(summary.metadata["chunk_type"], "compliance_summary")
        self.assertIn("8 check(s)", summary.text)
        self.assertIn("Failed rules: R-PLOT-SETBACK.", summary.text)


if __name__ == "__main__":
    unittest.main()
