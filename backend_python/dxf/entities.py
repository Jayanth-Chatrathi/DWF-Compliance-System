"""Normalized entities produced by DXF parser adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class NormalizedEntityType(str, Enum):
    LINE = "LINE"
    LWPOLYLINE = "LWPOLYLINE"
    POLYLINE = "POLYLINE"
    CIRCLE = "CIRCLE"
    ARC = "ARC"
    ELLIPSE = "ELLIPSE"
    SPLINE = "SPLINE"
    TEXT = "TEXT"
    MTEXT = "MTEXT"
    DIMENSION = "DIMENSION"
    BLOCK = "BLOCK"
    INSERT = "INSERT"
    LEADER = "LEADER"
    MLEADER = "MLEADER"
    SOLID = "SOLID"
    TRACE = "TRACE"
    IMAGE = "IMAGE"
    HATCH = "HATCH"
    UNKNOWN = "UNKNOWN"


@dataclass
class NormalizedEntity:
    """Entity contract consumed by pipeline and CAD model builder."""

    entity_id: str
    entity_type: NormalizedEntityType
    layer: str
    geometry: Dict[str, Any] = field(default_factory=dict)
    properties: Dict[str, Any] = field(default_factory=dict)
    source: Dict[str, Any] = field(default_factory=dict)
    text_content: Optional[str] = None
    source_handle: Optional[str] = None
    evidence: List[str] = field(default_factory=list)

    @property
    def attributes(self) -> Dict[str, Any]:
        """Backward-compatible alias used by earlier architecture tests/code."""
        return self.properties

