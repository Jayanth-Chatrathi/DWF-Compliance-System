"""Opcode candidate heuristics for reverse-engineered W2D decoding."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence


@dataclass
class OpcodeCandidate:
    offset: int
    opcode_byte: int
    payload_length: int
    length_source: str
    score: int
    reasons: List[str] = field(default_factory=list)

    @property
    def opcode_hex(self) -> str:
        return f"0x{self.opcode_byte:02X}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "offset": self.offset,
            "opcode": self.opcode_hex,
            "payload_length": self.payload_length,
            "length_source": self.length_source,
            "score": self.score,
            "reasons": self.reasons,
        }


def build_length_hints(comparison_report: Dict[str, Any]) -> List[int]:
    hints = {
        4,
        8,
        12,
        16,
        24,
        32,
        48,
        64,
        96,
        128,
    }
    for item in comparison_report.get("recurring_record_sizes", []):
        value = item.get("record_size")
        if isinstance(value, int) and 1 < value <= 4096:
            hints.add(value)
            if value > 1:
                hints.add(value - 1)
    return sorted(hints)


def detect_candidates(
    data: bytes,
    offset: int,
    region_end: int,
    length_hints: Sequence[int],
) -> List[OpcodeCandidate]:
    if offset >= region_end:
        return []

    opcode_byte = data[offset]
    remaining = region_end - (offset + 1)
    if remaining <= 0:
        return []

    candidates: List[OpcodeCandidate] = []
    for payload_length, source in _length_options(data, offset + 1, remaining, length_hints):
        score = 0
        reasons: List[str] = []
        if opcode_byte < 0x40:
            score += 2
            reasons.append("low_opcode_byte")
        if source != "hint_payload":
            score += 4
            reasons.append("explicit_length_prefix")
        if payload_length in length_hints:
            score += 3
            reasons.append("matches_report_length_hint")
        if payload_length % 4 == 0:
            score += 1
            reasons.append("word_aligned_payload")
        next_offset = offset + 1 + _source_header_size(source) + payload_length
        if next_offset < region_end and data[next_offset] < 0x40:
            score += 1
            reasons.append("next_opcode_looks_binary")
        candidates.append(OpcodeCandidate(
            offset=offset,
            opcode_byte=opcode_byte,
            payload_length=payload_length,
            length_source=source,
            score=score,
            reasons=reasons,
        ))

    candidates.sort(key=lambda item: (item.score, -item.payload_length), reverse=True)
    return candidates


def _length_options(data: bytes, offset: int, remaining: int, hints: Sequence[int]) -> List[tuple[int, str]]:
    options: List[tuple[int, str]] = []
    seen = set()

    if remaining >= 1:
        value = data[offset]
        if 0 < value <= remaining - 1:
            options.append((value, "u8_prefix"))
            seen.add((value, "u8_prefix"))
    if remaining >= 2:
        value = int.from_bytes(data[offset:offset + 2], "little")
        if 0 < value <= remaining - 2:
            options.append((value, "u16_prefix"))
            seen.add((value, "u16_prefix"))
    if remaining >= 4:
        value = int.from_bytes(data[offset:offset + 4], "little")
        if 0 < value <= remaining - 4 and value <= 65536:
            options.append((value, "u32_prefix"))
            seen.add((value, "u32_prefix"))

    for hint in hints:
        if 0 < hint <= remaining and (hint, "hint_payload") not in seen:
            options.append((hint, "hint_payload"))
            seen.add((hint, "hint_payload"))
    return options


def _source_header_size(source: str) -> int:
    return {
        "u8_prefix": 1,
        "u16_prefix": 2,
        "u32_prefix": 4,
        "hint_payload": 0,
    }.get(source, 0)