"""Trace engine for complete provenance chains.

Enables tracing engineering objects back to normalized source entities.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class TraceStep:
    """One step in a provenance trace chain."""
    level: str  # "engineering", "entity", "geometry", "semantic", "source"
    item_id: str
    item_type: str
    description: str
    confidence: float = 1.0
    evidence: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": self.level,
            "item_id": self.item_id,
            "item_type": self.item_type,
            "description": self.description,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "details": self.details,
        }


@dataclass
class ProvenanceChain:
    """Complete trace from engineering object to source reference."""
    root_id: str
    root_type: str  # e.g., "Room", "Door", "Wall"
    chain: List[TraceStep] = field(default_factory=list)
    total_confidence: float = 1.0
    
    def add_step(self, step: TraceStep) -> None:
        """Append a step to the chain."""
        self.chain.append(step)
    
    def compute_confidence(self) -> None:
        """Compute cumulative confidence as geometric mean of all steps."""
        if not self.chain:
            self.total_confidence = 0.0
            return
        
        confidences = [s.confidence for s in self.chain if s.confidence > 0]
        if not confidences:
            self.total_confidence = 0.0
            return
        
        # Geometric mean
        product = 1.0
        for conf in confidences:
            product *= conf
        self.total_confidence = product ** (1.0 / len(confidences))
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_id": self.root_id,
            "root_type": self.root_type,
            "total_confidence": self.total_confidence,
            "chain": [step.to_dict() for step in self.chain],
        }
    
    def __repr__(self) -> str:
        path = " → ".join(f"{s.item_type}" for s in self.chain)
        return f"ProvenanceChain({self.root_type} @ {self.total_confidence:.2f}): {path}"


class TraceEngine:
    """Traces engineering objects back to source data."""

    @staticmethod
    def _source_refs_from_entity(entity: Dict[str, Any]) -> List[str]:
        prov = entity.get("provenance", {})
        refs = prov.get("source_refs") or prov.get("source_records") or []
        refs = [str(r) for r in refs]

        if not refs:
            src_ref = entity.get("source_entity_ref")
            if src_ref:
                refs = [str(src_ref)]
        return refs
    
    @staticmethod
    def trace_entity_to_source(
        entity: Dict[str, Any],
        semantic_records: Dict[str, Dict[str, Any]] = None,
        source_records: Dict[str, Dict[str, Any]] = None,
    ) -> ProvenanceChain:
        """Build complete trace for a CAD entity.
        
        Args:
            entity: CAD entity dict
            semantic_records: Map of source_ref -> semantic record
            source_records: Map of source_ref -> source metadata
        
        Returns:
            ProvenanceChain from entity back to source reference(s)
        """
        
        semantic_records = semantic_records or {}
        source_records = source_records or {}
        
        entity_id = entity.get("entity_id", "unknown")
        entity_type = entity.get("cad_type", entity.get("primitive_type", "UNKNOWN"))
        
        chain = ProvenanceChain(
            root_id=entity_id,
            root_type=entity_type,
        )
        
        # Start with the entity itself
        chain.add_step(TraceStep(
            level="entity",
            item_id=entity_id,
            item_type=entity_type,
            description=f"{entity_type} entity",
            confidence=entity.get("confidence", 0.5),
            evidence=entity.get("evidence", []),
        ))
        
        refs = TraceEngine._source_refs_from_entity(entity)
        if not refs:
            return chain
        
        for source_ref in sorted(refs)[:1]:
            sem_rec = semantic_records.get(source_ref)
            if sem_rec:
                chain.add_step(TraceStep(
                    level="semantic",
                    item_id=source_ref,
                    item_type=sem_rec.get("type", "UNKNOWN"),
                    description=f"Semantic record {source_ref}",
                    confidence=sem_rec.get("confidence", 0.5),
                    evidence=sem_rec.get("evidence", []),
                    details={"source": sem_rec.get("source", {})},
                ))
            
            src_rec = source_records.get(source_ref)
            if src_rec:
                chain.add_step(TraceStep(
                    level="source",
                    item_id=source_ref,
                    item_type=src_rec.get("type", "DXF_ENTITY"),
                    description=f"Source entity {source_ref}",
                    confidence=src_rec.get("confidence", 0.95),
                    evidence=src_rec.get("evidence", ["from_normalized_source"]),
                ))
        
        # Compute chain confidence
        if len(chain.chain) > 1:
            conf = 1.0
            for step in chain.chain:
                conf *= step.confidence
            chain.total_confidence = conf ** (1.0 / len(chain.chain))  # Geometric mean
        
        return chain
    
    @staticmethod
    def trace_engineering_object(
        obj_id: str,
        obj_type: str,
        constituent_entities: List[Dict[str, Any]],
        relationships: List[Dict[str, Any]] = None,
        semantic_records: Dict[str, Dict[str, Any]] = None,
        source_records: Dict[str, Dict[str, Any]] = None,
    ) -> ProvenanceChain:
        """Trace an engineering object (Room, Building, etc.) to source.
        
        Builds trace starting from highest-level object down to source entities.
        """
        
        semantic_records = semantic_records or {}
        source_records = source_records or {}
        relationships = relationships or []
        
        chain = ProvenanceChain(
            root_id=obj_id,
            root_type=obj_type,
        )
        
        # Engineering object level
        chain.add_step(TraceStep(
            level="engineering",
            item_id=obj_id,
            item_type=obj_type,
            description=f"{obj_type} object {obj_id}",
            confidence=0.9,  # Typical confidence for inferred object
        ))
        
        # Constituent entities
        total_entity_confidence = 0.0
        entity_count = len(constituent_entities)
        
        for entity in constituent_entities[:3]:  # Trace first 3 (limit verbosity)
            ent_id = entity.get("entity_id", "?")
            ent_type = entity.get("cad_type", "?")
            ent_conf = entity.get("confidence", 0.5)
            total_entity_confidence += ent_conf
            
            chain.add_step(TraceStep(
                level="entity",
                item_id=ent_id,
                item_type=ent_type,
                description=f"{ent_type} entity {ent_id}",
                confidence=ent_conf,
                evidence=entity.get("evidence", []),
            ))
        
        # Trace to semantic/source records (from first entity's provenance)
        if constituent_entities:
            first_ent = constituent_entities[0]
            src_refs = TraceEngine._source_refs_from_entity(first_ent)
            
            for source_ref in sorted(src_refs)[:1]:
                sem_rec = semantic_records.get(source_ref)
                if sem_rec:
                    chain.add_step(TraceStep(
                        level="semantic",
                        item_id=source_ref,
                        item_type=sem_rec.get("type", "UNKNOWN"),
                        description=f"Semantic record {source_ref}",
                        confidence=sem_rec.get("confidence", 0.5),
                        details={"source": sem_rec.get("source", {})},
                    ))
                
                src_rec = source_records.get(source_ref)
                if src_rec:
                    chain.add_step(TraceStep(
                        level="source",
                        item_id=source_ref,
                        item_type=src_rec.get("type", "DXF_ENTITY"),
                        description=f"Source entity {source_ref}",
                        confidence=src_rec.get("confidence", 0.95),
                    ))
        
        # Compute cumulative confidence
        if chain.chain:
            conf = 1.0
            for step in chain.chain:
                conf *= step.confidence
            chain.total_confidence = conf ** (1.0 / len(chain.chain))
        
        return chain
    
    @staticmethod
    def batch_trace(
        objects: List[Dict[str, Any]],
        semantic_records: Dict[str, Dict[str, Any]] = None,
        source_records: Dict[str, Dict[str, Any]] = None,
    ) -> Dict[str, ProvenanceChain]:
        """Trace multiple objects efficiently."""
        
        traces = {}
        
        for obj in objects:
            obj_id = obj.get("entity_id", obj.get("id", "unknown"))
            obj_type = obj.get("cad_type", obj.get("type", "UNKNOWN"))
            
            # Determine tracing method
            if "constituent_entities" in obj:
                # Engineering object
                trace = TraceEngine.trace_engineering_object(
                    obj_id=obj_id,
                    obj_type=obj_type,
                    constituent_entities=obj.get("constituent_entities", []),
                    relationships=obj.get("relationships", []),
                    semantic_records=semantic_records,
                    source_records=source_records,
                )
            else:
                # CAD entity
                trace = TraceEngine.trace_entity_to_source(
                    obj,
                    semantic_records=semantic_records,
                    source_records=source_records,
                )
            
            traces[obj_id] = trace
        
        return traces
