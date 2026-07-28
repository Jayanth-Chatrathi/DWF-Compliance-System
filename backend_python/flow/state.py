"""Typed state passed between LangGraph nodes.

Keys are written by exactly one node in the linear DAG (read_drawing -> parse_design ->
extract_rules -> evaluate -> report), so no channel reducers are needed and the run is
deterministic. Dataclass objects (DesignModel, PlanningRules, ComplianceReport) are carried
in-state; their JSON forms are written to the job directory as artifacts by the nodes.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class FlowState(TypedDict, total=False):
    # inputs
    input_path: str              # a .dwg drawing (the only supported input format)
    job_dir: str
    cache_dir: str
    backend: str                 # guideline extraction backend: cache|gemini|openai|anthropic|tesseract

    # produced by read_drawing
    rasters: List[str]           # certificate images extracted from the DWG's OLE2FRAME entities

    # produced by parse_design / extract_rules / evaluate / report
    design: Any                  # design.models.DesignModel
    rules: Any                   # guidelines.models.PlanningRules
    report: Any                  # compliance.models.ComplianceReport
    pdf_path: str

    # bookkeeping
    artifacts: Dict[str, str]
    warnings: List[str]
