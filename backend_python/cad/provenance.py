"""Provenance tracking for CAD entities.

Maintains complete chain-of-custody for every entity through the pipeline:
- Source entity references (for example DXF handles)
- Confidence scores at each stage (normalization, semantic, classifier, context)
- Evidence at each classification point

Enables traceability from final engineering objects back to normalized source entities.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class ProvAnnExecution:
    """Represents one processing step in the pipeline."""
    stage: str  # "normalization", "semantic", "classifier", "context", "correlator", "relationship"
    timestamp: Optional[str] = None  # ISO 8601
    confidence: float = 0.0  # [0.0, 1.0]
    evidence: List[str] = field(default_factory=list)
    parameters: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EntityProvenance:
    """Complete provenance record for a single CAD entity."""
    entity_id: str
    source_refs: List[str] = field(default_factory=list)
    
    # Confidence at each pipeline stage
    normalization_confidence: float = 0.0
    semantic_confidence: float = 0.0
    classifier_confidence: float = 0.0
    context_confidence: float = 0.0
    correlator_confidence: float = 0.0
    
    # Evidence trail
    pipeline_executions: List[ProvAnnExecution] = field(default_factory=list)
    
    # Overall quality metric
    cumulative_confidence: float = 0.0
    quality_rating: str = "unknown"  # "high", "medium", "low", "unknown"
    
    def add_execution(self, execution: ProvAnnExecution) -> None:
        """Record a processing step."""
        self.pipeline_executions.append(execution)
        # Update stage-specific confidence
        if execution.stage in {"normalization", "decoder"}:
            self.normalization_confidence = execution.confidence
        elif execution.stage == "semantic":
            self.semantic_confidence = execution.confidence
        elif execution.stage == "classifier":
            self.classifier_confidence = execution.confidence
        elif execution.stage == "context":
            self.context_confidence = execution.confidence
        elif execution.stage == "correlator":
            self.correlator_confidence = execution.confidence
    
    def compute_cumulative_confidence(self) -> float:
        """Compute overall confidence as geometric mean of stage confidences."""
        confidences = [
            self.normalization_confidence,
            self.semantic_confidence,
            self.classifier_confidence,
            self.context_confidence,
        ]
        # Filter out 0.0 values (stages not run)
        active = [c for c in confidences if c > 0.0]
        if not active:
            self.cumulative_confidence = 0.0
            return 0.0
        
        # Geometric mean
        import math
        product = 1.0
        for c in active:
            product *= c
        result = product ** (1.0 / len(active))
        self.cumulative_confidence = result
        
        # Rate quality
        if result >= 0.85:
            self.quality_rating = "high"
        elif result >= 0.65:
            self.quality_rating = "medium"
        elif result > 0.0:
            self.quality_rating = "low"
        else:
            self.quality_rating = "unknown"
        
        return result
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to JSON-serializable dict."""
        return {
            "entity_id": self.entity_id,
            "source_refs": self.source_refs,
            "normalization_confidence": self.normalization_confidence,
            "semantic_confidence": self.semantic_confidence,
            "classifier_confidence": self.classifier_confidence,
            "context_confidence": self.context_confidence,
            "correlator_confidence": self.correlator_confidence,
            "pipeline_executions": [asdict(e) for e in self.pipeline_executions],
            "cumulative_confidence": self.cumulative_confidence,
            "quality_rating": self.quality_rating,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> EntityProvenance:
        """Reconstruct from dict."""
        prov = cls(
            entity_id=data["entity_id"],
            source_refs=[str(r) for r in data.get("source_refs", data.get("source_records", []))],
            normalization_confidence=data.get("normalization_confidence", data.get("decoder_confidence", 0.0)),
            semantic_confidence=data.get("semantic_confidence", 0.0),
            classifier_confidence=data.get("classifier_confidence", 0.0),
            context_confidence=data.get("context_confidence", 0.0),
            correlator_confidence=data.get("correlator_confidence", 0.0),
            cumulative_confidence=data.get("cumulative_confidence", 0.0),
            quality_rating=data.get("quality_rating", "unknown"),
        )
        # Restore executions
        for exec_dict in data.get("pipeline_executions", []):
            prov.pipeline_executions.append(ProvAnnExecution(
                stage=exec_dict["stage"],
                timestamp=exec_dict.get("timestamp"),
                confidence=exec_dict.get("confidence", 0.0),
                evidence=exec_dict.get("evidence", []),
                parameters=exec_dict.get("parameters", {}),
            ))
        return prov

    @property
    def source_records(self) -> List[str]:
        """Backward-compatible alias retained for older relationship modules/tests."""
        return self.source_refs

    @property
    def decoder_confidence(self) -> float:
        """Backward-compatible alias retained for older relationship modules/tests."""
        return self.normalization_confidence


@dataclass
class ProvAnnStore:
    """Repository of provenance records for an entire document."""
    document_name: str
    records: Dict[str, EntityProvenance] = field(default_factory=dict)
    
    def add_entity(self, prov: EntityProvenance) -> None:
        """Register an entity's provenance."""
        self.records[prov.entity_id] = prov
    
    def get_entity(self, entity_id: str) -> Optional[EntityProvenance]:
        """Retrieve provenance for an entity."""
        return self.records.get(entity_id)
    
    def compute_all_cumulative(self) -> None:
        """Compute cumulative confidence for all entities."""
        for prov in self.records.values():
            prov.compute_cumulative_confidence()
    
    def summary(self) -> Dict[str, Any]:
        """Generate summary statistics."""
        self.compute_all_cumulative()
        
        if not self.records:
            return {
                "document": self.document_name,
                "total_entities": 0,
                "high_quality": 0,
                "medium_quality": 0,
                "low_quality": 0,
                "unknown_quality": 0,
                "average_cumulative_confidence": 0.0,
            }
        
        ratings = {}
        for prov in self.records.values():
            rating = prov.quality_rating
            ratings[rating] = ratings.get(rating, 0) + 1
        
        return {
            "document": self.document_name,
            "total_entities": len(self.records),
            "high_quality": ratings.get("high", 0),
            "medium_quality": ratings.get("medium", 0),
            "low_quality": ratings.get("low", 0),
            "unknown_quality": ratings.get("unknown", 0),
            "average_cumulative_confidence": sum(
                p.cumulative_confidence for p in self.records.values()
            ) / len(self.records) if self.records else 0.0,
        }
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to JSON-serializable dict."""
        return {
            "document": self.document_name,
            "records": [p.to_dict() for p in self.records.values()],
        }
