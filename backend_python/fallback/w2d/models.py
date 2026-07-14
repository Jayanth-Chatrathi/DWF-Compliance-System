"""Data models for heuristic W2D semantic decoding."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


class GeometryPrimitiveType(str, Enum):
    LINE = "LINE"
    POLYLINE = "POLYLINE"
    TEXT = "TEXT"
    UNKNOWN = "UNKNOWN"


@dataclass
class GeometryPrimitive:
    type: GeometryPrimitiveType = GeometryPrimitiveType.UNKNOWN
    coordinates: List[List[float]] = field(default_factory=list)
    attributes: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type.value,
            "coordinates": self.coordinates,
            "attributes": self.attributes,
        }


@dataclass
class W2DRecord:
    offset: int
    opcode: str
    payload_length: int
    payload_bytes: bytes
    record_type: str = "UNKNOWN"
    attributes: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "offset": self.offset,
            "opcode": self.opcode,
            "length": self.payload_length,
            "payload_length": self.payload_length,
            "payload_bytes": self.payload_bytes.hex(),
            "type": self.record_type,
            "attributes": self.attributes,
        }


@dataclass
class W2DDocument:
    metadata: Dict[str, Any] = field(default_factory=dict)
    records: List[W2DRecord] = field(default_factory=list)
    geometry_primitives: List[GeometryPrimitive] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.metadata.get("file"),
            "metadata": self.metadata,
            "records": [record.to_dict() for record in self.records],
            "geometry_primitives": [primitive.to_dict() for primitive in self.geometry_primitives],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")