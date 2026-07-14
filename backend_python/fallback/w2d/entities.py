"""CAD entity models for Phase 12 semantic W2D mapping.

All confidence values are derived from corpus evidence.
No opcode meanings are hardcoded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Union


class EntityType(str, Enum):
    LINE = "LINE"
    POLYLINE = "POLYLINE"
    TEXT = "TEXT"
    POINT = "POINT"
    UNKNOWN = "UNKNOWN"


# ── geometry shapes ───────────────────────────────────────────────────────────

@dataclass
class LineGeometry:
    start: List[float]
    end: List[float]

    def to_dict(self) -> Dict[str, Any]:
        return {"start": self.start, "end": self.end}


@dataclass
class PolylineGeometry:
    points: List[List[float]]

    def to_dict(self) -> Dict[str, Any]:
        return {"points": self.points}


@dataclass
class PointGeometry:
    position: List[float]

    def to_dict(self) -> Dict[str, Any]:
        return {"position": self.position}


@dataclass
class TextGeometry:
    position: List[float]
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {"position": self.position, "text": self.text}


AnyGeometry = Union[LineGeometry, PolylineGeometry, PointGeometry, TextGeometry]


# ── per-record semantic result ────────────────────────────────────────────────

@dataclass
class CADEntity:
    record_index: int
    offset: int
    opcode: str
    type: EntityType
    confidence: float               # 0.0 – 1.0
    evidence: List[str]             # factual structural observations
    geometry: Optional[AnyGeometry]
    payload_length: int
    raw_payload_prefix: str         # first 8 bytes hex

    def to_dict(self) -> Dict[str, Any]:
        return {
            "record_index": self.record_index,
            "offset": self.offset,
            "opcode": self.opcode,
            "type": self.type.value,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "geometry": self.geometry.to_dict() if self.geometry is not None else None,
            "payload_length": self.payload_length,
            "raw_payload_prefix": self.raw_payload_prefix,
        }


# ── document-level semantic output ───────────────────────────────────────────

@dataclass
class SemanticDocument:
    file: str
    source_path: str
    entity_count: int
    type_counts: Dict[str, int]
    average_confidence: float
    entities: List[CADEntity] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "source_path": self.source_path,
            "entity_count": self.entity_count,
            "type_counts": self.type_counts,
            "average_confidence": round(self.average_confidence, 4),
            "entities": [e.to_dict() for e in self.entities],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")
