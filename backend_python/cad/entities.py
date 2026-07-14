"""Engineering CAD entity dataclasses for Phase 13.

These are high-level objects assembled from classified primitives.
They carry all evidence that justified the classification.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import BoundingBox, CADEntity, CADEntityType


@dataclass
class Wall:
    entity_id: str
    start: List[float]
    end: List[float]
    length: float
    thickness: Optional[float]       # None when unknown
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]       # entity_ids of contributing primitives
    layer: Optional[str]

    @classmethod
    def from_cad_entity(cls, entity: CADEntity, thickness: Optional[float] = None) -> "Wall":
        geo = entity.geometry or {}
        start = geo.get("start", [0.0, 0.0])
        end = geo.get("end", [0.0, 0.0])
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = round((dx ** 2 + dy ** 2) ** 0.5, 4)
        return cls(
            entity_id=entity.entity_id,
            start=start,
            end=end,
            length=length,
            thickness=thickness,
            bounding_box=entity.bounding_box,
            confidence=entity.confidence,
            evidence=list(entity.evidence),
            source_entities=[entity.entity_id],
            layer=entity.layer,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "WALL",
            "start": self.start,
            "end": self.end,
            "length": self.length,
            "thickness": self.thickness,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


@dataclass
class Door:
    entity_id: str
    position: List[float]
    width: Optional[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "DOOR",
            "position": self.position,
            "width": self.width,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


@dataclass
class Window:
    entity_id: str
    position: List[float]
    width: Optional[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "WINDOW",
            "position": self.position,
            "width": self.width,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


@dataclass
class Room:
    entity_id: str
    boundary_points: List[List[float]]
    area: Optional[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    label: Optional[str]             # from adjacent TEXT entity
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "ROOM",
            "boundary_points": self.boundary_points,
            "area": round(self.area, 4) if self.area else None,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "label": self.label,
            "layer": self.layer,
        }


@dataclass
class Dimension:
    entity_id: str
    text_content: Optional[str]
    position: List[float]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "DIMENSION",
            "text_content": self.text_content,
            "position": self.position,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


@dataclass
class Symbol:
    entity_id: str
    position: List[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "SYMBOL",
            "position": self.position,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


@dataclass
class TextLabel:
    entity_id: str
    text_content: str
    position: List[float]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "type": "TEXT",
            "text_content": self.text_content,
            "position": self.position,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "source_entities": self.source_entities,
            "layer": self.layer,
        }


# ── Phase 13.5 entity types ───────────────────────────────────────────────────

@dataclass
class Arc:
    entity_id: str
    center: List[float]
    radius: Optional[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "ARC",
            "center": self.center, "radius": self.radius,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "source_entities": self.source_entities, "layer": self.layer,
        }


@dataclass
class Circle:
    entity_id: str
    center: List[float]
    radius: Optional[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "CIRCLE",
            "center": self.center, "radius": self.radius,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "source_entities": self.source_entities, "layer": self.layer,
        }


@dataclass
class Block:
    entity_id: str
    position: List[float]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "BLOCK",
            "position": self.position,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "source_entities": self.source_entities, "layer": self.layer,
        }


@dataclass
class Hatch:
    entity_id: str
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "HATCH",
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "source_entities": self.source_entities, "layer": self.layer,
        }


@dataclass
class Leader:
    entity_id: str
    points: List[List[float]]
    text_content: Optional[str]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    source_entities: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "LEADER",
            "points": self.points, "text_content": self.text_content,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "source_entities": self.source_entities, "layer": self.layer,
        }


@dataclass
class Group:
    entity_id: str
    member_entity_ids: List[str]
    bounding_box: Optional[BoundingBox]
    confidence: float
    evidence: List[str]
    layer: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id, "type": "GROUP",
            "member_count": len(self.member_entity_ids),
            "member_entity_ids": self.member_entity_ids,
            "bounding_box": self.bounding_box.to_dict() if self.bounding_box else None,
            "confidence": round(self.confidence, 4), "evidence": self.evidence,
            "layer": self.layer,
        }
