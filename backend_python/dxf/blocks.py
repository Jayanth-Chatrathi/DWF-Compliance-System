"""Block definition/reference models for DXF normalization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .entities import NormalizedEntity
from .geometry import Point2D


@dataclass(frozen=True)
class BlockReference:
    name: str
    insertion_point: Point2D
    rotation_deg: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    layer: Optional[str] = None


@dataclass
class BlockDefinition:
    name: str
    base_point: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    entities: List[NormalizedEntity] = field(default_factory=list)


@dataclass
class BlockCatalog:
    definitions: Dict[str, BlockDefinition] = field(default_factory=dict)

    def add(self, block: BlockDefinition) -> None:
        self.definitions[block.name] = block

    def get(self, name: str) -> Optional[BlockDefinition]:
        return self.definitions.get(name)
