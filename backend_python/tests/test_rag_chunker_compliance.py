"""Tests for rag/chunker.py's compliance chunks -- what the chat assistant can actually quote.

Two engines emit `compliance_report.json` in the same shape but with different evidence keys
(see compliance/plot_engine.py's docstring): `engine.py`'s egress rules use bare
`measured`/`required` in millimetres, `plot_engine.py`'s municipal rules use `observed_m`/
`required_m` in metres and `observed_pct` for coverage. The chunker read only the first pair, so
every measured plot finding reached the retriever as a bare status with no number attached.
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
