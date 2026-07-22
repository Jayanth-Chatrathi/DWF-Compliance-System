"""CAD knowledge model assembler — Phase 13 / 13.5.

Orchestrates:
    dxf_semantic.json
      ↓  EntityClassifier
      ↓  TopologyReport
      ↓  RoomCandidate[]
      ↓  LayerTable
      ↓  EvidenceStore        (Phase 13.5)
  → CADKnowledgeModel
  → cad_model.json
"""

from __future__ import annotations

import json
import math as _math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .classifier import EntityClassifier
from .entities import (
    Arc, Block, Circle, Door, Group, Hatch, Leader,
    Room, Symbol, TextLabel, Wall, Window,
)
from .evidence import EvidenceRecord, EvidenceStore
from .layers import build_layer_table
from .models import BoundingBox, CADEntity, CADEntityType
from .spatial import bbox_from_points, detect_room_candidates, find_connected_lines
from .topology import TopologyReport, analyse_topology


ProgressCallback = Callable[[str, Dict[str, Any]], None]


_PRIMITIVE_TYPE_MAP = {
    "LWPOLYLINE": "POLYLINE",
    "MTEXT": "TEXT",
    "INSERT": "BLOCK",
}


# ── per-document knowledge model ──────────────────────────────────────────────

@dataclass
class CADDocument:
    source_file: str
    entity_count: int
    type_counts: Dict[str, int]
    layer_table: Dict[str, Any]
    walls: List[Wall]
    doors: List[Door]
    windows: List[Window]
    rooms: List[Room]
    symbols: List[Symbol]
    text_labels: List[TextLabel]
    arcs: List[Arc]
    circles: List[Circle]
    blocks: List[Block]
    hatches: List[Hatch]
    leaders: List[Leader]
    unknown_entities: List[CADEntity]
    topology: TopologyReport
    room_candidates: List[Dict[str, Any]]
    line_groups: List[Dict[str, Any]]
    evidence_records: List[Dict[str, Any]]
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "entity_count": self.entity_count,
            "type_counts": self.type_counts,
            "layer_table": self.layer_table,
            "wall_count":    len(self.walls),
            "door_count":    len(self.doors),
            "window_count":  len(self.windows),
            "room_count":    len(self.rooms),
            "symbol_count":  len(self.symbols),
            "text_label_count": len(self.text_labels),
            "arc_count":     len(self.arcs),
            "circle_count":  len(self.circles),
            "block_count":   len(self.blocks),
            "hatch_count":   len(self.hatches),
            "leader_count":  len(self.leaders),
            "unknown_count": len(self.unknown_entities),
            "walls":     [w.to_dict() for w in self.walls],
            "doors":     [d.to_dict() for d in self.doors],
            "windows":   [w.to_dict() for w in self.windows],
            "rooms":     [r.to_dict() for r in self.rooms],
            "symbols":   [s.to_dict() for s in self.symbols],
            "text_labels": [t.to_dict() for t in self.text_labels],
            "arcs":      [a.to_dict() for a in self.arcs],
            "circles":   [c.to_dict() for c in self.circles],
            "blocks":    [b.to_dict() for b in self.blocks],
            "hatches":   [h.to_dict() for h in self.hatches],
            "leaders":   [l.to_dict() for l in self.leaders],
            "unknown_entities": [e.to_dict() for e in self.unknown_entities],
            "topology":  self.topology.to_dict(),
            "room_candidates": self.room_candidates,
            "line_groups":     self.line_groups,
            "evidence_records": self.evidence_records,
            "warnings":        self.warnings,
        }


@dataclass
class CADKnowledgeModel:
    source_folder: str
    document_count: int
    total_entities: int
    global_type_counts: Dict[str, int]
    documents: List[CADDocument]
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_folder": self.source_folder,
            "document_count": self.document_count,
            "total_entities": self.total_entities,
            "global_type_counts": self.global_type_counts,
            "documents": [d.to_dict() for d in self.documents],
            "warnings": self.warnings,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")


# ── builder ───────────────────────────────────────────────────────────────────

