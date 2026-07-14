"""CLI: Phase 15 — Building Relationship Engine.

Implements entity correlation, provenance tracking, and relationship detection.

Usage:
    python build_relationships.py cad_model_enriched.json [-o output_folder]

Generates:
    building_graph.json          — Hierarchical building structure with relationships
    entity_provenance.json       — Complete provenance for every entity
    relationship_report.json     — All detected relationships with evidence
    trace_report.json            — Sample provenance traces
    relationship_metrics.json    — Graph statistics
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cad.provenance import EntityProvenance, ProvAnnStore, ProvAnnExecution
from cad.matcher import Matcher
from cad.correlator import EntityCorrelator, CorrelatedType
from cad.relationships import RelationshipBuilder, Relationship, RelationshipType
from cad.trace import TraceEngine, ProvenanceChain


class RelationshipEngine:
    """Main orchestrator for Phase 15 processing."""
    
    def __init__(self):
        self.cad_model = {}
        self.relationships = []
        self.provenance_stores = {}  # Per-document
        self.traces = {}
    
    def load_cad_model(self, filepath: str) -> None:
        """Load enriched CAD model."""
        with open(filepath) as f:
            self.cad_model = json.load(f)
    
    def build_provenance(self) -> None:
        """Build provenance records for all entities."""
        
        documents = self.cad_model.get("documents", [])
        
        for doc in documents:
            doc_name = doc.get("source_file", "unknown")
            store = ProvAnnStore(document_name=doc_name)
            
            # Build provenance for each entity type
            for entity_type in [
                "walls", "doors", "windows", "rooms", "symbols",
                "text_labels", "arcs", "circles", "blocks", "hatches",
                "leaders", "unknown_entities"
            ]:
                entities = doc.get(entity_type, [])
                
                for entity in entities:
                    entity_id = entity.get("entity_id", "?")
                    
                    # Extract existing confidence values
                    prov_dict = entity.get("provenance", {})
                    
                    prov = EntityProvenance(
                        entity_id=entity_id,
                        source_refs=[str(r) for r in prov_dict.get("source_refs", prov_dict.get("source_records", []))],
                        normalization_confidence=prov_dict.get(
                            "normalization_confidence", prov_dict.get("decoder_confidence", 0.0)
                        ),
                        semantic_confidence=prov_dict.get("semantic_confidence", 0.0),
                        classifier_confidence=prov_dict.get("classifier_confidence", 0.0),
                        context_confidence=prov_dict.get("context_confidence", 0.0),
                    )
                    
                    # Add execution record for Phase 15 (correlator)
                    correlator_conf = entity.get("confidence", 0.5)
                    prov.add_execution(ProvAnnExecution(
                        stage="correlator",
                        confidence=correlator_conf,
                        evidence=entity.get("evidence", []),
                    ))
                    
                    prov.compute_cumulative_confidence()
                    store.add_entity(prov)
            
            self.provenance_stores[doc_name] = store
    
    def detect_relationships(self) -> None:
        """Detect engineering relationships."""
        
        documents = self.cad_model.get("documents", [])
        
        for doc in documents:
            walls = doc.get("walls", [])
            doors = doc.get("doors", [])
            windows = doc.get("windows", [])
            rooms = doc.get("rooms", [])
            text_labels = doc.get("text_labels", [])
            
            # Detect all relationship types
            self.relationships.extend(
                RelationshipBuilder.detect_wall_room_relationships(walls, rooms)
            )
            self.relationships.extend(
                RelationshipBuilder.detect_door_wall_relationships(doors, walls)
            )
            self.relationships.extend(
                RelationshipBuilder.detect_window_wall_relationships(windows, walls)
            )
            self.relationships.extend(
                RelationshipBuilder.detect_wall_wall_relationships(walls)
            )
            self.relationships.extend(
                RelationshipBuilder.detect_label_relationships(text_labels, rooms)
            )
    
    def build_traces(self) -> None:
        """Build provenance chains for sample entities."""
        
        # Trace first 10 entities of each type
        documents = self.cad_model.get("documents", [])
        
        for doc in documents:
            for entity_type in ["walls", "doors", "windows", "rooms"]:
                entities = doc.get(entity_type, [])[:10]
                
                for entity in entities:
                    entity_id = entity.get("entity_id", "?")
                    trace = TraceEngine.trace_entity_to_source(entity)
                    self.traces[entity_id] = trace
    
    def generate_building_graph(self) -> Dict[str, Any]:
        """Generate hierarchical building graph."""
        
        graph = {
            "nodes": [],
            "edges": [],
            "hierarchy": {},
        }
        
        # Add entities as nodes
        node_ids = set()
        documents = self.cad_model.get("documents", [])
        
        for doc in documents:
            for entity_type in [
                "walls", "doors", "windows", "rooms", "symbols",
                "text_labels", "arcs", "circles", "blocks", "hatches",
                "leaders", "unknown_entities"
            ]:
                entities = doc.get(entity_type, [])
                
                for entity in entities:
                    entity_id = entity.get("entity_id", "?")
                    if entity_id in node_ids:
                        continue
                    node_ids.add(entity_id)
                    
                    prov = self.provenance_stores.get(doc.get("source_file", ""), {}).records.get(entity_id)
                    
                    graph["nodes"].append({
                        "id": entity_id,
                        "type": entity_type.rstrip('s'),
                        "entity_type": entity.get("cad_type", "UNKNOWN"),
                        "confidence": entity.get("confidence", 0.0),
                        "provenance_confidence": prov.cumulative_confidence if prov else 0.0,
                        "quality": prov.quality_rating if prov else "unknown",
                    })
        
        # Add relationships as edges
        for rel in self.relationships:
            graph["edges"].append({
                "from": rel.from_entity,
                "to": rel.to_entity,
                "relationship": rel.relationship_type.value,
                "confidence": rel.confidence,
                "evidence": rel.evidence,
            })
        
        # Build hierarchy (rooms → walls → entities)
        graph["hierarchy"] = self._build_hierarchy()
        
        return graph
    
    def _build_hierarchy(self) -> Dict[str, Any]:
        """Build hierarchical structure."""
        
        hierarchy = {
            "buildings": [],
            "floors": [],
            "rooms": [],
        }
        
        # Group entities by room (from relationships)
        room_members = {}
        
        for rel in self.relationships:
            if rel.relationship_type in [
                RelationshipType.BOUNDS,
                RelationshipType.CONTAINS,
                RelationshipType.BELONGS_TO,
            ]:
                if rel.to_entity not in room_members:
                    room_members[rel.to_entity] = []
                room_members[rel.to_entity].append(rel.from_entity)
        
        # Build room entries
        for room_id, member_ids in room_members.items():
            hierarchy["rooms"].append({
                "room_id": room_id,
                "members": member_ids,
                "member_count": len(member_ids),
            })
        
        return hierarchy
    
    def generate_metrics(self) -> Dict[str, Any]:
        """Generate relationship metrics."""
        
        # Count entities by type
        type_counts = {}
        documents = self.cad_model.get("documents", [])
        
        for doc in documents:
            for entity_type in [
                "walls", "doors", "windows", "rooms", "symbols",
                "text_labels", "arcs", "circles", "blocks", "hatches",
                "leaders", "unknown_entities"
            ]:
                count = len(doc.get(entity_type, []))
                type_counts[entity_type] = type_counts.get(entity_type, 0) + count
        
        # Count relationships by type
        rel_counts = {}
        for rel in self.relationships:
            rel_type = rel.relationship_type.value
            rel_counts[rel_type] = rel_counts.get(rel_type, 0) + 1
        
        # Compute graph stats
        connected_entities = set()
        for rel in self.relationships:
            connected_entities.add(rel.from_entity)
            connected_entities.add(rel.to_entity)
        
        total_entities = sum(type_counts.values())
        
        # Compute confidence distribution
        all_confidences = []
        for store in self.provenance_stores.values():
            all_confidences.extend(p.cumulative_confidence for p in store.records.values())
        
        avg_confidence = sum(all_confidences) / len(all_confidences) if all_confidences else 0.0
        
        return {
            "entity_counts": type_counts,
            "total_entities": total_entities,
            "relationship_counts": rel_counts,
            "total_relationships": len(self.relationships),
            "connected_entities": len(connected_entities),
            "unconnected_entities": total_entities - len(connected_entities),
            "connectivity_ratio": len(connected_entities) / max(total_entities, 1),
            "average_provenance_confidence": avg_confidence,
            "relationship_density": len(self.relationships) / max(total_entities * (total_entities - 1) / 2, 1),
        }
    
    def save_outputs(self, output_folder: str) -> None:
        """Save all outputs to JSON files."""
        
        out_dir = Path(output_folder)
        out_dir.mkdir(parents=True, exist_ok=True)
        
        # Save building graph
        graph = self.generate_building_graph()
        (out_dir / "building_graph.json").write_text(
            json.dumps(graph, indent=2),
            encoding="utf-8"
        )
        print(f"✓ building_graph.json ({len(graph['nodes'])} nodes, {len(graph['edges'])} edges)")
        
        # Save entity provenance
        provenance_output = {
            "documents": [
                {
                    "document": name,
                    "records": [p.to_dict() for p in store.records.values()],
                    "summary": store.summary(),
                }
                for name, store in self.provenance_stores.items()
            ]
        }
        (out_dir / "entity_provenance.json").write_text(
            json.dumps(provenance_output, indent=2),
            encoding="utf-8"
        )
        print(f"✓ entity_provenance.json ({len(provenance_output['documents'])} documents)")
        
        # Save relationships
        relationship_output = {
            "total_relationships": len(self.relationships),
            "relationships": [r.to_dict() for r in self.relationships],
        }
        (out_dir / "relationship_report.json").write_text(
            json.dumps(relationship_output, indent=2),
            encoding="utf-8"
        )
        print(f"✓ relationship_report.json ({len(self.relationships)} relationships)")
        
        # Save traces (sample)
        trace_output = {
            "sample_traces": [t.to_dict() for t in list(self.traces.values())[:100]],
            "total_traces": len(self.traces),
        }
        (out_dir / "trace_report.json").write_text(
            json.dumps(trace_output, indent=2),
            encoding="utf-8"
        )
        print(f"✓ trace_report.json ({len(self.traces)} total traces)")
        
        # Save metrics
        metrics = self.generate_metrics()
        (out_dir / "relationship_metrics.json").write_text(
            json.dumps(metrics, indent=2),
            encoding="utf-8"
        )
        print(f"✓ relationship_metrics.json")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase 15: Building Relationship Engine - Entity Correlation & Provenance Tracking"
    )
    parser.add_argument("cad_model", help="Path to enriched CAD model (cad_model_enriched.json)")
    parser.add_argument("-o", "--output", default="output",
                        help="Output folder for relationship graphs (default: output)")
    args = parser.parse_args()
    
    input_path = Path(args.cad_model)
    if not input_path.exists():
        print(f"Error: {input_path} not found", file=sys.stderr)
        return 1
    
    print(f"Loading CAD model from {input_path.name}...")
    engine = RelationshipEngine()
    engine.load_cad_model(str(input_path))
    
    print("Building provenance records...")
    engine.build_provenance()
    
    print("Detecting engineering relationships...")
    engine.detect_relationships()
    
    print("Building provenance traces...")
    engine.build_traces()
    
    print(f"Saving outputs to {args.output}/...")
    engine.save_outputs(args.output)
    
    # Print summary
    metrics = engine.generate_metrics()
    print("\n" + "=" * 60)
    print("PHASE 15 SUMMARY")
    print("=" * 60)
    print(f"Total entities: {metrics['total_entities']}")
    print(f"Total relationships: {metrics['total_relationships']}")
    print(f"Connected entities: {metrics['connected_entities']}")
    print(f"Connectivity ratio: {metrics['connectivity_ratio']:.1%}")
    print(f"Avg provenance confidence: {metrics['average_provenance_confidence']:.2f}")
    print(f"Relationship density: {metrics['relationship_density']:.4f}")
    print("=" * 60)
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
