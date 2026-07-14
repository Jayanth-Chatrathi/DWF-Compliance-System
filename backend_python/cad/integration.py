"""Phase 14.5: context integration into CAD model.

Loads an entity context corpus (legacy context_w2d.json is supported) and
enriches the CAD model by attaching layer/color/style context to entities.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ContextEnrichment:
    """Result of enriching a single entity with drawing context."""
    entity_id: str
    layer: Optional[str] = None
    color: Optional[str] = None
    line_style: Optional[str] = None
    transform: Optional[List[float]] = None
    units: Optional[str] = None
    source_application: Optional[str] = None
    source_filename: Optional[str] = None
    enrichment_source: str = "entity_context"  # e.g., "entity_context", "header", etc.


@dataclass
class ContextIntegrationResult:
    """Summary of context integration for a document."""
    document_name: str
    geometry_records_found: int
    geometry_records_enriched: int
    enrichments: List[ContextEnrichment] = field(default_factory=list)
    
    def summary(self) -> Dict[str, Any]:
        return {
            "document": self.document_name,
            "found": self.geometry_records_found,
            "enriched": self.geometry_records_enriched,
            "enrichment_rate": self.geometry_records_enriched / max(self.geometry_records_found, 1),
        }


def load_context_corpus(context_path: str) -> Dict[str, Any]:
    """Load the context corpus output."""
    with open(context_path) as f:
        return json.load(f)


def extract_entity_context(context_record: Dict[str, Any]) -> ContextEnrichment:
    """Extract context from a single context record."""
    state = context_record.get("state", {})
    return ContextEnrichment(
        entity_id=f"r{context_record['record_index']}",
        layer=state.get("layer"),
        color=state.get("color"),
        line_style=state.get("line_style"),
        transform=state.get("transform"),
        units=state.get("units"),
        source_application=state.get("source_application"),
        source_filename=state.get("source_filename"),
    )


def integrate_context_into_cad_model(
    cad_model_dict: Dict[str, Any],
    context_corpus: Dict[str, Any],
) -> Dict[str, Any]:
    """Merge drawing context into the CAD model's entities.

    For each CAD document, finds corresponding context document and:
    1. Locates geometry entities by source_record_index
    2. Attaches state context (layer, color, style, units) to the entity
    3. Tracks enrichment statistics

    Returns:
        Updated CAD model dict with enriched entities, and integration summary.
    """
    cad_docs = cad_model_dict.get("documents", [])
    ctx_docs = {d["file"]: d for d in context_corpus.get("documents", [])}

    enriched_cad_docs = []
    integration_summary = []

    for cad_doc in cad_docs:
        # CAD model uses 'source_file', context uses 'file'
        cad_file = cad_doc.get("source_file") or cad_doc.get("file")
        ctx_doc = ctx_docs.get(cad_file)

        # Build a map of record_index → context for fast lookup
        ctx_records_by_idx = {}
        geo_count = 0
        if ctx_doc:
            for ctx_rec in ctx_doc.get("records", []):
                idx = ctx_rec.get("record_index")
                if ctx_rec.get("attribute_type") == "GEOMETRY":
                    ctx_records_by_idx[idx] = ctx_rec
                    geo_count += 1

        # Enrich entities in the CAD document (which are organized by type)
        enriched_doc = {**cad_doc}
        enriched_count = 0

        # List of entity type fields in CAD model
        entity_type_fields = [
            "walls", "doors", "windows", "rooms", "symbols", "text_labels",
            "arcs", "circles", "blocks", "hatches", "leaders", "unknown_entities"
        ]

        for entity_field in entity_type_fields:
            entities = cad_doc.get(entity_field, [])
            enriched_entities = []
            for entity in entities:
                # Use source_record_index when available (legacy path)
                rec_idx = entity.get("source_record_index")
                ctx_record = ctx_records_by_idx.get(rec_idx) if ctx_records_by_idx else None

                if ctx_record:
                    # Attach context state to entity
                    entity["context"] = asdict(extract_entity_context(ctx_record))
                    entity["w2d_context"] = entity["context"]  # legacy alias
                    enriched_count += 1
                enriched_entities.append(entity)

            enriched_doc[entity_field] = enriched_entities

        enriched_doc["context_enrichment_count"] = enriched_count
        enriched_doc["context_geometry_available"] = geo_count
        enriched_doc["w2d_enrichment_count"] = enriched_count  # legacy alias
        enriched_doc["w2d_geometry_available"] = geo_count      # legacy alias
        enriched_cad_docs.append(enriched_doc)

        integration_summary.append(ContextIntegrationResult(
            document_name=cad_file,
            geometry_records_found=geo_count,
            geometry_records_enriched=enriched_count,
        ))

    # Return enriched CAD model
    enriched_model = {
        **cad_model_dict,
        "documents": enriched_cad_docs,
        "phase14_integration": {
            "context_source": "entity_context.json",
            "documents_enriched": len(enriched_cad_docs),
            "total_enriched": sum(s.geometry_records_enriched for s in integration_summary),
        }
    }

    return enriched_model, integration_summary


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Phase 14.5: Integrate context into CAD model"
    )
    parser.add_argument("cad_model", help="Path to cad_model.json")
    parser.add_argument("context", help="Path to entity context JSON (legacy context_w2d.json supported)")
    parser.add_argument("-o", "--output", default="cad_model_enriched.json",
                        help="Output enriched CAD model (default: cad_model_enriched.json)")
    args = parser.parse_args()

    # Load inputs
    cad_model = json.load(open(args.cad_model))
    context = load_context_corpus(args.context)

    # Integrate context
    enriched, summary = integrate_context_into_cad_model(cad_model, context)

    # Save output
    Path(args.output).write_text(json.dumps(enriched, indent=2), encoding="utf-8")

    # Print summary
    print(f"Enriched CAD model saved to {args.output}")
    for result in summary:
        s = result.summary()
        print(f"  {s['document']}: {s['enriched']}/{s['found']} enriched ({s['enrichment_rate']:.1%})")
