"""Design understanding: read a DWG into a checkable DesignModel.

The drawing is read directly with Aspose.CAD -- there is no conversion step. Its annotation
layer exposes the design facts we check (floor labels, unit names, areas, setback callouts,
plot no, road/corridor widths); `annotations.py` turns those into a structured DesignModel that
the compliance engine measures against the municipal PlanningRules.

Design facts are text-annotation-driven (deterministic and high-confidence). Values that can
only be established geometrically (e.g. exact clear setback distance) are captured as
annotations with the confidence they deserve, and flagged for verification downstream rather
than over-claimed.
"""

from .annotations import build_design_model, clean_text
from .dwg_reader import read_design
from .models import DesignModel, SetbackAnnotation, Unit

__all__ = ["DesignModel", "Unit", "SetbackAnnotation", "read_design", "build_design_model", "clean_text"]
