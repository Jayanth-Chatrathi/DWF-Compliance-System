"""Unit tests for Phase 13 CAD knowledge model."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from cad.models import BoundingBox, CADEntityType, CLASSIFICATION_THRESHOLD
from cad.layers import infer_layer_purpose, build_layer_table, LayerPurpose
from cad.spatial import (
    bbox_from_points, line_length, detect_room_candidates,
    find_connected_lines, _is_approximately_closed,
)
from cad.classifier import EntityClassifier
from cad.topology import analyse_topology
from cad.knowledge import KnowledgeBuilder


# ── helpers ────────────────────────────────────────────────────────────────────

def _entity(eid, ptype, geo=None, layer=None, confidence=0.60, text=None):
    return {
        "entity_id": eid,
        "type": ptype,
        "primitive_type": ptype,
        "confidence": confidence,
        "evidence": [],
        "geometry": geo,
        "layer": layer,
        "text_content": text,
        "source": {"format": "DXF", "handle": eid},
    }


def _line(eid, start, end, layer=None, confidence=0.60):
    return _entity(eid, "LINE", {"start": start, "end": end}, layer=layer, confidence=confidence)


def _polyline(eid, points, layer=None, confidence=0.55):
    return _entity(eid, "POLYLINE", {"points": points}, layer=layer, confidence=confidence)


def _text(eid, text, position=(0.0, 0.0), layer=None, confidence=0.65):
    return _entity(eid, "TEXT", {"position": list(position), "text": text},
                   layer=layer, confidence=confidence, text=text)


def _sem_doc(filename, entities):
    return {"file": filename, "entities": entities,
            "entity_count": len(entities), "type_counts": {},
            "average_confidence": 0.5}


class TestBoundingBox(unittest.TestCase):
    def test_from_points(self):
        bb = bbox_from_points([[0, 0], [10, 5], [3, 8]])
        self.assertEqual(bb.min_x, 0)
        self.assertEqual(bb.max_y, 8)
        self.assertAlmostEqual(bb.width, 10)
        self.assertAlmostEqual(bb.area, 80)

    def test_empty_returns_none(self):
        self.assertIsNone(bbox_from_points([]))


# ── layer analysis ────────────────────────────────────────────────────────────

class TestLayerAnalysis(unittest.TestCase):
    def test_wall_layer_detected(self):
        purpose, conf, evidence = infer_layer_purpose("A-WALL")
        self.assertEqual(purpose, LayerPurpose.WALL)
        self.assertGreater(conf, 0.8)

    def test_door_layer_detected(self):
        purpose, conf, _ = infer_layer_purpose("A-DOOR")
        self.assertEqual(purpose, LayerPurpose.DOOR)

    def test_unknown_layer(self):
        purpose, conf, _ = infer_layer_purpose("MISC_LAYER_42")
        self.assertEqual(purpose, LayerPurpose.UNKNOWN)
        self.assertEqual(conf, 0.0)

    def test_layer_table_aggregates(self):
        entities = [
            _line("l1", [0, 0], [100, 0], layer="A-WALL"),
            _line("l2", [0, 0], [50, 0],  layer="A-WALL"),
            _text("t1", "door", layer="A-DOOR"),
        ]
        table = build_layer_table(entities)
        self.assertIn("A-WALL", table)
        self.assertEqual(table["A-WALL"].entity_count, 2)
        self.assertEqual(table["A-DOOR"].purpose, LayerPurpose.DOOR)


# ── spatial analysis ──────────────────────────────────────────────────────────

class TestSpatialAnalysis(unittest.TestCase):
    def test_line_length(self):
        self.assertAlmostEqual(line_length([0, 0], [3, 4]), 5.0)

    def test_closed_polyline_detected(self):
        pts = [[0, 0], [100, 0], [100, 100], [0, 100], [0, 0]]
        self.assertTrue(_is_approximately_closed(pts))

    def test_open_polyline(self):
        pts = [[0, 0], [100, 0], [100, 100]]
        self.assertFalse(_is_approximately_closed(pts))

    def test_room_candidate_from_closed_large_polyline(self):
        pts = [[0, 0], [3000, 0], [3000, 4000], [0, 4000], [0, 0]]
        entities = [_polyline("p1", pts)]
        candidates = detect_room_candidates(entities, min_area=100)
        self.assertEqual(len(candidates), 1)
        c = candidates[0].to_dict() if hasattr(candidates[0], "to_dict") else candidates[0]
        ev = c.get("evidence", [])
        # spatial module labels closure as "endpoints_approximately_closed"
        self.assertTrue(
            "endpoints_approximately_closed" in ev or "closed_polyline_boundary" in ev,
            f"Expected a closure evidence tag, got: {ev}",
        )

    def test_small_polyline_below_min_area_not_a_room(self):
        pts = [[0, 0], [5, 0], [5, 5], [0, 5], [0, 0]]
        entities = [_polyline("p1", pts)]
        candidates = detect_room_candidates(entities, min_area=1000)
        self.assertEqual(len(candidates), 0)

    def test_connected_lines_grouped(self):
        lines = [
            _line("l1", [0, 0], [1000, 0]),
            _line("l2", [1000, 0], [1000, 800]),
        ]
        groups = find_connected_lines(lines)
        connected_groups = [g for g in groups if g.is_closed is False and len(g.entity_ids) > 1]
        # Both lines should end up in the same component
        all_ids = {eid for g in groups for eid in g.entity_ids}
        self.assertIn("l1", all_ids)
        self.assertIn("l2", all_ids)


# ── classifier ────────────────────────────────────────────────────────────────

class TestEntityClassifier(unittest.TestCase):
    def test_long_line_becomes_wall(self):
        clf = EntityClassifier(wall_length_min=200.0)
        entity = _line("l1", [0, 0], [5000, 0], confidence=0.70)
        cad_type, conf, evidence = clf.classify(entity)
        self.assertEqual(cad_type, CADEntityType.WALL)
        self.assertGreaterEqual(conf, CLASSIFICATION_THRESHOLD)

    def test_short_line_stays_unknown(self):
        clf = EntityClassifier(wall_length_min=500.0)
        entity = _line("l1", [0, 0], [10, 0], confidence=0.30)
        cad_type, conf, evidence = clf.classify(entity)
        self.assertEqual(cad_type, CADEntityType.UNKNOWN)

    def test_dimension_text_classified(self):
        clf = EntityClassifier()
        entity = _text("t1", "2400mm", confidence=0.65)
        cad_type, conf, _ = clf.classify(entity)
        self.assertEqual(cad_type, CADEntityType.DIMENSION)

    def test_room_label_text_classified(self):
        clf = EntityClassifier()
        entity = _text("t1", "Office", confidence=0.65)
        cad_type, conf, _ = clf.classify(entity)
        self.assertIn(cad_type, (CADEntityType.TEXT, CADEntityType.ROOM))

    def test_industrial_profile_recognizes_industrial_labels(self):
        base = EntityClassifier(domain_profile="building")
        ind = EntityClassifier(domain_profile="industrial")
        entity = _text("t1", "Reactor Cell A", confidence=0.65)

        _, _, base_ev = base.classify(entity)
        _, _, ind_ev = ind.classify(entity)

        self.assertNotIn("text_content_looks_like_room_label", base_ev)
        self.assertIn("text_content_looks_like_room_label", ind_ev)

    def test_closed_large_polyline_becomes_room(self):
        clf = EntityClassifier()
        pts = [[0, 0], [5000, 0], [5000, 4000], [0, 4000], [0, 0]]
        entity = _polyline("p1", pts, confidence=0.55)
        cad_type, conf, evidence = clf.classify(entity)
        self.assertEqual(cad_type, CADEntityType.ROOM)

    def test_zero_geometry_stays_unknown(self):
        clf = EntityClassifier()
        entity = _line("l1", [0, 0], [0, 0], confidence=0.55)
        cad_type, conf, evidence = clf.classify(entity)
        self.assertEqual(cad_type, CADEntityType.UNKNOWN)


# ── topology ──────────────────────────────────────────────────────────────────

class TestTopology(unittest.TestCase):
    def _wall_dict(self, eid, start, end):
        """Exactly what cad.entities.Wall.to_dict() emits: start/end at the top level.

        This fixture used to emit `geometry: {...}` *as well*, which is a shape nothing in the
        pipeline produces. analyse_topology read only the nested form, so production silently
        defaulted every wall to a zero-length segment at the origin while these tests passed.
        Points are 3D here for the same reason -- that is what the parser emits.
        """
        return {
            "entity_id": eid,
            "type": "WALL",
            "start": [start[0], start[1], 0.0],
            "end": [end[0], end[1], 0.0],
        }

    def _square(self):
        """Four walls forming a closed 1m square: 4 shared corners, 4 perpendicular pairs."""
        return [
            self._wall_dict("w1", [0, 0], [1000, 0]),
            self._wall_dict("w2", [1000, 0], [1000, 1000]),
            self._wall_dict("w3", [1000, 1000], [0, 1000]),
            self._wall_dict("w4", [0, 1000], [0, 0]),
        ]

    def test_connected_walls_detected(self):
        walls = [
            self._wall_dict("w1", [0, 0], [1000, 0]),
            self._wall_dict("w2", [1000, 0], [1000, 800]),
        ]
        report = analyse_topology(walls)
        self.assertGreater(report.connected_wall_count, 0)

    def test_parallel_walls_detected(self):
        walls = [
            self._wall_dict("w1", [0, 0],    [1000, 0]),
            self._wall_dict("w2", [0, 300],  [1000, 300]),
        ]
        report = analyse_topology(walls)
        self.assertGreater(report.parallel_wall_count, 0)

    def test_perpendicular_walls_detected(self):
        walls = [
            self._wall_dict("w1", [0, 0], [1000, 0]),
            self._wall_dict("w2", [500, -500], [500, 500]),
        ]
        report = analyse_topology(walls)
        self.assertGreater(report.perpendicular_wall_count, 0)

    def test_only_walls_that_touch_are_connected(self):
        """The regression that matters: every pair used to come back "connected".

        A closed square has 4 shared corners out of C(4,2)=6 pairs. The two opposite-wall
        pairs (w1/w3, w2/w4) are 1m apart and must not be reported as connected -- they used
        to be, because every wall had collapsed onto the origin.
        """
        report = analyse_topology(self._square())
        connected = {(r.entity_id_a, r.entity_id_b)
                     for r in report.wall_relationships if r.relationship == "connected"}

        self.assertEqual(report.connected_wall_count, 4)
        self.assertEqual(report.perpendicular_wall_count, 4)
        self.assertNotIn(("w1", "w3"), connected)
        self.assertNotIn(("w2", "w4"), connected)

    def test_parallel_detection_is_proximity_bounded(self):
        """Parallel/perpendicular are only evaluated within nearby_distance, by design.

        Without that cutoff an orthogonal building reports every wall parallel to every other
        wall on every floor (see analyse_topology's docstring). The square's opposite walls are
        1m apart against a 500mm default, so they are not candidates; halve the square and they
        are.
        """
        self.assertEqual(analyse_topology(self._square()).parallel_wall_count, 0)

        tight = [
            self._wall_dict("w1", [0, 0], [1000, 0]),
            self._wall_dict("w2", [0, 300], [1000, 300]),
        ]
        self.assertEqual(analyse_topology(tight).parallel_wall_count, 1)

    def test_three_dimensional_points_are_handled(self):
        """Wall points are [x, y, z]; the endpoint index unpacks two ordinates and used to raise."""
        report = analyse_topology(self._square())  # the fixture is 3D

        self.assertGreater(report.connected_wall_count, 0)

    def test_endpoint_gaps_are_reported_as_openings(self):
        """This loop never executed before: the origin-default emptied its input entirely.

        The detection window is (SNAP_TOLERANCE*2, SNAP_TOLERANCE*30] = (4, 60] drawing units;
        anything tighter is a shared endpoint and anything wider is not a near-miss.
        """
        walls = [
            self._wall_dict("w1", [0, 0], [1000, 0]),
            self._wall_dict("w2", [1040, 0], [2000, 0]),   # 40-unit gap, inside the window
        ]
        report = analyse_topology(walls)

        self.assertEqual(len(report.opening_candidates), 1)
        self.assertAlmostEqual(report.opening_candidates[0]["gap_distance"], 40.0, places=3)
        self.assertEqual(report.connected_wall_count, 0)

    def test_walls_without_usable_geometry_are_dropped_not_defaulted(self):
        """Defaulting a bad wall to [0,0] is what made everything collinear at the origin."""
        walls = self._square() + [
            {"entity_id": "bad1", "type": "WALL"},
            {"entity_id": "bad2", "type": "WALL", "start": None, "end": [1, 2, 3]},
        ]
        report = analyse_topology(walls)
        touched = {r.entity_id_a for r in report.wall_relationships} | {
            r.entity_id_b for r in report.wall_relationships}

        self.assertEqual(report.connected_wall_count, 4)
        self.assertNotIn("bad1", touched)
        self.assertNotIn("bad2", touched)

    def test_nested_geometry_shape_is_still_accepted(self):
        """Raw normalized entities nest start/end under `geometry`; both shapes must work."""
        walls = [
            {"entity_id": "w1", "geometry": {"start": [0, 0], "end": [1000, 0]}},
            {"entity_id": "w2", "geometry": {"start": [1000, 0], "end": [1000, 800]}},
        ]
        report = analyse_topology(walls)

        self.assertEqual(report.connected_wall_count, 1)


# ── knowledge builder end-to-end ───────────────────────────────────────────────

class TestKnowledgeBuilder(unittest.TestCase):
    def _sample_sem_doc(self):
        return {
            "source_folder": "/test",
            "document_count": 1,
            "documents": [_sem_doc("sample.dxf", [
                _line("l1", [0, 0], [5000, 0], layer="A-WALL", confidence=0.70),
                _line("l2", [5000, 0], [5000, 4000], layer="A-WALL", confidence=0.70),
                _polyline("p1",
                          [[0, 0], [5000, 0], [5000, 4000], [0, 4000], [0, 0]],
                          layer="A-ROOM", confidence=0.60),
                _text("t1", "2400mm", confidence=0.65),
                _text("t2", "Office", confidence=0.65),
                _entity("u1", "UNKNOWN", confidence=0.15),
            ])]
        }

    def test_model_builds_without_error(self):
        builder = KnowledgeBuilder()
        model = builder.build(self._sample_sem_doc())
        self.assertEqual(model.document_count, 1)
        self.assertGreater(model.total_entities, 0)

    def test_walls_detected(self):
        builder = KnowledgeBuilder(wall_length_min=200.0)
        model = builder.build(self._sample_sem_doc())
        doc = model.documents[0]
        self.assertGreater(len(doc.walls), 0)

    def test_room_detected(self):
        builder = KnowledgeBuilder()
        model = builder.build(self._sample_sem_doc())
        doc = model.documents[0]
        self.assertGreater(len(doc.rooms) + len(doc.room_candidates), 0)

    def test_json_output_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "cad_model.json"
            builder = KnowledgeBuilder()
            model = builder.build(self._sample_sem_doc())
            model.to_json_file(str(out))
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("documents", data)
            self.assertIn("walls", data["documents"][0])
            self.assertIn("topology", data["documents"][0])

    def test_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            sem_path = Path(tmp) / "dxf_semantic.json"
            sem_path.write_text(json.dumps(self._sample_sem_doc()), encoding="utf-8")
            model = KnowledgeBuilder().build_from_file(str(sem_path))
            self.assertIsNotNone(model)


if __name__ == "__main__":
    unittest.main()
