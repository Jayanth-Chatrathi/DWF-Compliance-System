"""Phase 12 orchestrator: semantic mapping of decoded W2D documents.

Pipeline:
  decoded_w2d*.json
      ↓  SemanticMapper  (corpus + knowledge evidence)
  CADEntity[]  (type + confidence + geometry)
      ↓  SemanticDocument
  semantic_w2d.json
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from .coordinate import best_extraction
from .entities import CADEntity, EntityType, SemanticDocument
from .geometry_builder import build_geometry
from .semantic import SemanticMapper, build_knowledge_from_corpus


class W2DMapper:
    """Map one or more decoded W2D documents to semantic entities."""

    def __init__(
        self,
        corpus_analysis_path: Optional[str] = None,
        knowledge_path: Optional[str] = None,
        total_files: int = 12,
    ) -> None:
        self._mapper = SemanticMapper(
            corpus_analysis_path=corpus_analysis_path,
            knowledge_path=knowledge_path,
            total_files=total_files,
        )
        self._corpus_path = corpus_analysis_path
        self._knowledge_path = knowledge_path

    # ── public entry points ───────────────────────────────────────────────────

    def map_file(
        self,
        decoded_json_path: str,
        output_path: Optional[str] = None,
    ) -> SemanticDocument:
        """Semantic-map one decoded_w2d.json file."""
        doc_dict = json.loads(Path(decoded_json_path).read_text(encoding="utf-8"))
        sem_doc = self._process_document(doc_dict)
        if output_path:
            sem_doc.to_json_file(output_path)
        return sem_doc

    def map_document(self, doc_dict: Dict[str, Any]) -> SemanticDocument:
        """Semantic-map an already-loaded document dict."""
        return self._process_document(doc_dict)

    def map_corpus(
        self,
        decoded_folder: str,
        output_path: Optional[str] = None,
    ) -> List[SemanticDocument]:
        """Map all decoded_w2d*.json files found under decoded_folder."""
        folder = Path(decoded_folder)
        paths = sorted(folder.rglob("decoded_w2d*.json"))
        results: List[SemanticDocument] = []
        for path in paths:
            doc_dict = json.loads(path.read_text(encoding="utf-8"))
            sem_doc = self._process_document(doc_dict)
            results.append(sem_doc)
        if output_path and results:
            # Write a combined report
            combined = {
                "source_folder": str(folder),
                "document_count": len(results),
                "documents": [d.to_dict() for d in results],
            }
            Path(output_path).write_text(json.dumps(combined, indent=2), encoding="utf-8")
        return results

    # ── private ───────────────────────────────────────────────────────────────

    def _process_document(self, doc_dict: Dict[str, Any]) -> SemanticDocument:
        file_name: str = doc_dict.get("file") or doc_dict.get("metadata", {}).get("file", "unknown")
        source_path: str = doc_dict.get("metadata", {}).get("source_path", "")
        records: List[Dict[str, Any]] = doc_dict.get("records", [])

        entities: List[CADEntity] = []
        confidence_sum = 0.0

        for idx, record in enumerate(records):
            entity = self._map_record(record, idx)
            entities.append(entity)
            confidence_sum += entity.confidence

        avg_confidence = round(confidence_sum / max(len(entities), 1), 4)
        type_counts: Dict[str, int] = dict(Counter(e.type.value for e in entities))

        return SemanticDocument(
            file=file_name,
            source_path=source_path,
            entity_count=len(entities),
            type_counts=type_counts,
            average_confidence=avg_confidence,
            entities=entities,
        )

    def _map_record(self, record: Dict[str, Any], record_index: int) -> CADEntity:
        opcode: str = record.get("opcode", "0x00")
        payload_hex: str = record.get("payload_bytes", "")
        payload_length: int = record.get("payload_length", 0)

        try:
            payload = bytes.fromhex(payload_hex)
        except ValueError:
            payload = b""

        entity_type, confidence, evidence = self._mapper.map_record(record, record_index)

        # Extract text candidates for geometry_builder
        geo_attrs = record.get("attributes", {}).get("geometry_attributes", {})
        text_candidates: Dict[str, List[str]] = geo_attrs.get("text_candidates", {})

        geometry = build_geometry(entity_type, payload, text_candidates)

        return CADEntity(
            record_index=record_index,
            offset=record.get("offset", 0),
            opcode=opcode,
            type=entity_type,
            confidence=confidence,
            evidence=evidence,
            geometry=geometry,
            payload_length=payload_length,
            raw_payload_prefix=payload_hex[:16],
        )

    # ── knowledge management ──────────────────────────────────────────────────

    def build_and_save_knowledge(self, output_path: str) -> Dict[str, Any]:
        """Derive and save w2d_knowledge.json from the corpus analysis."""
        if not self._corpus_path:
            raise ValueError("corpus_analysis_path is required to build knowledge")
        knowledge = build_knowledge_from_corpus(self._corpus_path)
        Path(output_path).write_text(json.dumps(knowledge, indent=2), encoding="utf-8")
        return knowledge
