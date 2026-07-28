"""Data models for the extracted design (what the drawing proposes)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Unit:
    """A labelled space in the design (shop, mezzanine unit, office, studio, room...)."""

    label: str
    kind: str = "unknown"          # commercial | office | residential | studio | mezzanine_unit | unknown
    floor: str = ""                # ground | mezzanine | first | ...
    area_sqm: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SetbackAnnotation:
    """A 'SETBACK' callout found on a plan, with the nearest dimension value if resolvable."""

    label: str
    value_m: Optional[float]
    block: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DesignModel:
    """Structured, checkable summary of the proposed design."""

    source_drawing: str = ""
    plot_no: str = ""
    plot_no_candidates: List[str] = field(default_factory=list)

    floors_present: List[str] = field(default_factory=list)     # canonical, ground..roof
    occupiable_floors: List[str] = field(default_factory=list)  # excludes roof
    height_code: str = ""                                       # e.g. "G+M+1"
    height_code_annotated: str = ""                             # verbatim from drawing if present

    uses_present: List[str] = field(default_factory=list)       # commercial|office|residential|studio
    units: List[Unit] = field(default_factory=list)
    total_unit_area_sqm: Optional[float] = None
    studios_present: bool = False

    setbacks: List[SetbackAnnotation] = field(default_factory=list)
    annotated_setback_m: Optional[float] = None                 # representative (modal) as-drawn setback

    parking_annotations: List[str] = field(default_factory=list)
    road_width_m: Optional[float] = None
    commercial_corridor_width_m: Optional[float] = None
    built_up_pct: Optional[float] = None

    text_annotation_count: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["units"] = [u.to_dict() for u in self.units]
        payload["setbacks"] = [s.to_dict() for s in self.setbacks]
        return payload
