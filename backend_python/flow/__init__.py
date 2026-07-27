"""Deterministic LangGraph compliance flow: DWG/DWF -> DXF -> planning-conditions check -> PDF.

Usage:
    from flow import run_flow
    final = run_flow("drawing.dwg")          # writes artifacts + PDF into data/jobs/<name>-<sha8>/
    print(final["report"].summary["verdict"])
"""

from .graph import build_graph, run_flow

__all__ = ["build_graph", "run_flow"]
