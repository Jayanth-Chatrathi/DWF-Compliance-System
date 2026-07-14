"""Evidence-only clustering of W2D record signatures.

No opcode meanings are assumed. Records are grouped by observable structural
similarity: opcode byte, payload length, entropy band, and byte prefix.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from .signatures import RecordSignature


# ── entropy bands ────────────────────────────────────────────────────────────
# We label bands by structural character, not semantic meaning.
def _entropy_band(entropy: float) -> str:
    if entropy < 0.5:
        return "flat"           # all-zero or single-repeated-byte
    if entropy < 2.0:
        return "low"            # sparse byte variety
    if entropy < 5.0:
        return "medium"
    if entropy < 7.5:
        return "high"
    return "near_random"        # possibly compressed sub-stream


def _length_bucket(length: int) -> str:
    """Coarse length bucket so records ±1-2 bytes cluster together."""
    for boundary in (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 256, 512):
        if length <= boundary:
            return str(boundary)
    return "large"


def cluster_key(sig: RecordSignature) -> str:
    """Opaque key that groups structurally similar records."""
    return (
        f"{sig.opcode}"
        f"|{_length_bucket(sig.payload_length)}"
        f"|{_entropy_band(sig.payload_entropy)}"
        f"|{sig.payload_prefix_hex[:4]}"   # first 2 bytes
    )


# ── cluster dataclass ─────────────────────────────────────────────────────────
@dataclass
class RecordCluster:
    cluster_id: str
    opcode: str
    opcode_int: int
    length_bucket: str
    entropy_band: str
    payload_prefix: str
    member_count: int = 0
    source_files: List[str] = field(default_factory=list)
    record_types_seen: Dict[str, int] = field(default_factory=dict)
    payload_lengths_seen: List[int] = field(default_factory=list)
    entropies: List[float] = field(default_factory=list)
    zero_padding_ratios: List[float] = field(default_factory=list)
    coordinate_bearing_count: int = 0
    text_bearing_count: int = 0
    dominant_byte_patterns: Dict[str, int] = field(default_factory=dict)
    parse_strategies: Dict[str, int] = field(default_factory=dict)
    candidate_evidence: List[str] = field(default_factory=list)

    def add(self, sig: RecordSignature) -> None:
        self.member_count += 1
        if sig.source_file not in self.source_files:
            self.source_files.append(sig.source_file)
        self.record_types_seen[sig.record_type] = self.record_types_seen.get(sig.record_type, 0) + 1
        self.payload_lengths_seen.append(sig.payload_length)
        self.entropies.append(sig.payload_entropy)
        self.zero_padding_ratios.append(sig.zero_padding_ratio)
        if sig.has_coordinate_candidates:
            self.coordinate_bearing_count += 1
        if sig.has_text_candidates:
            self.text_bearing_count += 1
        if sig.repeated_byte_pattern:
            self.dominant_byte_patterns[sig.repeated_byte_pattern] = (
                self.dominant_byte_patterns.get(sig.repeated_byte_pattern, 0) + 1
            )
        self.parse_strategies[sig.parse_strategy] = (
            self.parse_strategies.get(sig.parse_strategy, 0) + 1
        )

    def finalise(self) -> None:
        """Compute derived evidence tags after all members added."""
        self.candidate_evidence = _candidate_evidence(self)

    def to_dict(self) -> Dict[str, Any]:
        n = self.member_count or 1
        return {
            "cluster_id": self.cluster_id,
            "opcode": self.opcode,
            "opcode_int": self.opcode_int,
            "length_bucket": self.length_bucket,
            "entropy_band": self.entropy_band,
            "payload_prefix": self.payload_prefix,
            "member_count": self.member_count,
            "file_count": len(self.source_files),
            "source_files": sorted(self.source_files),
            "record_types_seen": self.record_types_seen,
            "payload_length_min": min(self.payload_lengths_seen) if self.payload_lengths_seen else 0,
            "payload_length_max": max(self.payload_lengths_seen) if self.payload_lengths_seen else 0,
            "payload_length_mean": round(sum(self.payload_lengths_seen) / n, 2),
            "entropy_mean": round(sum(self.entropies) / n, 4),
            "zero_padding_ratio_mean": round(sum(self.zero_padding_ratios) / n, 4),
            "coordinate_bearing_count": self.coordinate_bearing_count,
            "text_bearing_count": self.text_bearing_count,
            "dominant_byte_patterns": self.dominant_byte_patterns,
            "parse_strategies": self.parse_strategies,
            "candidate_evidence": self.candidate_evidence,
        }


def _candidate_evidence(cluster: RecordCluster) -> List[str]:
    """Attach factual structural observations — never semantic conclusions."""
    evidence: List[str] = []
    n = cluster.member_count or 1

    coord_ratio = cluster.coordinate_bearing_count / n
    text_ratio = cluster.text_bearing_count / n
    zero_ratio_mean = sum(cluster.zero_padding_ratios) / n

    if coord_ratio >= 0.60:
        evidence.append(f"coordinate_candidates_in_{round(coord_ratio * 100)}pct_of_members")
    if text_ratio >= 0.40:
        evidence.append(f"text_candidates_in_{round(text_ratio * 100)}pct_of_members")
    if zero_ratio_mean >= 0.50:
        evidence.append("high_zero_padding_ratio")
    if cluster.entropy_band in ("flat", "low"):
        evidence.append("low_entropy_payload")
    if cluster.entropy_band in ("high", "near_random"):
        evidence.append("high_entropy_payload")
    if len(cluster.source_files) >= 3:
        evidence.append("present_in_multiple_files")
    if cluster.dominant_byte_patterns:
        evidence.append("dominant_byte_pattern_observed")
    return evidence


# ── build clusters ────────────────────────────────────────────────────────────
def build_clusters(signatures: List[RecordSignature]) -> Dict[str, RecordCluster]:
    clusters: Dict[str, RecordCluster] = {}
    for sig in signatures:
        key = cluster_key(sig)
        if key not in clusters:
            clusters[key] = RecordCluster(
                cluster_id=key,
                opcode=sig.opcode,
                opcode_int=sig.opcode_int,
                length_bucket=_length_bucket(sig.payload_length),
                entropy_band=_entropy_band(sig.payload_entropy),
                payload_prefix=sig.payload_prefix_hex[:4],
            )
        clusters[key].add(sig)
    for cluster in clusters.values():
        cluster.finalise()
    return clusters
