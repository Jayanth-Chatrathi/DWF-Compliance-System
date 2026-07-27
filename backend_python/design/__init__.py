"""Design understanding: read a converted DXF into a checkable DesignModel.

The DXF that CloudConvert produces from a plotted DWG/DWF keeps geometry inside per-viewport
blocks and exposes clean annotation text (floor labels, unit names, areas, setbacks, plot no,
road/corridor widths). This package reads those into a structured DesignModel that the
compliance engine measures against the municipal PlanningRules.

Design facts are text-annotation-driven (deterministic and high-confidence). Values that can
only be established geometrically (e.g. exact clear setback distance) are captured as
annotations with the confidence they deserve, and flagged for verification downstream rather
than over-claimed.
"""

from .models import DesignModel, Unit, SetbackAnnotation
from .dxf_reader import read_design

__all__ = ["DesignModel", "Unit", "SetbackAnnotation", "read_design"]
