"""Extended coordinate extraction for Phase 12 semantic W2D mapping.

Tries every plausible numeric encoding in a payload and returns
the interpretation that best fits a series of plausible 2-D coordinate pairs.
Does not assume any opcode → coordinate encoding relationship.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple


_PLAUSIBLE_MAX = 1_000_000_000.0


def _is_finite_plausible(v: float) -> bool:
    return math.isfinite(v) and abs(v) < _PLAUSIBLE_MAX


# ── encoding descriptors ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class CoordEncoding:
    name: str           # human-readable label
    fmt: str            # struct format for one scalar
    width: int          # bytes per scalar

    def unpack_scalar(self, data: bytes, offset: int) -> Optional[float]:
        if offset + self.width > len(data):
            return None
        try:
            return struct.unpack_from(self.fmt, data, offset)[0]
        except struct.error:
            return None


ENCODINGS: Tuple[CoordEncoding, ...] = (
    CoordEncoding("double_le",  "<d", 8),
    CoordEncoding("float_le",   "<f", 4),
    CoordEncoding("int32_le",   "<i", 4),
    CoordEncoding("uint32_le",  "<I", 4),
    CoordEncoding("int16_le",   "<h", 2),
    CoordEncoding("uint16_le",  "<H", 2),
)


# ── per-encoding result ───────────────────────────────────────────────────────

@dataclass
class CoordResult:
    encoding: str
    pairs: List[Tuple[float, float]]        # (x, y) pairs
    confidence: float                       # 0.0 – 1.0
    evidence: List[str]

    def as_lists(self) -> List[List[float]]:
        return [[round(x, 6), round(y, 6)] for x, y in self.pairs]


# ── extraction ────────────────────────────────────────────────────────────────

def extract_all(payload: bytes) -> List[CoordResult]:
    """Return one CoordResult per encoding, sorted by confidence descending."""
    results = []
    for enc in ENCODINGS:
        result = _try_encoding(payload, enc)
        if result is not None:
            results.append(result)
    results.sort(key=lambda r: r.confidence, reverse=True)
    return results


def best_extraction(payload: bytes) -> Optional[CoordResult]:
    """Return the highest-confidence encoding, or None if nothing plausible.
    
    CRITICAL: Now enforces minimum confidence threshold of 0.50
    to prevent garbage coordinate extraction from misaligned payloads.
    """
    results = extract_all(payload)
    if results and results[0].pairs and results[0].confidence >= 0.50:
        return results[0]
    return None


def _try_encoding(payload: bytes, enc: CoordEncoding) -> Optional[CoordResult]:
    pair_size = enc.width * 2
    if len(payload) < pair_size:
        return None

    # CRITICAL FIX: Payload must be at least 4 bytes total and ideally multiple of pair_size
    # This prevents treating metadata (opcode, flags, counts) as coordinates
    if len(payload) < 4:
        return None

    pairs: List[Tuple[float, float]] = []
    for offset in range(0, len(payload) - pair_size + 1, pair_size):
        x_raw = enc.unpack_scalar(payload, offset)
        y_raw = enc.unpack_scalar(payload, offset + enc.width)
        if x_raw is None or y_raw is None:
            break
        x, y = float(x_raw), float(y_raw)
        if _is_finite_plausible(x) and _is_finite_plausible(y):
            pairs.append((x, y))
        else:
            if pairs:          # ran into garbage after valid pairs — stop here
                break

    if not pairs:
        return None

    confidence, evidence = _score_pairs(pairs, enc, payload)
    return CoordResult(encoding=enc.name, pairs=pairs, confidence=confidence, evidence=evidence)


def _score_pairs(
    pairs: List[Tuple[float, float]],
    enc: CoordEncoding,
    payload: bytes,
) -> Tuple[float, List[str]]:
    score = 0.0
    evidence: List[str] = []

    # CRITICAL FIX: If payload length is NOT an exact multiple of pair size,
    # this indicates metadata/headers/footers in the payload.
    # Coordinates-only payloads must be perfectly aligned.
    expected_bytes = len(pairs) * enc.width * 2
    if expected_bytes == len(payload):
        score += 0.30
        evidence.append("payload_exact_pair_multiple")
    else:
        # PENALTY: Misalignment indicates this is likely not a coordinate payload
        score -= 0.40
        evidence.append("payload_misaligned_coordinates")

    # Bonus: higher-precision encodings preferred when payload aligns
    if enc.name == "double_le":
        score += 0.10
        evidence.append("double_precision")
    elif enc.name == "float_le":
        score += 0.08
        evidence.append("float_precision")

    # Bonus: values look like real CAD coordinates (not integer-looking)
    non_integer = sum(1 for x, y in pairs if x != int(x) or y != int(y))
    if non_integer / max(len(pairs), 1) >= 0.5:
        score += 0.15
        evidence.append("non_integer_values")

    # Bonus: plausible coordinate range (not absurdly large)
    all_values = [v for pair in pairs for v in pair]
    max_val = max(abs(v) for v in all_values)
    if max_val < 100_000:
        score += 0.10
        evidence.append("plausible_coordinate_magnitude")

    # Bonus: > 1 pair (single pair is common in noise)
    if len(pairs) >= 2:
        score += 0.15
        evidence.append(f"{len(pairs)}_pairs_extracted")

    # Penalty: all pairs are identical — structural signal for zero-padding or noise
    unique_values = len(set(all_values))
    if unique_values == 1:
        score -= 0.45
        evidence.append("uniform_pairs_likely_padding")

    return max(min(score, 1.0), 0.0), evidence
