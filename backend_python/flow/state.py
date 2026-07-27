"""Typed state passed between LangGraph nodes.

Keys are written by exactly one node in the linear DAG (convert -> parse_design -> extract_rules
-> evaluate -> report), so no channel reducers are needed and the run is deterministic. Dataclass
objects (DesignModel, PlanningRules, ComplianceReport) are carried in-state; their JSON forms are
written to the job directory as artifacts by the nodes.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class FlowState(TypedDict, total=False):
    # inputs
    input_path: str
    job_dir: str
    cache_dir: str
    backend: str                 # guideline extraction backend: cache|gemini|openai|anthropic|tesseract
    input_format: Optional[str]  # override (dwf/dwg); default from extension
    guidelines_input: Optional[str]  # separate source for the planning certificates (e.g. the
                                     # plotted DWF); a source DWG usually only carries low-res OLE
                                     # cert previews, so the design and guidelines can differ.

    # produced by convert
    conversion: Dict[str, Any]
    dxf_path: str
    rasters: List[str]               # rasters from the design input
    guideline_rasters: List[str]     # rasters to OCR for guidelines (design's own, or guidelines_input's)

    # produced by parse_design / extract_rules / evaluate / report
    design: Any                  # design.models.DesignModel
    rules: Any                   # guidelines.models.PlanningRules
    report: Any                  # compliance.models.ComplianceReport
    pdf_path: str

    # bookkeeping
    artifacts: Dict[str, str]
    warnings: List[str]