class KnowledgeBuilder:
    def __init__(self, wall_length_min: float = 200.0, domain_profile: str = "building") -> None:
        self._wall_min = wall_length_min
        self._domain_profile = domain_profile

    def build_from_file(self, semantic_json_path: str) -> CADKnowledgeModel:
        data = json.loads(Path(semantic_json_path).read_text(encoding="utf-8"))
        return self.build(data, source_folder=str(Path(semantic_json_path).parent))

    def build(
        self,
        data: Dict[str, Any],
        source_folder: str = "",
        progress_callback: Optional[ProgressCallback] = None,
    ) -> CADKnowledgeModel:
        docs_raw: List[Dict[str, Any]] = data.get("documents", [])
        if not docs_raw:
            # Single-document format
            docs_raw = [data]

        cad_docs: List[CADDocument] = [
            self._process_document(d, progress_callback=progress_callback) for d in docs_raw
        ]
        global_counts: Dict[str, int] = Counter()
        total = 0
        for doc in cad_docs:
            for k, v in doc.type_counts.items():
                global_counts[k] = global_counts.get(k, 0) + v
            total += doc.entity_count

        return CADKnowledgeModel(
            source_folder=source_folder,
            document_count=len(cad_docs),
            total_entities=total,
            global_type_counts=dict(global_counts),
            documents=cad_docs,
        )

    # ── document-level processing ─────────────────────────────────────────────

    def _process_document(
        self,
        doc: Dict[str, Any],
        progress_callback: Optional[ProgressCallback] = None,
    ) -> CADDocument:
        source_file: str = doc.get("file") or doc.get("source_file", "unknown")
        raw_entities: List[Dict[str, Any]] = doc.get("entities", [])
        warnings: List[str] = []

        layer_table_obj = build_layer_table(raw_entities)
        layer_table = {k: v.to_dict() for k, v in layer_table_obj.items()}

        classifier = EntityClassifier(
            layer_table=layer_table_obj,
            wall_length_min=self._wall_min,
            domain_profile=self._domain_profile,
        )
        evidence_store = EvidenceStore()
        cad_entities: List[CADEntity] = []

        for idx, raw in enumerate(raw_entities):
            entity = self._make_cad_entity(raw, source_file, idx, classifier)
            cad_entities.append(entity)
            evidence_store.add(EvidenceRecord(
                entity_id=entity.entity_id,
                predicted_type=entity.cad_type.value,
                confidence=entity.confidence,
                evidence=list(entity.evidence),
            ))

        walls:       List[Wall]       = []
        doors:       List[Door]       = []
        windows:     List[Window]     = []
        rooms:       List[Room]       = []
        symbols:     List[Symbol]     = []
        text_labels: List[TextLabel]  = []
        arcs:        List[Arc]        = []
        circles:     List[Circle]     = []
        blocks:      List[Block]      = []
        hatches:     List[Hatch]      = []
        leaders:     List[Leader]     = []
        unknown:     List[CADEntity]  = []
        polyline_dicts: List[Dict[str, Any]] = []
        line_dicts:     List[Dict[str, Any]] = []

        for entity in cad_entities:
            e_dict = entity.to_dict()
            t = entity.cad_type
            geo = entity.geometry or {}

            if t == CADEntityType.WALL:
                if entity.primitive_type == "LINE":
                    walls.append(Wall.from_cad_entity(entity))
                    line_dicts.append(e_dict)
                else:
                    pts = (geo.get("points") or [])[:2]
                    start = pts[0] if pts else [0.0, 0.0]
                    end   = pts[1] if len(pts) > 1 else [0.0, 0.0]
                    walls.append(Wall(
                        entity_id=entity.entity_id, start=start, end=end, length=0.0,
                        thickness=None, bounding_box=entity.bounding_box,
                        confidence=entity.confidence, evidence=list(entity.evidence),
                        source_entities=[entity.entity_id], layer=entity.layer,
                    ))
            elif t == CADEntityType.DOOR:
                pos = geo.get("position") or (geo.get("points") or [[0.0, 0.0]])[0]
                bb = entity.bounding_box
                doors.append(Door(
                    entity_id=entity.entity_id, position=pos,
                    width=bb.width if bb else None, bounding_box=bb,
                    confidence=entity.confidence, evidence=list(entity.evidence),
                    source_entities=[entity.entity_id], layer=entity.layer,
                ))
            elif t == CADEntityType.WINDOW:
                pos = geo.get("position") or (geo.get("points") or [[0.0, 0.0]])[0]
                bb = entity.bounding_box
                windows.append(Window(
                    entity_id=entity.entity_id, position=pos,
                    width=bb.width if bb else None, bounding_box=bb,
                    confidence=entity.confidence, evidence=list(entity.evidence),
                    source_entities=[entity.entity_id], layer=entity.layer,
                ))
            elif t == CADEntityType.ROOM:
                pts = geo.get("points", [])
                area = _shoelace_area(pts)
                rooms.append(Room(
                    entity_id=entity.entity_id, boundary_points=pts, area=area,
                    bounding_box=entity.bounding_box, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    label=entity.text_content, layer=entity.layer,
                ))
                polyline_dicts.append(e_dict)
            elif t == CADEntityType.SYMBOL:
                pos = (geo.get("points") or [[0.0, 0.0]])[0]
                symbols.append(Symbol(
                    entity_id=entity.entity_id, position=pos,
                    bounding_box=entity.bounding_box, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    layer=entity.layer,
                ))
            elif t in (CADEntityType.TEXT, CADEntityType.DIMENSION):
                pos = geo.get("position", [0.0, 0.0])
                txt = entity.text_content or geo.get("text", "")
                text_labels.append(TextLabel(
                    entity_id=entity.entity_id, text_content=txt, position=pos,
                    confidence=entity.confidence, evidence=list(entity.evidence),
                    source_entities=[entity.entity_id], layer=entity.layer,
                ))
            elif t == CADEntityType.ARC:
                bb = entity.bounding_box
                cx = bb.center[0] if bb else 0.0
                cy = bb.center[1] if bb else 0.0
                radius = (bb.width + bb.height) / 4 if bb else None
                arcs.append(Arc(
                    entity_id=entity.entity_id, center=[cx, cy], radius=radius,
                    bounding_box=bb, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    layer=entity.layer,
                ))
            elif t == CADEntityType.CIRCLE:
                bb = entity.bounding_box
                cx = bb.center[0] if bb else 0.0
                cy = bb.center[1] if bb else 0.0
                radius = (bb.width + bb.height) / 4 if bb else None
                circles.append(Circle(
                    entity_id=entity.entity_id, center=[cx, cy], radius=radius,
                    bounding_box=bb, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    layer=entity.layer,
                ))
            elif t == CADEntityType.BLOCK:
                pts = geo.get("points", [])
                pos = pts[0] if pts else [0.0, 0.0]
                blocks.append(Block(
                    entity_id=entity.entity_id, position=pos,
                    bounding_box=entity.bounding_box, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    layer=entity.layer,
                ))
            elif t == CADEntityType.HATCH:
                hatches.append(Hatch(
                    entity_id=entity.entity_id, bounding_box=entity.bounding_box,
                    confidence=entity.confidence, evidence=list(entity.evidence),
                    source_entities=[entity.entity_id], layer=entity.layer,
                ))
            elif t == CADEntityType.LEADER:
                pts = geo.get("points", [])
                leaders.append(Leader(
                    entity_id=entity.entity_id, points=pts,
                    text_content=entity.text_content,
                    bounding_box=entity.bounding_box, confidence=entity.confidence,
                    evidence=list(entity.evidence), source_entities=[entity.entity_id],
                    layer=entity.layer,
                ))
            else:
                unknown.append(entity)
                if entity.primitive_type == "POLYLINE":
                    polyline_dicts.append(e_dict)

        def _heartbeat_adapter(name: str) -> Optional[Callable[[Dict[str, Any]], None]]:
            if progress_callback is None:
                return None
            return lambda details: progress_callback(name, details)

        room_candidates = [rc.to_dict() for rc in detect_room_candidates(polyline_dicts)]
        line_groups     = [
            g.to_dict()
            for g in find_connected_lines(line_dicts, progress_callback=_heartbeat_adapter("Connecting line endpoints"))
        ]
        wall_dicts      = [w.to_dict()  for w in walls]
        topology        = analyse_topology(wall_dicts, progress_callback=_heartbeat_adapter("Analysing wall topology"))
        type_counts     = dict(Counter(e.cad_type.value for e in cad_entities))

        return CADDocument(
            source_file=source_file,
            entity_count=len(cad_entities),
            type_counts=type_counts,
            layer_table=layer_table,
            walls=walls, doors=doors, windows=windows, rooms=rooms,
            symbols=symbols, text_labels=text_labels,
            arcs=arcs, circles=circles, blocks=blocks, hatches=hatches, leaders=leaders,
            unknown_entities=unknown,
            topology=topology,
            room_candidates=room_candidates,
            line_groups=line_groups,
            evidence_records=evidence_store.to_list(),
            warnings=warnings,
        )

    @staticmethod
    def _make_cad_entity(
        raw: Dict[str, Any],
        source_file: str,
        idx: int,
        classifier: EntityClassifier,
    ) -> CADEntity:
        ptype_raw = raw.get("primitive_type") or raw.get("type") or "UNKNOWN"
        ptype = _PRIMITIVE_TYPE_MAP.get(str(ptype_raw).upper(), str(ptype_raw).upper())
        geo    = raw.get("geometry")
        layer  = raw.get("layer")
        source = raw.get("source") or {}
        text_c = (raw.get("text_content") or
                  (geo.get("text") if geo else None))

        bbox: Optional[BoundingBox] = None
        if geo:
            points: List[List[float]] = []
            if geo.get("start"):
                points.append(geo["start"])
            if geo.get("end"):
                points.append(geo["end"])
            if geo.get("points"):
                points.extend(geo["points"])
            if geo.get("position"):
                points.append(geo["position"])
            bbox = bbox_from_points(points)

        enriched = dict(raw)
        enriched["primitive_type"] = ptype
        cad_type, confidence, evidence = classifier.classify(enriched)

        source_ref = (
            raw.get("source_entity_ref")
            or raw.get("source_handle")
            or source.get("handle")
            or raw.get("entity_id")
            or f"{source_file}:{idx}"
        )

        attrs = dict(raw.get("attributes") or raw.get("properties") or {})
        if source:
            attrs["source"] = source
        if raw.get("properties") and "properties" not in attrs:
            attrs["properties"] = raw.get("properties")

        return CADEntity(
            entity_id=f"{source_file}_{idx:05d}",
            source_entity_ref=str(source_ref),
            source_file=source_file,
            primitive_type=ptype,
            cad_type=cad_type,
            confidence=confidence,
            evidence=evidence,
            geometry=geo,
            bounding_box=bbox,
            layer=layer,
            text_content=text_c,
            source_record_index=raw.get("record_index"),
            attributes=attrs,
        )


def _shoelace_area(pts: List[List[float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += pts[i][0] * pts[j][1]
        area -= pts[j][0] * pts[i][1]
    return abs(area) / 2.0
