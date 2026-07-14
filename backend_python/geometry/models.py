"""Normalized geometry models for Phase 15C."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass
class NormalizedGeometryEntity:
    id: str
    primitive_type: str
    geometry: Dict[str, Any] = field(default_factory=dict)
    properties: Dict[str, Any] = field(default_factory=dict)
    relationships: Dict[str, List[str]] = field(default_factory=dict)
    source: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class NormalizedPageGeometry:
    page_id: str
    page_name: str | None
    bounding_box: Dict[str, float] | None
    entities: List[NormalizedGeometryEntity] = field(default_factory=list)
    entity_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_id": self.page_id,
            "page_name": self.page_name,
            "bounding_box": self.bounding_box,
            "entities": [e.to_dict() for e in self.entities],
            "entity_counts": dict(self.entity_counts),
        }
