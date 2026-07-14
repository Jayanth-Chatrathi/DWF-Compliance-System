"""W2D decoder state for Phase 14 context/state-machine pass.

All fields are Optional — state is only populated when evidence exists.
State transitions are recorded, not guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class W2DState:
    """Running decoder state maintained while replaying a W2D record stream."""

    # Current drawing attributes (None = not yet seen in stream)
    layer: Optional[str] = None
    color: Optional[str] = None         # e.g. "#RRGGBB" or index string
    line_style: Optional[str] = None    # e.g. "CONTINUOUS", "DASHED"
    line_weight: Optional[float] = None # drawing units
    fill_color: Optional[str] = None
    transform: Optional[List[float]] = None  # 4×4 matrix as 16 floats
    visibility: Optional[bool] = None

    # Source file context (extracted from W2D text header)
    units: Optional[str] = None
    source_application: Optional[str] = None
    source_filename: Optional[str] = None

    # How we arrived at each value
    evidence: Dict[str, str] = field(default_factory=dict)

    def copy(self) -> "W2DState":
        return W2DState(
            layer=self.layer,
            color=self.color,
            line_style=self.line_style,
            line_weight=self.line_weight,
            fill_color=self.fill_color,
            transform=list(self.transform) if self.transform else None,
            visibility=self.visibility,
            units=self.units,
            source_application=self.source_application,
            source_filename=self.source_filename,
            evidence=dict(self.evidence),
        )

    def apply_update(self, updates: Dict[str, Any], evidence_tag: str) -> None:
        """Apply a dict of field updates and record how each one was derived."""
        for key, value in updates.items():
            if hasattr(self, key) and value is not None:
                setattr(self, key, value)
                self.evidence[key] = evidence_tag

    def to_context_dict(self) -> Dict[str, Any]:
        return {
            "layer": self.layer,
            "color": self.color,
            "line_style": self.line_style,
            "line_weight": self.line_weight,
            "fill_color": self.fill_color,
            "transform": self.transform,
            "visibility": self.visibility,
            "units": self.units,
            "source_application": self.source_application,
            "source_filename": self.source_filename,
            "state_evidence": dict(self.evidence),
        }
