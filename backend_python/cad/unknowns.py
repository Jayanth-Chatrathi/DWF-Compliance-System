"""UNKNOWN entity analyzer for Phase 13.5.

Examines all UNKNOWN-classified entities from a cad_model.json, groups them
by structural characteristics, and proposes candidate categories.

Does NOT convert any entity.  All output is descriptive evidence only.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ── geometry complexity buckets ───────────────────────────────────────────────
def _complexity_bucket(entity: Dict[str, Any]) -> str:
    geo = entity.get("geometry") or {}
    points = geo.get("points") or []
    if points:
        n = len(points)
        if n <= 2:
            return "simple"
        if n <= 8:
            return "medium"
        return "complex"
    if geo.get("start") and geo.get("end"):
        return "simple"
    if geo.get("position"):
        return "pointlike"
    return "none"


# ── bounding-box aspect ratio ─────────────────────────────────────────────────
def _aspect(bb: Optional[Dict[str, Any]]) -> Optional[float]:
    if not bb:
        return None
    w = bb.get("width", 0)
    h = bb.get("height", 0)
    if min(w, h) == 0:
        return None
    return round(max(w, h) / min(w, h), 2)


# ── candidate rules ───────────────────────────────────────────────────────────
# Each rule: (label, test_fn(entity) -> bool, base_confidence)
def _candidate_rules(entity: Dict[str, Any]) -> List[Dict[str, Any]]:
    candidates = []
    ptype = entity.get("primitive_type", "UNKNOWN")
    bb    = entity.get("bounding_box")
    geo   = entity.get("geometry") or {}
    asp   = _aspect(bb)
    pts   = geo.get("points", [])
    non_zero_pts = [p for p in pts if p != [0.0, 0.0]]

    # BLOCK: compact bounding box, polyline-like structure
    if bb and bb.get("width", 0) < 5000 and bb.get("height", 0) < 5000 and ptype == "POLYLINE":
        candidates.append({"category": "BLOCK", "confidence": 0.55,
                            "evidence": ["compact_bounding_box", "polyline_primitive"]})

    # ARC: polyline with 3-8 non-zero points in small bounding box and non-unit aspect
    if ptype == "POLYLINE" and 3 <= len(non_zero_pts) <= 8:
        if asp and 0.5 < asp < 3.0:
            candidates.append({"category": "ARC", "confidence": 0.48,
                                "evidence": ["few_polyline_points", "moderate_aspect_ratio"]})

    # CIRCLE: polyline with square bounding box (asp ≈ 1)
    if ptype == "POLYLINE" and asp and asp < 1.3:
        if bb and bb.get("width", 0) > 0:
            candidates.append({"category": "CIRCLE", "confidence": 0.50,
                                "evidence": ["square_bounding_box", "polyline_primitive"]})

    # HATCH: line primitive with short payload, zero coordinates
    if ptype == "LINE" and geo.get("start") == [0.0, 0.0] and geo.get("end") == [0.0, 0.0]:
        candidates.append({"category": "HATCH", "confidence": 0.40,
                            "evidence": ["zero_coordinate_line", "likely_style_record"]})

    # LEADER: polyline with few points and nearby text marker
    if ptype == "POLYLINE" and 2 <= len(non_zero_pts) <= 4 and (geo.get("text") or entity.get("text_content")):
        candidates.append({"category": "LEADER", "confidence": 0.42,
                            "evidence": ["short_polyline", "has_attached_text"]})

    # ATTRIBUTE / STYLE record: little geometry and unknown primitive type
    if _complexity_bucket(entity) in {"none", "pointlike"} and ptype == "UNKNOWN":
        candidates.append({"category": "ATTRIBUTE_OR_STYLE", "confidence": 0.45,
                            "evidence": ["minimal_geometry", "no_primary_shape"]})

    return candidates


@dataclass
class UnknownCluster:
    cluster_id: str
    primitive_type: str
    complexity_bucket: str
    member_count: int
    layer_counts: Dict[str, int]
    top_source_refs: List[str]
    candidate_categories: List[Dict[str, Any]]
    evidence: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cluster_id": self.cluster_id,
            "primitive_type": self.primitive_type,
            "complexity_bucket": self.complexity_bucket,
            "member_count": self.member_count,
            "layer_counts": self.layer_counts,
            "top_source_refs": self.top_source_refs,
            "candidate_categories": self.candidate_categories,
            "evidence": self.evidence,
        }


@dataclass
class UnknownAnalysisReport:
    total_unknown: int
    source_files: int
    primitive_distribution: Dict[str, int]
    complexity_distribution: Dict[str, int]
    top_layers: List[Dict[str, Any]]
    clusters: List[UnknownCluster]
    candidate_categories: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_unknown": self.total_unknown,
            "source_files": self.source_files,
            "primitive_distribution": self.primitive_distribution,
            "complexity_distribution": self.complexity_distribution,
            "top_layers": self.top_layers,
            "clusters": [c.to_dict() for c in self.clusters],
            "candidate_categories": self.candidate_categories,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")

    def to_text(self) -> str:
        lines = [
            "UNKNOWN Entity Analysis",
            "=======================",
            f"Total UNKNOWN: {self.total_unknown}",
            f"Source files: {self.source_files}",
            "",
            "Primitive type distribution:",
        ]
        for ptype, count in sorted(self.primitive_distribution.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"  {ptype}: {count}")
        lines += ["", "Top layers for UNKNOWN entities:"]
        for item in self.top_layers[:10]:
            lines.append(f"  {item['name']}: {item['count']}")
        lines += ["", "Candidate categories:"]
        for cat in self.candidate_categories:
            lines.append(f"  {cat['category']}: {cat['count']} entities, confidence={cat['confidence']:.2f}")
        return "\n".join(lines)


def analyze_unknowns(cad_model: Dict[str, Any]) -> UnknownAnalysisReport:
    """Analyze UNKNOWN entities across all documents in a CAD model."""
    all_unknowns: List[Dict[str, Any]] = []
    source_files = 0

    for doc in cad_model.get("documents", [cad_model]):
        source_files += 1
        # Collect entities that are UNKNOWN at the CAD level
        for entity in doc.get("unknown_entities", []):
            all_unknowns.append(entity)

    total = len(all_unknowns)

    # ── distribution stats ────────────────────────────────────────────────────
    ptype_counts: Counter[str] = Counter(e.get("primitive_type", "UNKNOWN") for e in all_unknowns)
    complexity_counts: Counter[str]  = Counter(_complexity_bucket(e) for e in all_unknowns)
    layer_counts: Counter[str] = Counter(e.get("layer") or "0" for e in all_unknowns)

    top_layers = [{"name": name, "count": count}
                  for name, count in layer_counts.most_common(20)]

    # ── cluster by (primitive_type, complexity_bucket) ─────────────────────────
    group_map: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for entity in all_unknowns:
        key = (entity.get("primitive_type", "UNKNOWN"),
               _complexity_bucket(entity))
        group_map[key].append(entity)

    clusters: List[UnknownCluster] = []
    category_acc: Counter[str] = Counter()
    category_conf: Dict[str, float] = {}

    for (ptype, cbucket), members in sorted(group_map.items(), key=lambda x: len(x[1]), reverse=True):
        # Aggregate candidates across members
        cat_counter: Counter[str] = Counter()
        cat_conf_acc: Dict[str, List[float]] = defaultdict(list)
        evidence_set: List[str] = [f"primitive_type_{ptype}", f"complexity_bucket_{cbucket}"]
        layer_c: Counter[str] = Counter()
        source_ref_c: Counter[str] = Counter()

        for e in members:
            layer_c[e.get("layer") or "0"] += 1
            source_ref = str(e.get("source_entity_ref") or "unknown")
            source_ref_c[source_ref] += 1
            for cand in _candidate_rules(e):
                cat = cand["category"]
                cat_counter[cat] += 1
                cat_conf_acc[cat].append(cand["confidence"])

        candidate_cats = [
            {
                "category": cat,
                "count": count,
                "confidence": round(sum(cat_conf_acc[cat]) / len(cat_conf_acc[cat]), 3),
            }
            for cat, count in cat_counter.most_common(3)
        ]

        for c in candidate_cats:
            category_acc[c["category"]] += c["count"]
            old_conf = category_conf.get(c["category"], c["confidence"])
            category_conf[c["category"]] = max(old_conf, c["confidence"])

        clusters.append(UnknownCluster(
            cluster_id=f"{ptype}_{cbucket}",
            primitive_type=ptype,
            complexity_bucket=cbucket,
            member_count=len(members),
            layer_counts=dict(layer_c.most_common(5)),
            top_source_refs=[ref for ref, _ in source_ref_c.most_common(5)],
            candidate_categories=candidate_cats,
            evidence=evidence_set,
        ))

    global_candidates = [
        {"category": cat, "count": count, "confidence": category_conf.get(cat, 0.0)}
        for cat, count in category_acc.most_common(10)
    ]

    return UnknownAnalysisReport(
        total_unknown=total,
        source_files=source_files,
        primitive_distribution=dict(ptype_counts.most_common()),
        complexity_distribution=dict(complexity_counts.most_common()),
        top_layers=top_layers,
        clusters=clusters,
        candidate_categories=global_candidates,
    )
