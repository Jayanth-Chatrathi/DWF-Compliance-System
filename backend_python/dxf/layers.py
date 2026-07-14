"""Layer models for normalized DXF ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(frozen=True)
class LayerDefinition:
    """Normalized layer definition."""

    name: str
    color: Optional[int] = None
    linetype: Optional[str] = None
    lineweight: Optional[int] = None
    is_off: bool = False
    is_frozen: bool = False


@dataclass
class LayerCatalog:
    """Container for DXF layer definitions."""

    layers: Dict[str, LayerDefinition] = field(default_factory=dict)

    def add(self, layer: LayerDefinition) -> None:
        self.layers[layer.name] = layer

    def get(self, name: str) -> Optional[LayerDefinition]:
        return self.layers.get(name)
