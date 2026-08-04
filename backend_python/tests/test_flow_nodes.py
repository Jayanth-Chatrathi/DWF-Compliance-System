"""Tests for flow/nodes.py -- the durable artifacts each pipeline step leaves on disk.

The artifact a node writes is not an implementation detail: design.json is what the Data
Viewer, /results and the RAG chunker all read, so a value corrected in memory but not
rewritten to disk is a value the rest of the system never sees.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from design.models import DesignModel
from flow.nodes import evaluate_node
from guidelines.models import PlanningRules, PlotInfo


class TestEvaluateNodePersistsReconciledDesign(unittest.TestCase):
    def _run(self, design: DesignModel, cert_plot: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            # parse_design_node writes design.json first, before the certificate is read.
            (job / "design.json").write_text(json.dumps(design.to_dict(), indent=2), encoding="utf-8")
            rules = PlanningRules(plot=PlotInfo(plot_no=cert_plot))
            evaluate_node({"design": design, "rules": rules, "job_dir": str(job)})
            return json.loads((job / "design.json").read_text(encoding="utf-8"))

    def test_reconciled_plot_number_reaches_disk(self) -> None:
        """The certificate settles the plot number, but it is read two nodes after
        design.json is written. Without a rewrite the report says "plot 9903"
        while design.json still says the drawing's provisional 9904."""
        design = DesignModel(
            source_drawing="input.dwg",
            plot_no="9904",
            plot_no_candidates=["9904", "9901", "9902", "9903"],
            plot_no_title_block="9904",
            plot_no_source="title_block",
        )

        on_disk = self._run(design, cert_plot="9903")

        self.assertEqual(on_disk["plot_no"], "9903")
        self.assertEqual(on_disk["plot_no_source"], "certificate")

    def test_title_block_number_is_still_recorded_after_reconciliation(self) -> None:
        """The drawing's own number is a genuine identity mismatch worth
        disclosing, so reconciling must not erase it."""
        design = DesignModel(
            source_drawing="input.dwg",
            plot_no="9904",
            plot_no_candidates=["9904", "9903"],
            plot_no_title_block="9904",
            plot_no_source="title_block",
        )

        on_disk = self._run(design, cert_plot="9903")

        self.assertEqual(on_disk["plot_no"], "9903")
        self.assertEqual(on_disk["plot_no_title_block"], "9904")

    def test_compliance_report_is_written_alongside(self) -> None:
        design = DesignModel(source_drawing="input.dwg", plot_no="9903", plot_no_candidates=["9903"])
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            rules = PlanningRules(plot=PlotInfo(plot_no="9903"))
            result = evaluate_node({"design": design, "rules": rules, "job_dir": str(job)})

            self.assertTrue((job / "compliance_report.json").exists())
            self.assertIn("report", result)


if __name__ == "__main__":
    unittest.main()
