"""LangGraph node functions. Each is a pure step that reads the state and returns a partial
update, and (where it produces a durable artifact) writes JSON/PDF into the job directory."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

from compliance.plot_engine import evaluate_plot_compliance
from design import read_design, read_site_geometry
from design.depiction import apply_depiction
from dwg.isolation import run_isolated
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
    # extract_dwg_rasters loads the DWG via Aspose.CAD's native parser, which can crash the
    # whole process on a corrupt/malicious file (see dwg/isolation.py) - isolate it.
    rasters = run_isolated(extract_dwg_rasters, state["input_path"], Path(state["cache_dir"]) / "rasters")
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
    # Also isolated (see read_drawing_node above / dwg/isolation.py): read_design loads the
    # same DWG through the same native Aspose.CAD parser.
    design = run_isolated(read_design, state["input_path"])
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


def measure_site_node(state: FlowState) -> Dict[str, Any]:
    """Measure the plot boundary and building outline from the extraction artifacts.

    Runs after `extract_rules` because the certificate's plot area/dimensions are what a
    candidate plot polygon is reconciled against -- geometry is only trusted when the two
    independent sources agree. Optional at every step: with no `extraction_dir`, no
    `dxf_semantic.json`, or no reconcilable polygon, this yields None and the evaluators fall
    back to the annotation-derived setback and coverage exactly as before.
    """
    rules = state["rules"]
    dims = [v for v in (rules.plot.dimensions_m or {}).values() if isinstance(v, (int, float))]
    site = read_site_geometry(
        state.get("extraction_dir"),
        plot_area_sqm=rules.plot.area_sqm,
        plot_dimensions_m=dims,
    )
    if site is None:
        LOGGER.info("measure_site: no reconcilable plot geometry; using annotation-derived values")
        return {"site": None}

    _write_json(Path(state["job_dir"]) / "site_geometry.json", site.to_dict())
    # The plot copies the geometry just reconciled are one per drawn storey, which is what turns
    # the design's raw label tallies into physical counts (16 BATH labels -> 13 bathrooms). The
    # design model is built before this node runs and cannot do it alone; design.json is rewritten
    # with the result in evaluate_node.
    apply_depiction(state["design"], site.depiction)
    LOGGER.info("measure_site: plot=%.2f m2 built-up=%.2f m2 coverage=%.1f%% clearances=%s views=%d",
                site.plot_area_sqm, site.built_up_area_sqm, site.coverage_pct, site.clearances_m(),
                site.depiction.plan_view_count)
    # `warnings` stays single-writer (parse_design) so the DAG needs no channel reducer; the run
    # manifest folds this node's caveats in from the SiteGeometry itself.
    return {"site": site}


def evaluate_node(state: FlowState) -> Dict[str, Any]:
    """Evaluate the design against the rules into a ComplianceReport."""
    design = state["design"]
    report = evaluate_plot_compliance(design, state["rules"], site=state.get("site"))
    _write_json(Path(state["job_dir"]) / "compliance_report.json", report.to_dict())
    # evaluate_plot_compliance reconciles the design's provisional plot number against the
    # certificate, which is the only authority for it. design.json was written back in
    # parse_design_node, *before* the certificate had even been read, so without this rewrite
    # the artifact on disk keeps the drawing's unreconciled guess -- and design.json is what
    # the Data Viewer, /results and the RAG chunker all read. The whole report would say
    # "plot 9903" while design.json said 9904.
    _write_json(Path(state["job_dir"]) / "design.json", design.to_dict())
    LOGGER.info("evaluate: verdict=%s plot=%s (%s) summary=%s", report.summary.get("verdict"),
                design.plot_no, design.plot_no_source or "unreconciled", report.summary)
    return {"report": report}


def report_node(state: FlowState) -> Dict[str, Any]:
    """Render the fixed-template PDF report."""
    job = Path(state["job_dir"])
    pdf = render_report(
        state["design"], state["rules"], state["report"], job / "compliance_report.pdf",
        meta={"source_file": Path(state["input_path"]).name, "job_dir": str(job),
              "generated_at": state["report"].generated_at},
        site=state.get("site"),
    )
    artifacts = {
        "extraction": str(job / "extraction.json"),
        "design": str(job / "design.json"),
        "rules": str(job / "rules.json"),
        # Only written when the plot geometry reconciled; _write_manifest skips missing paths.
        "site_geometry": str(job / "site_geometry.json"),
        "compliance_report_json": str(job / "compliance_report.json"),
        "compliance_report_pdf": str(pdf),
    }
    return {"pdf_path": str(pdf), "artifacts": artifacts}
