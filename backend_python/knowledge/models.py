"""Knowledge model dataclasses for Phase 18."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass
class KnowledgeElement:
    id: str
    name: str | None = None
    provenance: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class KnowledgeRoom(KnowledgeElement):
    area: float = 0.0
    centroid: List[float] = field(default_factory=list)
    wall_ids: List[str] = field(default_factory=list)
    door_ids: List[str] = field(default_factory=list)
    window_ids: List[str] = field(default_factory=list)
    annotation_ids: List[str] = field(default_factory=list)
    dimension_ids: List[str] = field(default_factory=list)
    dimension_texts: List[str] = field(default_factory=list)
    # VLM-derived label and confidence (None when VLM stage was not run or
    # no match was found).  These annotate the room but never alter its
    # geometry, area, or dimension values — those remain CAD-authoritative.
    vlm_label: str | None = None
    vlm_label_confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "area": self.area,
            "centroid": self.centroid,
            "wall_ids": self.wall_ids,
            "door_ids": self.door_ids,
            "window_ids": self.window_ids,
            "annotation_ids": self.annotation_ids,
            "dimension_ids": self.dimension_ids,
            "dimension_texts": self.dimension_texts,
            "vlm_label": self.vlm_label,
            "vlm_label_confidence": round(self.vlm_label_confidence, 4),
            "provenance": self.provenance,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
        }


@dataclass
class KnowledgePage(KnowledgeElement):
    rooms: List[KnowledgeRoom] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "rooms": [r.to_dict() for r in self.rooms],
            "provenance": self.provenance,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
        }


@dataclass
class BuildingKnowledgeModel:
    building: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {"building": self.building}
