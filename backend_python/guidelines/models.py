"""Structured representation of the municipal planning conditions for a plot."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class PlotInfo:
    """Facts about the plot, read from the survey/plot certificate."""

    plot_no: str = ""
    survey_no: str = ""
    zone: str = ""
    area_sqm: Optional[float] = None
    dimensions_m: Dict[str, float] = field(default_factory=dict)  # {"front": 30.0, "side": 21.5}
    owner: str = ""
    road_width_m: Optional[float] = None
    commercial_corridor_width_m: Optional[float] = None
    scale: str = ""
    issued_date: str = ""
    reference: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PlanningRules:
    """The checkable planning conditions for a plot (from the conditions certificate)."""

    plot: PlotInfo = field(default_factory=PlotInfo)

    permitted_use: List[str] = field(default_factory=list)      # normalized: commercial/office/residential
    permitted_use_text: str = ""                                # original wording (may be Arabic)
    permitted_floors: List[str] = field(default_factory=list)   # ground/mezzanine/first/...
    height_code: str = ""                                       # e.g. "G+M+1"

    setback_side_m: Optional[float] = None
    setback_rear_m: Optional[float] = None
    setback_front_note: str = ""

    parking_mandatory: Optional[bool] = None
    parking_note: str = ""

    mezzanine_residential_allowed: Optional[bool] = None
    mezzanine_uses: List[str] = field(default_factory=list)

    conditions: List[str] = field(default_factory=list)         # free-form textual conditions
    validity_months: Optional[int] = None
    source: Dict[str, Any] = field(default_factory=dict)        # {backend, images, language, extracted_at}

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["plot"] = self.plot.to_dict()
        return payload
