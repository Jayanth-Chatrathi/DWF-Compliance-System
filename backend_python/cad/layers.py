"""Layer purpose inference for Phase 13 CAD knowledge model.

Layer names in DWF/DWG files often follow naming conventions
(e.g. A-WALL, S-GRID, E-LITE) but are not guaranteed.  This module
infers probable layer purposes from naming patterns and entity statistics.
Inference is conservative: uncertain layers are tagged as UNKNOWN.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# ── layer purpose vocabulary ─────────────────────────────────────────────────

class LayerPurpose:
    WALL       = "WALL"
    DOOR       = "DOOR"
    WINDOW     = "WINDOW"
    ROOM       = "ROOM"
    DIMENSION  = "DIMENSION"
    ANNOTATION = "ANNOTATION"
    GRID       = "GRID"
    STRUCTURE  = "STRUCTURE"
    ELECTRICAL = "ELECTRICAL"
    PLUMBING   = "PLUMBING"
    MECHANICAL = "MECHANICAL"
    TITLEBLOCK = "TITLEBLOCK"
    UNKNOWN    = "UNKNOWN"


# ── name-based heuristics ─────────────────────────────────────────────────────
# Patterns: (compiled regex, purpose, confidence)
_NAME_RULES: List[Tuple[re.Pattern[str], str, float]] = [
    (re.compile(r"\bwall\b",           re.I), LayerPurpose.WALL,       0.85),
    (re.compile(r"\bA[-_]?WALL\b",     re.I), LayerPurpose.WALL,       0.92),
    (re.compile(r"\bdoor\b",           re.I), LayerPurpose.DOOR,       0.85),
    (re.compile(r"\bA[-_]?DOOR\b",     re.I), LayerPurpose.DOOR,       0.92),
    (re.compile(r"\bwind?ow\b",        re.I), LayerPurpose.WINDOW,     0.85),
    (re.compile(r"\bA[-_]?GLAZ\b",     re.I), LayerPurpose.WINDOW,     0.90),
    (re.compile(r"\broom\b",           re.I), LayerPurpose.ROOM,       0.80),
    (re.compile(r"\barea\b",           re.I), LayerPurpose.ROOM,       0.60),
    (re.compile(r"\bdim\b",            re.I), LayerPurpose.DIMENSION,  0.82),
    (re.compile(r"\bA[-_]?ANNO\b",     re.I), LayerPurpose.ANNOTATION, 0.88),
    (re.compile(r"\btext\b",           re.I), LayerPurpose.ANNOTATION, 0.70),
    (re.compile(r"\bgrid\b",           re.I), LayerPurpose.GRID,       0.85),
    (re.compile(r"\bS[-_]?GRID\b",     re.I), LayerPurpose.GRID,       0.92),
    (re.compile(r"\bcolumn\b",         re.I), LayerPurpose.STRUCTURE,  0.80),
    (re.compile(r"\bslab\b",           re.I), LayerPurpose.STRUCTURE,  0.80),
    (re.compile(r"\bbeam\b",           re.I), LayerPurpose.STRUCTURE,  0.82),
    (re.compile(r"\bS[-_]?",           re.I), LayerPurpose.STRUCTURE,  0.55),
    (re.compile(r"\belec\b",           re.I), LayerPurpose.ELECTRICAL, 0.80),
    (re.compile(r"\bE[-_]?",           re.I), LayerPurpose.ELECTRICAL, 0.52),
    (re.compile(r"\bpipe\b",           re.I), LayerPurpose.PLUMBING,   0.80),
    (re.compile(r"\bplumb\b",          re.I), LayerPurpose.PLUMBING,   0.82),
    (re.compile(r"\bmech\b",           re.I), LayerPurpose.MECHANICAL, 0.80),
    (re.compile(r"\bHVAC\b",           re.I), LayerPurpose.MECHANICAL, 0.85),
    (re.compile(r"\btitle\b",          re.I), LayerPurpose.TITLEBLOCK, 0.82),
    (re.compile(r"\bborder\b",         re.I), LayerPurpose.TITLEBLOCK, 0.72),
]


@dataclass
class LayerInfo:
    name: str
    purpose: str
    confidence: float
    evidence: List[str]
    entity_count: int = 0
    primitive_type_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "purpose": self.purpose,
            "confidence": round(self.confidence, 4),
            "evidence": self.evidence,
            "entity_count": self.entity_count,
            "primitive_type_counts": self.primitive_type_counts,
        }


def infer_layer_purpose(layer_name: str) -> Tuple[str, float, List[str]]:
    """Return (purpose, confidence, evidence_list) from a layer name alone."""
    if not layer_name or layer_name.strip() == "0":
        return LayerPurpose.UNKNOWN, 0.0, ["no_layer_name"]

    evidence: List[str] = [f"layer_name={layer_name!r}"]
    best_purpose = LayerPurpose.UNKNOWN
    best_conf = 0.0

    for pattern, purpose, conf in _NAME_RULES:
        if pattern.search(layer_name):
            if conf > best_conf:
                best_conf = conf
                best_purpose = purpose
                evidence.append(f"name_matches_{purpose.lower()}_pattern")

    return best_purpose, best_conf, evidence


def build_layer_table(entities: List[Dict[str, Any]]) -> Dict[str, LayerInfo]:
    """Aggregate entity statistics per layer and return a layer info table."""
    table: Dict[str, LayerInfo] = {}
    for entity in entities:
        layer_name: str = entity.get("layer") or "0"
        if layer_name not in table:
            purpose, conf, evidence = infer_layer_purpose(layer_name)
            table[layer_name] = LayerInfo(
                name=layer_name,
                purpose=purpose,
                confidence=conf,
                evidence=evidence,
            )
        info = table[layer_name]
        info.entity_count += 1
        ptype = entity.get("primitive_type", "UNKNOWN")
        info.primitive_type_counts[ptype] = info.primitive_type_counts.get(ptype, 0) + 1

    return table
