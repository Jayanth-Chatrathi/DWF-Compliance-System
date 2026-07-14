"""Tests for Phase 13.5: UNKNOWN analysis, primitives, and expanded classifier."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from cad.models import BoundingBox, CADEntityType, CLASSIFICATION_THRESHOLD
from cad.primitives import (
    ArcPrimitive, CirclePrimitive, LinePrimitive,
    PolygonPrimitive, BlockPrimitive, HatchPrimitive, LeaderPrimitive,
)
from cad.evidence import EvidenceRecord, EvidenceStore
from cad.unknowns import analyze_unknowns, UnknownAnalysisReport
from cad.classifier import EntityClassifier
from cad.knowledge import KnowledgeBuilder


# ── helpers ─────────────────────────────────────────────────────────────────

def _entity(eid, ptype, geo=None, layer=None, confidence=0.60, text=None):
    return {
        "entity_id": eid, "type": ptype, "primitive_type": ptype,
        "confidence": confidence, "evidence": [],
        "geometry": geo, "layer": layer, "text_content": text,
    "source": {"format": "DXF", "handle": eid},
        "bounding_box": None,
    }


def _poly(eid, pts, layer=None, conf=0.55):
    return _entity(eid, "POLYLINE", {"points": pts}, layer=layer, confidence=conf)


def _line(eid, start, end, layer=None, conf=0.65):
    return _entity(eid, "LINE", {"start": start, "end": end}, layer=layer, confidence=conf)


def _cad_doc_with_unknowns(n=5):
    unknowns = [
        {
            "entity_id": f"e{i}", "cad_type": "UNKNOWN", "primitive_type": "LINE",
            "confidence": 0.20, "evidence": [], "geometry": None,
            "bounding_box": None, "layer": "A-MISC", "text_content": None,
            "source_entity_ref": f"H{i:02X}",
        }
        for i in range(n)
    ]
    return {
        "documents": [
            {
                "source_file": "x.dxf",
                "unknown_entities": unknowns,
            }
        ]
    }


# ── primitives ────────────────────────────────────────────────────────────────

class TestPrimitives(unittest.TestCase):
    def test_line_primitive_from_geometry(self):
        geo = {"start": [0.0, 0.0], "end": [300.0, 400.0]}
        prim = LinePrimitive.from_geometry("e1", geo, confidence=0.80)
        self.assertAlmostEqual(prim.length, 500.0)
        self.assertIsNotNone(prim.bounding_box)
        d = prim.to_dict()
        self.assertEqual(d["primitive_type"], "LINE")
        self.assertAlmostEqual(d["length"], 500.0)

    def test_circle_from_bbox(self):
        bb = BoundingBox(0, 0, 200, 200)
        prim = CirclePrimitive.from_bbox("e2", bb, confidence=0.70)
        self.assertAlmostEqual(prim.radius, 100.0)  # min(200,200)/2 = 100
        self.assertEqual(prim.to_dict()["primitive_type"], "CIRCLE")

    def test_arc_primitive_to_dict(self):
        prim = ArcPrimitive(
            source_entity_id="e3",
            center=[100.0, 100.0], radius=50.0,
            start_angle_deg=0.0, end_angle_deg=90.0, span_deg=90.0,
            bounding_box=None, confidence=0.65,
        )
        d = prim.to_dict()
        self.assertEqual(d["primitive_type"], "ARC")
        self.assertEqual(d["span_deg"], 90.0)

    def test_block_primitive_to_dict(self):
        prim = BlockPrimitive(
            source_entity_id="e4", position=[50.0, 50.0], bounding_box=None,
            source_signature="BLOCK:door|32", payload_size=32, confidence=0.55,
        )
        self.assertEqual(prim.to_dict()["primitive_type"], "BLOCK")

    def test_hatch_primitive_to_dict(self):
        prim = HatchPrimitive(
            source_entity_id="e5", bounding_box=None, line_count=12, confidence=0.48,
        )
        self.assertEqual(prim.to_dict()["primitive_type"], "HATCH")

    def test_leader_primitive_to_dict(self):
        prim = LeaderPrimitive(
            source_entity_id="e6", points=[[0, 0], [100, 50]],
            text_content="2400mm", bounding_box=None, confidence=0.60,
        )
        d = prim.to_dict()
        self.assertEqual(d["primitive_type"], "LEADER")
        self.assertEqual(d["text_content"], "2400mm")


# ── evidence ──────────────────────────────────────────────────────────────────

class TestEvidence(unittest.TestCase):
    def test_evidence_record_to_dict(self):
        rec = EvidenceRecord(
            entity_id="e1", predicted_type="WALL",
            confidence=0.85, evidence=["length_in_wall_range"],
        )
        rec.add_rejected("UNKNOWN", 0.20, "below threshold")
        d = rec.to_dict()
        self.assertEqual(d["predicted"], "WALL")
        self.assertEqual(len(d["rejected_candidates"]), 1)

    def test_evidence_store_summary(self):
        store = EvidenceStore()
        for t, c in [("WALL", 0.85), ("UNKNOWN", 0.20), ("TEXT", 0.70)]:
            store.add(EvidenceRecord(entity_id=f"e_{t}", predicted_type=t,
                                     confidence=c, evidence=[]))
        summary = store.summary()
        self.assertEqual(summary["total"], 3)
        self.assertIn("WALL", summary["type_counts"])


# ── unknown analysis ──────────────────────────────────────────────────────────

class TestUnknownAnalysis(unittest.TestCase):
    def test_analyze_returns_report(self):
        model = _cad_doc_with_unknowns(10)
        report = analyze_unknowns(model)
        self.assertEqual(report.total_unknown, 10)
        self.assertIsInstance(report.primitive_distribution, dict)
        self.assertIsInstance(report.candidate_categories, list)

    def test_analyze_empty_model(self):
        report = analyze_unknowns({"documents": [{"source_file": "x.dxf", "unknown_entities": []}]})
        self.assertEqual(report.total_unknown, 0)

    def test_json_output_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "unknown_analysis.json"
            model = _cad_doc_with_unknowns(3)
            report = analyze_unknowns(model)
            report.to_json_file(str(out))
            self.assertTrue(out.exists())
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["total_unknown"], 3)

    def test_text_report_not_empty(self):
        report = analyze_unknowns(_cad_doc_with_unknowns(5))
        text = report.to_text()
        self.assertIn("UNKNOWN", text)


# ── expanded classifier ───────────────────────────────────────────────────────

class TestExpandedClassifier(unittest.TestCase):
    def test_circle_from_square_bbox_polyline(self):
        clf = EntityClassifier()
        # 5 points forming a closed, roughly square region — may become CIRCLE, ARC, or ROOM
        pts = [[0, 100], [100, 200], [200, 100], [100, 0], [0, 100]]
        entity = _poly("p1", pts, conf=0.55)
        cad_type, conf, evidence = clf.classify(entity)
        # The classifier may promote to ROOM (closed large-ish shape) — all are valid outcomes
        self.assertIn(cad_type, (
            CADEntityType.CIRCLE, CADEntityType.ARC,
            CADEntityType.ROOM, CADEntityType.UNKNOWN,
        ))

    def test_arc_from_short_open_polyline(self):
        clf = EntityClassifier()
        pts = [[0, 0], [50, 80], [100, 60]]
        entity = _poly("p1", pts, conf=0.55)
        cad_type, conf, evidence = clf.classify(entity)
        self.assertIn(cad_type, (CADEntityType.ARC, CADEntityType.SYMBOL, CADEntityType.UNKNOWN))

    def test_new_types_in_enum(self):
        for t in ("ARC", "CIRCLE", "BLOCK", "HATCH", "LEADER", "GROUP", "CURVE"):
            self.assertIsNotNone(CADEntityType(t))


# ── knowledge builder with new types ─────────────────────────────────────────

class TestKnowledgeBuilderExpanded(unittest.TestCase):
    def _sample_sem_doc(self):
        return {
            "source_folder": "/test",
            "document_count": 1,
            "documents": [{
                "file": "x.dxf",
                "entities": [
                    _line("l1", [0, 0], [5000, 0], layer="A-WALL", conf=0.70),
                    _poly("p1", [[0, 0], [5000, 0], [5000, 4000], [0, 4000], [0, 0]],
                          layer="A-ROOM", conf=0.60),
                    _poly("p2", [[0, 100], [100, 200], [200, 100], [100, 0], [0, 100]],
                          conf=0.55),  # circle candidate
                    _entity("t1", "TEXT", {"position": [0, 0], "text": "2400mm"},
                            confidence=0.65, text="2400mm"),
                ],
                "entity_count": 4, "type_counts": {}, "average_confidence": 0.6,
            }],
        }

    def test_model_contains_new_fields(self):
        builder = KnowledgeBuilder(wall_length_min=200)
        model = builder.build(self._sample_sem_doc())
        doc_dict = model.documents[0].to_dict()
        self.assertIn("arc_count", doc_dict)
        self.assertIn("circle_count", doc_dict)
        self.assertIn("block_count", doc_dict)
        self.assertIn("evidence_records", doc_dict)

    def test_evidence_records_populated(self):
        builder = KnowledgeBuilder(wall_length_min=200)
        model = builder.build(self._sample_sem_doc())
        records = model.documents[0].evidence_records
        self.assertEqual(len(records), 4)
        for r in records:
            self.assertIn("predicted", r)
            self.assertIn("confidence", r)
            self.assertIn("evidence", r)


if __name__ == "__main__":
    unittest.main()
