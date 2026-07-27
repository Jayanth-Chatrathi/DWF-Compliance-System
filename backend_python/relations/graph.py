"""Relation graph structures for Phase 18."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Set, Tuple


@dataclass
class RelationEdge:
    entity_a: str
    entity_b: str
    relation_type: str
    confidence: float
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["confidence"] = round(float(self.confidence), 6)
        return payload


class RelationGraph:
    def __init__(self) -> None:
        self._edges: List[RelationEdge] = []
        self._edge_keys: Set[Tuple[str, str, str]] = set()

    def add_edge(self, edge: RelationEdge) -> bool:
        rel = str(edge.relation_type).upper()
        a = str(edge.entity_a)
        b = str(edge.entity_b)
        key = self._key(a, b, rel)
        if key in self._edge_keys:
            return False
        self._edge_keys.add(key)
        self._edges.append(
            RelationEdge(
                entity_a=a,
                entity_b=b,
                relation_type=rel,
                confidence=edge.confidence,
                evidence=list(edge.evidence),
            )
        )
        return True

    def has_edge(self, entity_a: str, entity_b: str, relation_type: str) -> bool:
        key = self._key(str(entity_a), str(entity_b), str(relation_type).upper())
        return key in self._edge_keys

    def _key(self, a: str, b: str, relation_type: str) -> Tuple[str, str, str]:
        if relation_type == "CONTAINS":
            return (a, b, relation_type)
        left, right = (a, b) if a <= b else (b, a)
        return (left, right, relation_type)

    def edges(self) -> List[RelationEdge]:
        return list(self._edges)

    def edge_count(self) -> int:
        return len(self._edges)

    def edge_keys_snapshot(self) -> Set[Tuple[str, str, str]]:
        return set(self._edge_keys)

    def to_dict(self, benchmarks: Dict[str, Any] | None = None) -> Dict[str, Any]:
        # Sorted by a stable key rather than emitted in append order: append order
        # depends on candidate-scan order upstream (spatial index queries), which - even
        # with the sorted-candidate fix in spatial/index.py - is one more indirection than
        # this needs. Sorting the final list here is the cheapest, most bulletproof
        # guarantee of byte-identical relation_graph.json across repeated runs, independent
        # of any indexing/traversal detail upstream, current or future.
        ordered = sorted(self._edges, key=lambda e: (e.entity_a, e.entity_b, e.relation_type))
        return {
            "edge_count": len(self._edges),
            "edges": [edge.to_dict() for edge in ordered],
            "benchmarks": dict(benchmarks or {}),
        }
