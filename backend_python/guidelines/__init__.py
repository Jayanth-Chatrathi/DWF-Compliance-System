"""Municipal guideline extraction: certificate rasters -> structured PlanningRules.

The planning conditions live as scanned government e-certificates embedded in the drawing
(Sharjah Dept. of Town Planning & Survey). `dwg.ole_rasters` lifts them out of the DWG's
OLE2FRAME entities as images; this package turns them into machine-checkable rules.

Extraction is content-addressed by image SHA-256 so it is deterministic and cacheable. A live
vision/OCR backend (openai/anthropic/tesseract) can be wired in later; the default 'cache'
backend reads committed seed extractions under `guidelines/seeded/`.
"""

from .models import PlanningRules, PlotInfo
from .extractor import extract_planning_rules, GuidelineExtractionError

__all__ = [
    "PlanningRules",
    "PlotInfo",
    "extract_planning_rules",
    "GuidelineExtractionError",
]
