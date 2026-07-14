"""Corpus-level W2D pattern discovery report.

Converts a CorpusStats object into a structured evidence report.
No opcode semantics are assigned; all labels describe structure only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from .corpus import CorpusStats
from .clustering import RecordCluster


@dataclass
class DiscoveryReport:
    source_folder: str
    document_count: int
    total_records: int
    opcode_frequency: Dict[str, int]
    cross_file_occurrences: List[Dict[str, Any]]   # opcodes seen in >1 file
    record_families: List[Dict[str, Any]]           # all clusters, sorted by member_count
    unknown_clusters: List[Dict[str, Any]]          # clusters where all records are UNKNOWN
    candidate_geometry_families: List[Dict[str, Any]]  # clusters with coord evidence
    record_type_counts: Dict[str, int]
    length_distribution: Dict[str, int]
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_folder": self.source_folder,
            "document_count": self.document_count,
            "total_records": self.total_records,
            "record_type_counts": self.record_type_counts,
            "length_distribution": self.length_distribution,
            "opcode_frequency": dict(
                sorted(self.opcode_frequency.items(), key=lambda item: item[1], reverse=True)
            ),
            "cross_file_occurrences": self.cross_file_occurrences,
            "record_families": self.record_families,
            "unknown_clusters": self.unknown_clusters,
            "candidate_geometry_families": self.candidate_geometry_families,
            "warnings": self.warnings,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")

    def to_text(self) -> str:
        lines = [
            "W2D Corpus Analysis Report",
            "==========================",
            f"Source: {self.source_folder}",
            f"Documents: {self.document_count}",
            f"Total records: {self.total_records}",
            "",
            "Record type breakdown:",
        ]
        for rtype, count in sorted(self.record_type_counts.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"  {rtype}: {count}")

        lines += ["", "Opcode frequency (top 20):"]
        sorted_opcodes = sorted(self.opcode_frequency.items(), key=lambda x: x[1], reverse=True)
        for opcode, count in sorted_opcodes[:20]:
            files = len([c for c in self.cross_file_occurrences if c["opcode"] == opcode])
            lines.append(f"  {opcode}: {count} records")

        lines += ["", f"Record families (clusters): {len(self.record_families)}"]
        lines += [f"Unknown clusters: {len(self.unknown_clusters)}"]
        lines += [f"Candidate geometry families: {len(self.candidate_geometry_families)}"]

        lines += ["", "Cross-file occurrences (top 15):"]
        for item in self.cross_file_occurrences[:15]:
            lines.append(
                f"  {item['opcode']}: {item['total_records']} records across {item['file_count']} files"
            )

        if self.candidate_geometry_families:
            lines += ["", "Candidate geometry families:"]
            for fam in self.candidate_geometry_families[:10]:
                lines.append(
                    f"  cluster={fam['cluster_id']}  members={fam['member_count']}"
                    f"  evidence={fam['candidate_evidence']}"
                )

        if self.warnings:
            lines += ["", "Warnings:"]
            for w in self.warnings:
                lines.append(f"  {w}")

        return "\n".join(lines)

    def to_text_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_text(), encoding="utf-8")


def discover(stats: CorpusStats, source_folder: str) -> DiscoveryReport:
    """Convert a finalised CorpusStats into a DiscoveryReport."""
    warnings: List[str] = []
    if stats.document_count == 0:
        warnings.append("No decoded documents were loaded.")

    # Cross-file occurrences — sorted by file_count desc, then total_records desc
    cross_file: List[Dict[str, Any]] = []
    for opcode, file_count in stats.cross_file_opcodes.items():
        cross_file.append({
            "opcode": opcode,
            "file_count": file_count,
            "total_records": stats.opcode_frequency.get(opcode, 0),
            "files": sorted(stats.opcode_file_presence.get(opcode, [])),
        })
    cross_file.sort(key=lambda x: (x["file_count"], x["total_records"]), reverse=True)

    # Record families — all clusters sorted by member_count
    all_families = sorted(
        [c.to_dict() for c in stats.clusters.values()],
        key=lambda d: d["member_count"],
        reverse=True,
    )

    # Unknown clusters — clusters where 100% of record_types_seen is UNKNOWN
    unknown_clusters = [
        d for d in all_families
        if list(d["record_types_seen"].keys()) == ["UNKNOWN"]
    ]

    # Candidate geometry families — has coordinate evidence
    geo_families = [
        d for d in all_families
        if d["coordinate_bearing_count"] > 0
        or any("coordinate_candidates" in ev for ev in d.get("candidate_evidence", []))
    ]

    return DiscoveryReport(
        source_folder=source_folder,
        document_count=stats.document_count,
        total_records=stats.total_records,
        opcode_frequency=stats.opcode_frequency,
        cross_file_occurrences=cross_file,
        record_families=all_families,
        unknown_clusters=unknown_clusters,
        candidate_geometry_families=geo_families,
        record_type_counts=stats.record_type_counts,
        length_distribution=stats.length_distribution,
        warnings=warnings,
    )
