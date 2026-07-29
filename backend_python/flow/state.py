"""Typed state passed between LangGraph nodes.

Keys are written by exactly one node in the linear DAG (read_drawing -> parse_design ->
extract_rules -> measure_site -> evaluate -> report), so no channel reducers are needed and the
run is deterministic. Dataclass objects (DesignModel, PlanningRules, SiteGeometry,
ComplianceReport) are carried in-state; their JSON forms are written to the job directory as
artifacts by the nodes.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class FlowState(TypedDict, total=False):
    # inputs
    input_path: str              # a .dwg drawing (the only supported input format)
    job_dir: str
    cache_dir: str
    backend: str                 # guideline extraction backend: cache|gemini|openai|anthropic|tesseract
    # Directory holding process_dwg.py's extraction artifacts for the same drawing. Optional:
    # the flow measures plot geometry from dxf_semantic.json when it is present and falls back
    # to annotation-derived values when it is not, so the CLI still runs on a bare .dwg.
    extraction_dir: str

    # produced by read_drawing
    rasters: List[str]           # certificate images extracted from the DWG's OLE2FRAME entities

    # produced by parse_design / extract_rules / measure_site / evaluate / report
    design: Any                  # design.models.DesignModel
    rules: Any                   # guidelines.models.PlanningRules
    site: Any                    # design.site_geometry.SiteGeometry | None
    report: Any                  # compliance.models.ComplianceReport
    pdf_path: str

    # bookkeeping
    artifacts: Dict[str, str]
    warnings: List[str]
