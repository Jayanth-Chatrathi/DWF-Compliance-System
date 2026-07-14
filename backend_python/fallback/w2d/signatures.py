"""Per-record signature extraction for corpus-level W2D pattern discovery."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class RecordSignature:
    """Evidence-only fingerprint of one heuristically decoded W2D record."""
    source_file: str
    record_index: int
    offset: int
    opcode: str
    opcode_int: int
    payload_length: int
    payload_prefix_hex: str        # first 8 bytes, hex
    payload_suffix_hex: str        # last 4 bytes, hex
    payload_entropy: float
    zero_padding_ratio: float      # fraction of bytes that are 0x00
    repeated_byte_pattern: Optional[str]  # hex of the most-frequent single byte if dominant
    has_coordinate_candidates: bool
    coordinate_candidate_count: int
    has_text_candidates: bool
    record_type: str               # from decoder: LINE / POLYLINE / TEXT / UNKNOWN
    parse_strategy: str
    candidate_score: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "record_index": self.record_index,
            "offset": self.offset,
            "opcode": self.opcode,
            "opcode_int": self.opcode_int,
            "payload_length": self.payload_length,
            "payload_prefix_hex": self.payload_prefix_hex,
            "payload_suffix_hex": self.payload_suffix_hex,
            "payload_entropy": self.payload_entropy,
            "zero_padding_ratio": self.zero_padding_ratio,
            "repeated_byte_pattern": self.repeated_byte_pattern,
            "has_coordinate_candidates": self.has_coordinate_candidates,
            "coordinate_candidate_count": self.coordinate_candidate_count,
            "has_text_candidates": self.has_text_candidates,
            "record_type": self.record_type,
            "parse_strategy": self.parse_strategy,
            "candidate_score": self.candidate_score,
        }


def _entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    total = len(data)
    result = 0.0
    for c in counts:
        if c:
            p = c / total
            result -= p * math.log2(p)
    return round(result, 6)


def _zero_ratio(data: bytes) -> float:
    if not data:
        return 0.0
    return round(data.count(0) / len(data), 6)


def _dominant_byte(data: bytes) -> Optional[str]:
    """Return the hex of the most-frequent byte if it makes up >40% of payload."""
    if not data:
        return None
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    max_count = max(counts)
    if max_count / len(data) >= 0.40:
        dominant = counts.index(max_count)
        return f"0x{dominant:02X}"
    return None


def signature_from_record_dict(
    record: Dict[str, Any],
    source_file: str,
    record_index: int,
) -> RecordSignature:
    """Build a RecordSignature from the JSON dict emitted by W2DRecord.to_dict()."""
    opcode_str: str = record.get("opcode", "0x00")
    payload_hex: str = record.get("payload_bytes", "")
    try:
        payload_bytes = bytes.fromhex(payload_hex)
    except ValueError:
        payload_bytes = b""

    opcode_int = int(opcode_str, 16) if opcode_str.startswith("0x") else 0

    attrs: Dict[str, Any] = record.get("attributes", {})
    geo: Dict[str, Any] = attrs.get("geometry_attributes", {})
    coord_candidates = geo.get("coordinate_candidates", {})
    coord_count = sum(len(v) for v in coord_candidates.values() if isinstance(v, list))
    text_candidates = geo.get("text_candidates", {})
    has_text = bool(text_candidates.get("ascii") or text_candidates.get("utf16"))

    return RecordSignature(
        source_file=source_file,
        record_index=record_index,
        offset=record.get("offset", 0),
        opcode=opcode_str,
        opcode_int=opcode_int,
        payload_length=record.get("payload_length", len(payload_bytes)),
        payload_prefix_hex=payload_bytes[:8].hex(),
        payload_suffix_hex=payload_bytes[-4:].hex() if len(payload_bytes) >= 4 else payload_bytes.hex(),
        payload_entropy=_entropy(payload_bytes),
        zero_padding_ratio=_zero_ratio(payload_bytes),
        repeated_byte_pattern=_dominant_byte(payload_bytes),
        has_coordinate_candidates=coord_count > 0,
        coordinate_candidate_count=coord_count,
        has_text_candidates=has_text,
        record_type=record.get("type", "UNKNOWN"),
        parse_strategy=attrs.get("parse_strategy", ""),
        candidate_score=attrs.get("candidate_score", 0),
    )


def signatures_from_document(doc: Dict[str, Any]) -> List[RecordSignature]:
    """Return one RecordSignature per record in a decoded W2D document dict."""
    source_file: str = doc.get("file") or doc.get("metadata", {}).get("file", "unknown")
    return [
        signature_from_record_dict(rec, source_file, idx)
        for idx, rec in enumerate(doc.get("records", []))
    ]
