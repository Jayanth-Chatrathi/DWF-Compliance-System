"""LangGraph node functions. Each is a pure step that reads the state and returns a partial
update, and (where it produces a durable artifact) writes JSON/PDF into the job directory."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

from compliance.plot_engine import evaluate_plot_compliance
from conversion import CloudConvertClient
from design import read_design
from guidelines import extract_planning_rules
from report import render_report

from .state import FlowState

LOGGER = logging.getLogger(__name__)


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def convert_node(state: FlowState) -> Dict[str, Any]:
    """DWG/DWF -> DXF (+ raster sidecars) via CloudConvert, cached by input hash.

    The design comes from `input_path`. Guideline certificates come from `guidelines_input` if
    given (converted separately), else from the design input's own rasters. A source DWG typically
    yields no cert rasters (they are low-res OLE previews), so point `guidelines_input` at the
    plotted DWF for those jobs.
    """
    client = CloudConvertClient()
    res = client.convert(
        state["input_path"], output_format="dxf",
        cache_dir=state["cache_dir"], input_format=state.get("input_format"),
    )
    job = Path(state["job_dir"])
    _write_json(job / "conversion.json", res.to_dict())
    design_rasters = [str(r) for r in res.rasters]

    guidelines_input = state.get("guidelines_input")
    if guidelines_input and Path(guidelines_input).resolve() != Path(state["input_path"]).resolve():
        gres = client.convert(guidelines_input, output_format="dxf", cache_dir=state["cache_dir"])
        guideline_rasters = [str(r) for r in gres.rasters]
        _write_json(job / "guidelines_conversion.json", gres.to_dict())
        LOGGER.info("convert: guidelines from %s -> %d rasters", Path(guidelines_input).name, len(guideline_rasters))
    else:
        guideline_rasters = design_rasters

    LOGGER.info("convert: design dxf=%s rasters=%d (cache=%s); guideline rasters=%d",
                res.dxf.name if res.dxf else None, len(design_rasters), res.from_cache, len(guideline_rasters))
    return {
        "conversion": res.to_dict(),
        "dxf_path": str(res.dxf) if res.dxf else "",
        "rasters": design_rasters,
        "guideline_rasters": guideline_rasters,
    }


def parse_design_node(state: FlowState) -> Dict[str, Any]:
    """Read the DXF into a DesignModel (floors, units, setbacks, uses)."""
    design = read_design(state["dxf_path"])
    _write_json(Path(state["job_dir"]) / "design.json", design.to_dict())
    LOGGER.info("parse_design: plot=%s floors=%s uses=%s", design.plot_no, design.floors_present, design.uses_present)
    return {"design": design, "warnings": list(design.warnings)}


def extract_rules_node(state: FlowState) -> Dict[str, Any]:
    """Extract municipal PlanningRules from the certificate rasters."""
    rasters = state.get("guideline_rasters") or state.get("rasters", [])
    rules = extract_planning_rules(
        [Path(r) for r in rasters],
        backend=state.get("backend", "cache"),
        cache_dir=Path(state["cache_dir"]),
    )
    _write_json(Path(state["job_dir"]) / "rules.json", rules.to_dict())
    LOGGER.info("extract_rules: use=%s height=%s setback=%s/%s", rules.permitted_use, rules.height_code,
                rules.setback_side_m, rules.setback_rear_m)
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
        "conversion": str(job / "conversion.json"),
        "design": str(job / "design.json"),
        "rules": str(job / "rules.json"),
        "compliance_report_json": str(job / "compliance_report.json"),
        "compliance_report_pdf": str(pdf),
    }
    return {"pdf_path": str(pdf), "artifacts": artifacts}
