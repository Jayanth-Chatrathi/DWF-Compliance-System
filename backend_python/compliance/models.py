"""Data models for Phase 19 compliance evaluation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List


@dataclass
class RuleDefinition:
    id: str
    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RuleEvaluation:
    rule_id: str
    rule_name: str
    status: str
    entity: str
    page_id: str | None
    evidence: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    provenance: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["confidence"] = round(float(self.confidence), 4)
        return payload


@dataclass
class ComplianceReport:
    source_knowledge_model: str
    generated_at: str
    summary: Dict[str, int]
    evaluations: List[RuleEvaluation] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_knowledge_model": self.source_knowledge_model,
            "generated_at": self.generated_at,
            "summary": dict(self.summary),
            "evaluations": [e.to_dict() for e in self.evaluations],
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
