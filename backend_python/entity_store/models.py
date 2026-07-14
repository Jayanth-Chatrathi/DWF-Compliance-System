"""Entity store data models for Phase 16."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict


@dataclass
class EntityRecord:
    entity_id: str
    original_id: str
    entity_type: str
    geometry: Dict[str, Any] = field(default_factory=dict)
    properties: Dict[str, Any] = field(default_factory=dict)
    layer: str | None = None
    page: str | None = None
    dxf_handle: str | None = None
    provenance: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
