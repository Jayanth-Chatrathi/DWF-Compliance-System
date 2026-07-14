"""Evidence-driven semantic mapper for Phase 12 W2D decoding.

Maps a decoded W2D record to a candidate entity type + confidence score.
All decisions are derived from:
  - corpus_analysis.json (cross-file opcode frequency, cluster evidence)
  - w2d_knowledge.json   (optional growing knowledge base)
  - per-record structural signals (coordinate count, text presence, parse quality)

No opcode meaning is hardcoded.  UNKNOWN is the default when evidence is weak.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .entities import EntityType

# Minimum confidence to promote from UNKNOWN to a typed entity
CONFIDENCE_THRESHOLD = 0.45

# ── confidence contribution constants ────────────────────────────────────────
_W_DECODER_TYPED   = 0.35   # decoder already assigned a non-UNKNOWN type
_W_CROSS_FILE_MAX  = 0.20   # full cross-file stability bonus (12 files)
_W_COORD_CLUSTER   = 0.15   # cluster has ≥60 % coord-bearing members
_W_EXPLICIT_LEN    = 0.10   # explicit u8/u16/u32 length prefix (not hint)
_W_STABLE_LENGTH   = 0.08   # all members in cluster share the same length
_W_TEXT_SIGNAL     = 0.06   # text candidates present in record
_W_KNOWLEDGE_BOOST = 0.12   # boost from w2d_knowledge.json hit


class SemanticMapper:
    """Compute entity type + confidence for each decoded record."""

    def __init__(
        self,
        corpus_analysis_path: Optional[str] = None,
        knowledge_path: Optional[str] = None,
        total_files: int = 12,
    ) -> None:
        self._total_files = total_files
        self._corpus: Dict[str, Any] = {}
        self._knowledge: Dict[str, Any] = {}
        self._opcode_index: Dict[str, Dict[str, Any]] = {}
        self._cluster_index: Dict[str, Dict[str, Any]] = {}

        if corpus_analysis_path:
            self._load_corpus(corpus_analysis_path)
        if knowledge_path and Path(knowledge_path).exists():
            self._load_knowledge(knowledge_path)

    # ── public API ────────────────────────────────────────────────────────────

    def map_record(
        self,
        record: Dict[str, Any],
        record_index: int,
    ) -> Tuple[EntityType, float, List[str]]:
        """Return (entity_type, confidence, evidence_list) for one decoded record."""
        score = 0.0
        evidence: List[str] = []
        decoder_type: str = record.get("type", "UNKNOWN")
        opcode: str = record.get("opcode", "0x00")
        payload_hex: str = record.get("payload_bytes", "")

        try:
            payload = bytes.fromhex(payload_hex)
        except ValueError:
            payload = b""

        # 1. Decoder type signal
        if decoder_type != "UNKNOWN":
            score += _W_DECODER_TYPED
            evidence.append(f"decoder_typed_{decoder_type.lower()}")

        # 2. Cross-file opcode stability
        cfo = self._opcode_index.get(opcode, {})
        file_count = cfo.get("file_count", 0)
        if file_count > 0:
            ratio = min(file_count / self._total_files, 1.0)
            bonus = ratio * _W_CROSS_FILE_MAX
            score += bonus
            evidence.append(f"opcode_in_{file_count}_files")

        # 3. Cluster coordinate evidence
        coord_evidence = self._cluster_coord_evidence(opcode, record)
        if coord_evidence:
            score += _W_COORD_CLUSTER
            evidence.append(coord_evidence)

        # 4. Parse strategy quality
        strategy = record.get("attributes", {}).get("parse_strategy", "")
        if strategy in ("u8_prefix", "u16_prefix", "u32_prefix"):
            score += _W_EXPLICIT_LEN
            evidence.append("explicit_length_prefix")

        # 5. Stable length in cluster
        if self._cluster_length_stable(opcode, record):
            score += _W_STABLE_LENGTH
            evidence.append("stable_record_length_in_cluster")

        # 6. Text signal
        geo_attrs = record.get("attributes", {}).get("geometry_attributes", {})
        text_c = geo_attrs.get("text_candidates", {})
        if text_c.get("ascii") or text_c.get("utf16"):
            score += _W_TEXT_SIGNAL
            evidence.append("text_candidates_present")

        # 7. Knowledge base boost
        kb_type = self._knowledge.get("opcode_hints", {}).get(opcode, {}).get("suggested_type")
        if kb_type:
            score += _W_KNOWLEDGE_BOOST
            evidence.append(f"knowledge_base_suggests_{kb_type.lower()}")

        score = min(score, 1.0)

        # ── entity type decision ───────────────────────────────────────────
        if score < CONFIDENCE_THRESHOLD:
            entity_type = EntityType.UNKNOWN
        elif decoder_type != "UNKNOWN":
            entity_type = _to_entity_type(decoder_type)
        elif kb_type:
            entity_type = _to_entity_type(kb_type)
        else:
            entity_type = _infer_type_from_signals(record, payload)

        return entity_type, round(score, 4), evidence

    # ── internal helpers ──────────────────────────────────────────────────────

    def _load_corpus(self, path: str) -> None:
        try:
            self._corpus = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        # Index cross-file occurrences by opcode
        for item in self._corpus.get("cross_file_occurrences", []):
            op = item.get("opcode", "")
            if op:
                self._opcode_index[op] = item
        # Index clusters by opcode (keep best member_count per opcode)
        for cluster in self._corpus.get("record_families", []):
            op = cluster.get("opcode", "")
            existing = self._cluster_index.get(op)
            if not existing or cluster.get("member_count", 0) > existing.get("member_count", 0):
                self._cluster_index[op] = cluster

    def _load_knowledge(self, path: str) -> None:
        try:
            self._knowledge = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass

    def _cluster_coord_evidence(self, opcode: str, record: Dict[str, Any]) -> Optional[str]:
        cluster = self._cluster_index.get(opcode)
        if not cluster:
            return None
        n = cluster.get("member_count", 0) or 1
        bearing = cluster.get("coordinate_bearing_count", 0)
        if bearing / n >= 0.60:
            return f"cluster_coord_bearing_{round(bearing/n*100)}pct"
        return None

    def _cluster_length_stable(self, opcode: str, record: Dict[str, Any]) -> bool:
        cluster = self._cluster_index.get(opcode)
        if not cluster:
            return False
        return cluster.get("payload_length_min", -1) == cluster.get("payload_length_max", -2)


# ── helpers ───────────────────────────────────────────────────────────────────

def _to_entity_type(name: str) -> EntityType:
    try:
        return EntityType(name.upper())
    except ValueError:
        return EntityType.UNKNOWN


def _infer_type_from_signals(record: Dict[str, Any], payload: bytes) -> EntityType:
    """Last-resort type inference from per-record structural signals only."""
    geo = record.get("attributes", {}).get("geometry_attributes", {})
    coord_c = geo.get("coordinate_candidates", {})
    coord_count = sum(len(v) for v in coord_c.values() if isinstance(v, list))
    text_c = geo.get("text_candidates", {})
    has_text = bool(text_c.get("ascii") or text_c.get("utf16"))

    if has_text and coord_count == 0:
        return EntityType.TEXT
    if coord_count == 2:
        return EntityType.LINE
    if coord_count > 2:
        return EntityType.POLYLINE
    if coord_count == 1:
        return EntityType.POINT
    return EntityType.UNKNOWN


def build_knowledge_from_corpus(corpus_path: str) -> Dict[str, Any]:
    """Derive an initial w2d_knowledge.json from corpus_analysis.json.

    Phase 13.5: also adds primitive_candidate hints for arc/circle/block detection.
    """
    corpus = json.loads(Path(corpus_path).read_text(encoding="utf-8"))
    opcode_hints: Dict[str, Any] = {}

    for cluster in corpus.get("record_families", []):
        opcode = cluster.get("opcode", "")
        if not opcode:
            continue
        n = cluster.get("member_count", 0) or 1
        coord_ratio = cluster.get("coordinate_bearing_count", 0) / n
        text_ratio  = cluster.get("text_bearing_count", 0) / n
        file_count  = cluster.get("file_count", 0)
        length_min  = cluster.get("payload_length_min", 0)
        length_max  = cluster.get("payload_length_max", 0)
        entropy     = cluster.get("entropy_mean", 0.0)

        # Primary type suggestion
        suggested: Optional[str] = None
        primitive_candidate: Optional[str] = None

        if coord_ratio >= 0.80 and n >= 4:
            stable_length = (length_min == length_max)
            suggested = "LINE" if stable_length else "POLYLINE"
            # Heuristic primitive candidates from payload size patterns
            if stable_length and length_min in {12, 16, 20, 24}:
                primitive_candidate = "ARC"    # fixed-size coord payloads → arc candidates
            elif not stable_length and coord_ratio >= 0.90:
                primitive_candidate = "CIRCLE" if cluster.get("zero_padding_ratio_mean", 0) < 0.2 else "BLOCK"
        elif text_ratio >= 0.80 and n >= 2:
            suggested = "TEXT"
        elif entropy > 6.5 and coord_ratio < 0.1:
            primitive_candidate = "BLOCK"    # high-entropy, non-coord → block/hatch

        if suggested or primitive_candidate:
            existing = opcode_hints.get(opcode, {})
            if existing.get("evidence_count", 0) < n:
                opcode_hints[opcode] = {
                    "suggested_type": suggested or existing.get("suggested_type"),
                    "primitive_candidate": primitive_candidate,
                    "evidence_count": n,
                    "files_seen": file_count,
                    "confidence_floor": round(min(coord_ratio, 1.0) * 0.70, 3),
                }

    return {
        "source": corpus_path,
        "opcode_hints": opcode_hints,
    }
