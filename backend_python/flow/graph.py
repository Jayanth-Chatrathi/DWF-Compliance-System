"""LangGraph assembly + run_flow() entry point.

The graph is a deterministic linear DAG:

    START -> read_drawing -> parse_design -> extract_rules -> evaluate -> report -> END

Input is a `.dwg` and nothing else. `read_drawing` extracts the embedded certificate rasters
and `parse_design` reads the same DWG's vector/text layer in-process, so the two could run in
parallel; they are ordered here for a fully deterministic, side-effect-clear run. Each node
writes its artifact into the job dir.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from langgraph.graph import END, START, StateGraph

from .nodes import evaluate_node, extract_rules_node, parse_design_node, read_drawing_node, report_node
from .state import FlowState

LOGGER = logging.getLogger(__name__)

_BACKEND_ROOT = Path(__file__).resolve().parents[1]   # backend_python/
_DATA = _BACKEND_ROOT.parent / "data"


def build_graph():
    """Compile and return the LangGraph app."""
    g = StateGraph(FlowState)
    g.add_node("read_drawing", read_drawing_node)
    g.add_node("parse_design", parse_design_node)
    g.add_node("extract_rules", extract_rules_node)
    g.add_node("evaluate", evaluate_node)
    g.add_node("report", report_node)

    g.add_edge(START, "read_drawing")
    g.add_edge("read_drawing", "parse_design")
    g.add_edge("parse_design", "extract_rules")
    g.add_edge("extract_rules", "evaluate")
    g.add_edge("evaluate", "report")
    g.add_edge("report", END)
    return g.compile()


def _sha256(path: Path, length: Optional[int] = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    return digest[:length] if length else digest


def run_flow(
    input_path: "Path | str",
    *,
    job_dir: "Path | str | None" = None,
    cache_dir: "Path | str | None" = None,
    backend: str = "cache",
) -> Dict[str, Any]:
    """Run the full compliance flow on a `.dwg` drawing and return the final state.

    Both the design and the municipal certificates come from the one DWG: no companion DWF, no
    format conversion, no third-party conversion service.

    Writes extraction.json, design.json, rules.json, compliance_report.json,
    compliance_report.pdf, and run_manifest.json into the job directory.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        raise FileNotFoundError(input_path)
    if input_path.suffix.lower() != ".dwg":
        raise ValueError(
            f"Unsupported input {input_path.name!r}: this pipeline reads .dwg drawings only "
            "(DWF/DWFx support was removed along with the conversion step)."
        )
    job_dir = Path(job_dir) if job_dir else _DATA / "jobs" / f"{input_path.stem}-{_sha256(input_path, 8)}"
    job_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(cache_dir) if cache_dir else _DATA / "dwg_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    app = build_graph()
    final = app.invoke({
        "input_path": str(input_path),
        "job_dir": str(job_dir),
        "cache_dir": str(cache_dir),
        "backend": backend,
    })
    _write_manifest(job_dir, input_path, final)
    return final


def _write_manifest(job_dir: Path, input_path: Path, final: Dict[str, Any]) -> None:
    report = final.get("report")
    manifest: Dict[str, Any] = {
        "input": {"file": input_path.name, "sha256": _sha256(input_path)},
        "verdict": report.summary.get("verdict") if report else None,
        "summary": dict(report.summary) if report else {},
        "warnings": final.get("warnings", []),
        "artifacts": {},
    }
    for name, p in (final.get("artifacts") or {}).items():
        path = Path(p)
        if path.exists():
            manifest["artifacts"][name] = {"path": str(path), "sha256": _sha256(path)}
    (job_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
