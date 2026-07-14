"""Per-record context snapshots for Phase 14 W2D state machine.

A ContextualRecord is an enriched version of a decoded W2D record dict
that includes the W2D state active at its offset in the stream.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .state import W2DState


@dataclass
class ContextualRecord:
    """Original decoded record + state context at that stream position."""
    record_index: int
    offset: int
    opcode: str
    payload_length: int
    payload_bytes: str     # hex
    semantic_type: str     # from w2d decoder: LINE / POLYLINE / TEXT / UNKNOWN …
    attribute_type: str    # from attributes module
    state: W2DState        # copy of state WHEN THIS RECORD WAS PROCESSED
    geometry: Optional[Dict[str, Any]]
    state_updates: Dict[str, Any]   # what this record contributed to state
    evidence: List[str]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "record_index": self.record_index,
            "offset": self.offset,
            "opcode": self.opcode,
            "payload_length": self.payload_length,
            "payload_bytes": self.payload_bytes,
            "type": self.semantic_type,
            "attribute_type": self.attribute_type,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "geometry": self.geometry,
            "context": self.state.to_context_dict(),
        }
        if self.state_updates:
            d["state_updates"] = self.state_updates
        return d


@dataclass
class ContextDocument:
    """A decoded W2D document enriched with per-record stream context."""
    file: str
    metadata: Dict[str, Any]
    records: List[ContextualRecord]
    initial_state: W2DState
    final_state: W2DState
    attribute_event_count: int
    geometry_record_count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "metadata": self.metadata,
            "record_count": len(self.records),
            "attribute_event_count": self.attribute_event_count,
            "geometry_record_count": self.geometry_record_count,
            "initial_state": self.initial_state.to_context_dict(),
            "final_state": self.final_state.to_context_dict(),
            "records": [r.to_dict() for r in self.records],
        }
