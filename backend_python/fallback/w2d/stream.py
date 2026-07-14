"""Phase 14 W2D stream processor — sequential state machine.

Processes decoded_w2d.json sequentially, maintaining W2DState and emitting
ContextualRecord objects where each record carries the state active at that point.

This is NOT a geometry decoder.  It identifies state-change events and
propagates context to subsequent records.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .attributes import AttributeType, detect_attribute, extract_header_state
from .context import ContextDocument, ContextualRecord
from .state import W2DState


class StreamProcessor:
    """Sequential W2D stream state machine."""

    def __init__(self, initial_state: Optional[W2DState] = None) -> None:
        self._initial = initial_state or W2DState()

    # ── public entry points ───────────────────────────────────────────────────

    def process_file(self, decoded_json_path: str) -> Union[ContextDocument, Dict[str, Any]]:
        """Load and process a W2D document file or corpus.

        Handles both:
        - Single document: dict with 'file', 'metadata', 'records'
        - Corpus: dict with 'documents' list (semantic_w2d.json format)

        Returns:
            ContextDocument if single file, or dict with 'documents' list if corpus.
        """
        data = json.loads(Path(decoded_json_path).read_text(encoding="utf-8"))

        # Check if corpus format (has 'documents' key with list of docs)
        if isinstance(data, dict) and "documents" in data and isinstance(data.get("documents"), list):
            results = []
            for doc in data["documents"]:
                ctx_doc = self.process_document(doc)
                results.append(ctx_doc)
            return {
                "source_folder": data.get("source_folder", ""),
                "document_count": len(results),
                "documents": [r.to_dict() for r in results],
            }
        else:
            # Single document format
            return self.process_document(data)

    def process_document(self, doc: Dict[str, Any]) -> ContextDocument:
        file_name: str = doc.get("file") or doc.get("metadata", {}).get("file", "unknown")
        metadata: Dict[str, Any] = doc.get("metadata", {})
        raw_records: List[Dict[str, Any]] = doc.get("records") or doc.get("entities", [])

        # Seed state from the W2D text header embedded in metadata
        state = self._initial.copy()
        header_ascii = metadata.get("header_ascii", "")
        if header_ascii:
            header_updates = extract_header_state(header_ascii)
            state.apply_update(header_updates, "w2d_text_header")

        contextual: List[ContextualRecord] = []
        attr_count = 0
        geo_count  = 0

        for raw in raw_records:
            ctx_rec = self._process_record(raw, state)
            contextual.append(ctx_rec)

            # Update state with this record's contributions
            if ctx_rec.state_updates:
                state.apply_update(
                    {k: v for k, v in ctx_rec.state_updates.items() if k != "font_names"},
                    f"record_{raw['record_index']}_op_{raw['opcode']}",
                )

            if ctx_rec.attribute_type != AttributeType.GEOMETRY.value:
                attr_count += 1
            else:
                geo_count += 1

        return ContextDocument(
            file=file_name,
            metadata=metadata,
            records=contextual,
            initial_state=self._initial.copy(),
            final_state=state,
            attribute_event_count=attr_count,
            geometry_record_count=geo_count,
        )

    # ── private ───────────────────────────────────────────────────────────────

    @staticmethod
    def _process_record(raw: Dict[str, Any], state: W2DState) -> ContextualRecord:
        # For semantic_w2d corpus format, use raw_payload_prefix; for decoded_w2d, use payload_bytes
        payload_hex: str = raw.get("payload_bytes") or raw.get("raw_payload_prefix", "")
        try:
            payload = bytes.fromhex(payload_hex)
        except ValueError:
            payload = b""

        attr_type, state_updates, evidence = detect_attribute(raw, payload)

        # Geometry records inherit current state (state snapshot at this moment)
        state_snapshot = state.copy()

        # Also carry over context_layer / context_color from the original record
        # (these may have been set by the semantic mapper)
        ctx = raw.get("context", {})
        if ctx.get("layer") and state_snapshot.layer is None:
            state_snapshot.layer = ctx["layer"]
            evidence.append("context_layer_from_semantic_layer")

        # Determine final confidence
        sem_type = raw.get("type", "UNKNOWN")
        base_conf = raw.get("confidence", 0.0)
        confidence = _refine_confidence(attr_type, base_conf, state_snapshot, evidence)

        return ContextualRecord(
            record_index=raw.get("record_index", 0),
            offset=raw.get("offset", 0),
            opcode=raw.get("opcode", "0x00"),
            payload_length=raw.get("payload_length", len(payload)),
            payload_bytes=payload_hex,
            semantic_type=sem_type,
            attribute_type=attr_type.value,
            state=state_snapshot,
            geometry=raw.get("geometry"),
            state_updates=state_updates,
            evidence=evidence,
            confidence=confidence,
        )


# ── helpers ───────────────────────────────────────────────────────────────────

def _refine_confidence(
    attr_type: AttributeType,
    base_conf: float,
    state: W2DState,
    evidence: List[str],
) -> float:
    score = base_conf

    if attr_type == AttributeType.GEOMETRY:
        # Boost geometry confidence when we have state context
        if state.layer:
            score += 0.10
        if state.color:
            score += 0.04
        if state.units:
            score += 0.03

    elif attr_type in (
        AttributeType.LAYER_CHANGE,
        AttributeType.COLOR_CHANGE,
        AttributeType.LINE_STYLE_CHANGE,
        AttributeType.FONT_DEFINITION,
        AttributeType.HEADER_EXTENSION,
        AttributeType.RESOURCE_BLOCK,
    ):
        score = max(score, 0.55)   # well-characterised attribute types

    elif attr_type == AttributeType.ATTRIBUTE_UNKNOWN:
        score = max(score, 0.20)   # still unknown but at least we looked

    return min(round(score, 4), 1.0)


# ── corpus-level batch processing ────────────────────────────────────────────

def process_corpus(
    decoded_folder: str,
    output_folder: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Process all decoded_w2d*.json files and return summary stats."""
    folder = Path(decoded_folder)
    out    = Path(output_folder) if output_folder else folder
    out.mkdir(parents=True, exist_ok=True)

    paths = sorted(folder.rglob("decoded_w2d*.json"))
    processor = StreamProcessor()
    summaries: List[Dict[str, Any]] = []

    for path in paths:
        ctx_doc = processor.process_file(str(path))
        out_path = out / path.name.replace("decoded_w2d", "context_w2d")
        out_path.write_text(json.dumps(ctx_doc.to_dict(), indent=2), encoding="utf-8")

        attr_types = Counter(r.attribute_type for r in ctx_doc.records)
        summaries.append({
            "file": ctx_doc.file,
            "record_count": len(ctx_doc.records),
            "attribute_events": ctx_doc.attribute_event_count,
            "geometry_records": ctx_doc.geometry_record_count,
            "final_state": ctx_doc.final_state.to_context_dict(),
            "attribute_distribution": dict(attr_types),
            "output": str(out_path),
        })

    return summaries
