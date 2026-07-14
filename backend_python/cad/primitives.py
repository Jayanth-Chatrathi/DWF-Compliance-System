"""Primitive geometry models for Phase 13.5 CAD semantic expansion.

These are low-level geometric shapes extracted from normalized CAD entities.
They are input to the classifier, not final engineering entities.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .models import BoundingBox
from .spatial import bbox_from_points


@dataclass
class LinePrimitive:
    source_entity_id: str
    start: List[float]
    end: List[float]
    length: float
    angle_deg: float            # 0–180
    bounding_box: Optional[BoundingBox]
    confidence: float

    @classmethod
    def from_geometry(cls, source_id: str, geo: Dict[str, Any], confidence: float) -> "LinePrimitive":
        start = geo.get("start", [0.0, 0.0])
        end   = geo.get("end",   [0.0, 0.0])
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = round(math.hypot(dx, dy), 4)
        angle  = round(math.degrees(math.atan2(dy, dx)) % 180, 3)
        return cls(
            source_entity_id=source_id,
            start=start, end=end,
            length=length, angle_deg=angle,
            bounding_box=bbox_from_points([start, end]),
            confidence=confidence,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "LINE",
            "source_entity_id": self.source_entity_id,
            "start": self.start, "end": self.end,
            "length": self.length, "angle_deg": self.angle_deg,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class ArcPrimitive:
    source_entity_id: str
    center: List[float]
    radius: float
    start_angle_deg: float
    end_angle_deg: float
    span_deg: float
    bounding_box: Optional[BoundingBox]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "ARC",
            "source_entity_id": self.source_entity_id,
            "center": self.center,
            "radius": self.radius,
            "start_angle_deg": self.start_angle_deg,
            "end_angle_deg": self.end_angle_deg,
            "span_deg": self.span_deg,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class CirclePrimitive:
    source_entity_id: str
    center: List[float]
    radius: float
    bounding_box: Optional[BoundingBox]
    confidence: float

    @classmethod
    def from_bbox(cls, source_id: str, bb: BoundingBox, confidence: float) -> "CirclePrimitive":
        cx = (bb.min_x + bb.max_x) / 2
        cy = (bb.min_y + bb.max_y) / 2
        radius = min(bb.width, bb.height) / 2  # inscribed-circle radius
        return cls(
            source_entity_id=source_id,
            center=[round(cx, 4), round(cy, 4)],
            radius=round(radius, 4),
            bounding_box=bb,
            confidence=confidence,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "CIRCLE",
            "source_entity_id": self.source_entity_id,
            "center": self.center,
            "radius": self.radius,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class PolygonPrimitive:
    source_entity_id: str
    points: List[List[float]]
    area: float
    is_closed: bool
    bounding_box: Optional[BoundingBox]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "POLYGON",
            "source_entity_id": self.source_entity_id,
            "point_count": len(self.points),
            "area": round(self.area, 4),
            "is_closed": self.is_closed,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class BlockPrimitive:
    source_entity_id: str
    position: List[float]
    bounding_box: Optional[BoundingBox]
    source_signature: str    # structural fingerprint from normalized source metadata
    payload_size: int
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "BLOCK",
            "source_entity_id": self.source_entity_id,
            "position": self.position,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "source_signature": self.source_signature,
            "payload_size": self.payload_size,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class HatchPrimitive:
    source_entity_id: str
    bounding_box: Optional[BoundingBox]
    line_count: int         # number of contributing lines detected in region
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "HATCH",
            "source_entity_id": self.source_entity_id,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "line_count": self.line_count,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class LeaderPrimitive:
    source_entity_id: str
    points: List[List[float]]
    text_content: Optional[str]
    bounding_box: Optional[BoundingBox]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primitive_type": "LEADER",
            "source_entity_id": self.source_entity_id,
            "point_count": len(self.points),
            "text_content": self.text_content,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
        }
