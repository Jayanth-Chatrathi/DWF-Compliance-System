"""Aggregate decoded W2D documents into a corpus for pattern discovery."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .clustering import RecordCluster, build_clusters
from .signatures import RecordSignature, signatures_from_document


@dataclass
class CorpusStats:
    document_count: int = 0
    total_records: int = 0
    opcode_frequency: Dict[str, int] = field(default_factory=dict)
    opcode_file_presence: Dict[str, List[str]] = field(default_factory=dict)
    record_type_counts: Dict[str, int] = field(default_factory=dict)
    length_distribution: Dict[str, int] = field(default_factory=dict)   # bucket -> count
    cross_file_opcodes: Dict[str, int] = field(default_factory=dict)     # opcode -> file count
    all_signatures: List[RecordSignature] = field(default_factory=list)
    clusters: Dict[str, RecordCluster] = field(default_factory=dict)

    def ingest(self, doc: Dict[str, Any]) -> None:
        self.document_count += 1
        sigs = signatures_from_document(doc)
        self.total_records += len(sigs)
        self.all_signatures.extend(sigs)

        opcodes_seen_this_doc: set[str] = set()
        for sig in sigs:
            # opcode frequency
            self.opcode_frequency[sig.opcode] = self.opcode_frequency.get(sig.opcode, 0) + 1
            # file presence per opcode
            if sig.opcode not in self.opcode_file_presence:
                self.opcode_file_presence[sig.opcode] = []
            if sig.source_file not in self.opcode_file_presence[sig.opcode]:
                self.opcode_file_presence[sig.opcode].append(sig.source_file)
            opcodes_seen_this_doc.add(sig.opcode)
            # record type
            self.record_type_counts[sig.record_type] = self.record_type_counts.get(sig.record_type, 0) + 1
            # length bucket
            bucket = _length_bucket(sig.payload_length)
            self.length_distribution[bucket] = self.length_distribution.get(bucket, 0) + 1

        for opcode in opcodes_seen_this_doc:
            self.cross_file_opcodes[opcode] = self.cross_file_opcodes.get(opcode, 0) + 1

    def finalise(self) -> None:
        self.clusters = build_clusters(self.all_signatures)


def _length_bucket(length: int) -> str:
    for boundary in (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 256, 512):
        if length <= boundary:
            return str(boundary)
    return "large"


def load_decoded_documents(folder: str) -> List[Dict[str, Any]]:
    """Recursively find and load all decoded_w2d.json files under folder."""
    root = Path(folder)
    docs: List[Dict[str, Any]] = []
    for path in sorted(root.rglob("decoded_w2d*.json")):
        try:
            docs.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return docs


def build_corpus(decoded_docs: List[Dict[str, Any]]) -> CorpusStats:
    stats = CorpusStats()
    for doc in decoded_docs:
        stats.ingest(doc)
    stats.finalise()
    return stats
