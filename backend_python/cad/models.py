"""CAD model entity types and base structures for Phase 13.

All confidence values are evidence-derived.  No entity type is forced
when evidence is insufficient; the default is UNKNOWN.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class CADEntityType(str, Enum):
    # original Phase 13 types
    WALL       = "WALL"
    DOOR       = "DOOR"
    WINDOW     = "WINDOW"
    ROOM       = "ROOM"
    DIMENSION  = "DIMENSION"
    SYMBOL     = "SYMBOL"
    TEXT       = "TEXT"
    POINT      = "POINT"
    # Phase 13.5 additions
    ARC        = "ARC"
    CIRCLE     = "CIRCLE"
    CURVE      = "CURVE"
    BLOCK      = "BLOCK"
    HATCH      = "HATCH"
    LEADER     = "LEADER"
    GROUP      = "GROUP"
    UNKNOWN    = "UNKNOWN"


# Minimum confidence required to accept a non-UNKNOWN classification
CLASSIFICATION_THRESHOLD = 0.40


@dataclass
class BoundingBox:
    min_x: float
    min_y: float
    max_x: float
    max_y: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_y - self.min_y

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> Tuple[float, float]:
        return (self.min_x + self.width / 2, self.min_y + self.height / 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "min_x": self.min_x, "min_y": self.min_y,
            "max_x": self.max_x, "max_y": self.max_y,
            "width": round(self.width, 4), "height": round(self.height, 4),
        }


@dataclass
class CADEntity:
    """A classified engineering entity with evidence and confidence."""
    entity_id: str
    source_entity_ref: str
    source_file: str
    primitive_type: str       # normalized primitive type: LINE / POLYLINE / TEXT / ARC / CIRCLE / ...
    cad_type: CADEntityType
    confidence: float
    evidence: List[str]
    geometry: Optional[Dict[str, Any]]   # unchanged from semantic layer
    bounding_box: Optional[BoundingBox]
    layer: Optional[str]
    text_content: Optional[str]
    source_record_index: Optional[int] = None  # legacy fallback field
    attributes: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "entity_id": self.entity_id,
            "source_entity_ref": self.source_entity_ref,
            "source_file": self.source_file,
            "primitive_type": self.primitive_type,
            "cad_type": self.cad_type.value,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "geometry": self.geometry,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "layer": self.layer,
            "text_content": self.text_content,
            "attributes": self.attributes,
        }
        if self.source_record_index is not None:
            data["source_record_index"] = self.source_record_index
        return data
