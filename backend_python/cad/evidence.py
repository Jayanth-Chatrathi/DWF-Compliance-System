"""Evidence record system for Phase 13.5.

Every classification decision stores a full audit trail that can be
consumed by the AI compliance layer later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class EvidenceRecord:
    entity_id: str
    predicted_type: str
    confidence: float
    evidence: List[str]
    rejected_candidates: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "predicted": self.predicted_type,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "rejected_candidates": self.rejected_candidates,
            "notes": self.notes,
        }

    def add_rejected(self, candidate_type: str, score: float, reason: str) -> None:
        self.rejected_candidates.append({
            "candidate": candidate_type,
            "score": round(score, 4),
            "rejection_reason": reason,
        })

    def add_note(self, note: str) -> None:
        self.notes.append(note)


@dataclass
class EvidenceStore:
    """Collects evidence records for an entire document pass."""
    records: List[EvidenceRecord] = field(default_factory=list)
    _index: Dict[str, EvidenceRecord] = field(default_factory=dict, repr=False)

    def add(self, record: EvidenceRecord) -> None:
        self.records.append(record)
        self._index[record.entity_id] = record

    def get(self, entity_id: str) -> Optional[EvidenceRecord]:
        return self._index.get(entity_id)

    def to_list(self) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self.records]

    def summary(self) -> Dict[str, Any]:
        from collections import Counter
        type_counts = Counter(r.predicted_type for r in self.records)
        conf_values = [r.confidence for r in self.records]
        avg_conf = sum(conf_values) / max(len(conf_values), 1)
        return {
            "total": len(self.records),
            "type_counts": dict(type_counts),
            "average_confidence": round(avg_conf, 4),
            "high_confidence_count": sum(1 for c in conf_values if c >= 0.70),
            "low_confidence_count": sum(1 for c in conf_values if c < 0.40),
        }
