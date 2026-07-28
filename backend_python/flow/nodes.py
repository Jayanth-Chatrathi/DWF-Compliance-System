"""LangGraph node functions. Each is a pure step that reads the state and returns a partial
update, and (where it produces a durable artifact) writes JSON/PDF into the job directory."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

from compliance.plot_engine import evaluate_plot_compliance
from design import read_design
from dwg.ole_rasters import extract_dwg_rasters
from guidelines import extract_planning_rules
from report import render_report

from .state import FlowState

LOGGER = logging.getLogger(__name__)


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def read_drawing_node(state: FlowState) -> Dict[str, Any]:
    """Pull the municipal certificate images out of the DWG's embedded OLE objects.

    This replaces the old CloudConvert conversion step. The design side needs no preparation at
    all -- `parse_design` reads the DWG in-process via Aspose.CAD -- so the only thing to extract
    up front is the certificate rasters, which are embedded as OLE objects rather than being part
    of the vector drawing. See dwg/ole_rasters.py for where they live and why.
    """
    job = Path(state["job_dir"])
    rasters = extract_dwg_rasters(state["input_path"], Path(state["cache_dir"]) / "rasters")
    payload = {
        "input": Path(state["input_path"]).name,
        "source": "dwg-embedded-ole",
        "rasters": [str(r) for r in rasters],
    }
    _write_json(job / "extraction.json", payload)
    LOGGER.info("read_drawing: %d certificate raster(s) from %s",
                len(rasters), Path(state["input_path"]).name)
    return {"rasters": [str(r) for r in rasters]}


def parse_design_node(state: FlowState) -> Dict[str, Any]:
    """Read the DWG into a DesignModel (floors, units, setbacks, uses) via Aspose.CAD."""
    design = read_design(state["input_path"])
    _write_json(Path(state["job_dir"]) / "design.json", design.to_dict())
    LOGGER.info("parse_design: plot=%s floors=%s uses=%s", design.plot_no, design.floors_present, design.uses_present)
    return {"design": design, "warnings": list(design.warnings)}


def extract_rules_node(state: FlowState) -> Dict[str, Any]:
    """Extract municipal PlanningRules from the certificate rasters."""
    rules = extract_planning_rules(
        [Path(r) for r in state.get("rasters", [])],
        backend=state.get("backend", "cache"),
        cache_dir=Path(state["cache_dir"]),
    )
    _write_json(Path(state["job_dir"]) / "rules.json", rules.to_dict())
    LOGGER.info("extract_rules: plot=%s use=%s height=%s setback=%s/%s", rules.plot.plot_no,
                rules.permitted_use, rules.height_code, rules.setback_side_m, rules.setback_rear_m)
    return {"rules": rules}


def evaluate_node(state: FlowState) -> Dict[str, Any]:
    """Evaluate the design against the rules into a ComplianceReport."""
    report = evaluate_plot_compliance(state["design"], state["rules"])
    _write_json(Path(state["job_dir"]) / "compliance_report.json", report.to_dict())
    LOGGER.info("evaluate: verdict=%s summary=%s", report.summary.get("verdict"), report.summary)
    return {"report": report}


def report_node(state: FlowState) -> Dict[str, Any]:
    """Render the fixed-template PDF report."""
    job = Path(state["job_dir"])
    pdf = render_report(
        state["design"], state["rules"], state["report"], job / "compliance_report.pdf",
        meta={"source_file": Path(state["input_path"]).name, "job_dir": str(job),
              "generated_at": state["report"].generated_at},
    )
    artifacts = {
        "extraction": str(job / "extraction.json"),
        "design": str(job / "design.json"),
        "rules": str(job / "rules.json"),
        "compliance_report_json": str(job / "compliance_report.json"),
        "compliance_report_pdf": str(pdf),
    }
    return {"pdf_path": str(pdf), "artifacts": artifacts}
