"""Tests for floors/partition.py -- slicing a job's artifacts into one directory per storey.

Every artifact the pipeline writes mixes the storeys together, so a wrong count can only be
investigated against the whole drawing. These exercise what the slice has to get right for that
investigation to be worth anything: nothing may be lost (the floors plus the unassigned bucket
must add back up to the whole artifact), nothing may be duplicated onto two storeys, the storey
naming must follow design.json rather than the earlier site_geometry.json, and a request for a
floor must never be able to read outside the floors directory.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from floors.partition import (
    FLOOR_ARTIFACTS,
    UNASSIGNED_KEY,
    _locate_cad,
    _locate_semantic,
    build_floor_artifacts,
)

# Two storey plans 100x100, laid out left to right 200 apart -- the sample sheet in miniature.
GROUND_BOX = [0.0, 0.0, 100.0, 100.0]
MEZZ_BOX = [200.0, 0.0, 300.0, 100.0]
FIRST_BOX = [400.0, 0.0, 500.0, 100.0]


def _site(plan_views, labels=None):
    return {
        "plot_area_sqm": 645.0,
        "match_method": "certificate-area",
        "corroborated": True,
        "plan_views": plan_views,
        "depiction": {
            "plan_view_count": len(plan_views),
            "view_boxes": [v["box_mm"] for v in plan_views],
            "view_floors": {str(v["index"]): v["floor"] for v in plan_views if v.get("floor")},
            "duplicate_views": {},
            "labels": labels or {},
        },
    }


def _view(index, box, floor="", **extra):
    payload = {"index": index, "box_mm": box, "floor": floor, "duplicate_of": None}
    payload.update(extra)
    return payload


def _text(entity_id, text, x, y):
    return {
        "entity_id": entity_id,
        "type": "MTEXT",
        "layer": "TEXT",
        "text_content": text,
        "geometry": {"insert": [x, y, 0.0]},
    }


def _wall(entity_id, x, y, size=4.0):
    return {
        "entity_id": entity_id,
        "type": "WALL",
        "layer": "A-Wall",
        "start": [x, y, 0.0],
        "end": [x + size, y, 0.0],
        "bounding_box": {"min_x": x, "min_y": y, "max_x": x + size, "max_y": y + 1.0},
    }


class _JobDir:
    """A job directory holding only the artifacts a test needs."""

    def __init__(self) -> None:
        self.path = Path(tempfile.mkdtemp())

    def write(self, name: str, payload) -> "_JobDir":
        (self.path / name).write_text(json.dumps(payload), encoding="utf-8")
        return self

    def read(self, *parts: str):
        return json.loads((self.path.joinpath(*parts)).read_text(encoding="utf-8"))

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


class _FloorTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.job = _JobDir()
        self.addCleanup(self.job.cleanup)

    def keys(self, index):
        return [f["key"] for f in index["floors"]]

    def floor(self, index, key):
        return next(f for f in index["floors"] if f["key"] == key)


class TestFloorIdentification(_FloorTestCase):
    def test_named_views_become_storeys_and_unnamed_ones_stay_visible(self) -> None:
        """An unnamed plan view is kept as view-NN rather than dropped: the drawing does place
        things inside it, and dropping it would lose them silently."""
        self.job.write("site_geometry.json", _site([
            _view(0, GROUND_BOX, "ground"),
            _view(1, MEZZ_BOX, "mezzanine"),
            _view(2, FIRST_BOX),
        ]))

        index = build_floor_artifacts(self.job.path)

        self.assertTrue(index["available"])
        self.assertEqual(self.keys(index), ["ground", "mezzanine", "view-02", UNASSIGNED_KEY])
        self.assertEqual(self.floor(index, "view-02")["kind"], "view")

    def test_floors_are_ordered_bottom_up_with_unassigned_last(self) -> None:
        self.job.write("site_geometry.json", _site([
            _view(0, FIRST_BOX, "first"),
            _view(1, GROUND_BOX, "ground"),
            _view(2, MEZZ_BOX, "mezzanine"),
        ]))

        index = build_floor_artifacts(self.job.path)

        self.assertEqual(self.keys(index), ["ground", "mezzanine", "first", UNASSIGNED_KEY])

    def test_design_json_names_a_storey_site_geometry_left_unnamed(self) -> None:
        """site_geometry.json is written before apply_depiction's elimination step runs, so it
        is missing whichever storey only that step can name -- on the sample, the first floor,
        which carries no tenancy label of its own. Reading it alone buries that storey in a
        view-NN bucket."""
        self.job.write("site_geometry.json", _site([
            _view(0, GROUND_BOX, "ground"),
            _view(1, FIRST_BOX),
        ]))
        self.job.write("design.json", {"view_floors": {"0": "ground", "1": "first"}, "units": []})

        index = build_floor_artifacts(self.job.path)

        self.assertEqual(self.keys(index), ["ground", "first", UNASSIGNED_KEY])

    def test_a_duplicate_view_folds_into_the_storey_it_redraws(self) -> None:
        """Two plans of the same storey are one storey; listing them apart would double it."""
        self.job.write("site_geometry.json", _site([
            _view(0, GROUND_BOX, "ground"),
            _view(1, MEZZ_BOX, duplicate_of=0),
        ]))
        self.job.write("dxf_semantic.json", {"entities": [
            _text("t1", "BATH", 50.0, 50.0),
            _text("t2", "BATH", 250.0, 50.0),
        ]})

        index = build_floor_artifacts(self.job.path)

        self.assertEqual(self.keys(index), ["ground", UNASSIGNED_KEY])
        self.assertEqual(self.floor(index, "ground")["view_indices"], [0, 1])
        self.assertEqual(self.floor(index, "ground")["counts"]["text_placements"], 2)

    def test_no_site_geometry_reports_a_reason_rather_than_guessing(self) -> None:
        index = build_floor_artifacts(self.job.path)

        self.assertFalse(index["available"])
        self.assertIn("site_geometry.json", index["reason"])
        self.assertEqual(index["floors"], [])
        self.assertTrue((self.job.path / "floors" / "index.json").exists())


class TestAttribution(_FloorTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.job.write("site_geometry.json", _site([
            _view(0, GROUND_BOX, "ground"),
            _view(1, MEZZ_BOX, "mezzanine"),
        ]))

    def test_entities_go_to_the_plan_they_are_drawn_in(self) -> None:
        self.job.write("dxf_semantic.json", {
            "source_file": "input.dwg",
            "units": {"canonical_unit": "MILLIMETERS"},
            "layers": [{"name": "A-Wall"}, {"name": "TEXT"}],
            "entities": [
                _text("t1", "KITCHEN", 10.0, 10.0),
                _text("t2", "KITCHEN", 210.0, 10.0),
                _text("t3", "ELEVATION", 900.0, 900.0),
            ],
        })

        build_floor_artifacts(self.job.path)

        ground = self.job.read("floors", "ground", "dxf_semantic.json")
        mezz = self.job.read("floors", "mezzanine", "dxf_semantic.json")
        outside = self.job.read("floors", UNASSIGNED_KEY, "dxf_semantic.json")
        self.assertEqual([e["entity_id"] for e in ground["entities"]], ["t1"])
        self.assertEqual([e["entity_id"] for e in mezz["entities"]], ["t2"])
        self.assertEqual([e["entity_id"] for e in outside["entities"]], ["t3"])

    def test_every_entity_lands_in_exactly_one_bucket(self) -> None:
        """The slice is a partition, not a selection: a count that is short on every floor has
        to be findable in the unassigned bucket, or the breakdown cannot be trusted to explain
        the whole-job number it came from."""
        entities = [_text(f"t{i}", "BATH", float(i), 10.0) for i in range(20)]
        entities += [_text(f"m{i}", "BATH", 200.0 + i, 10.0) for i in range(15)]
        entities += [_text(f"x{i}", "BATH", 900.0 + i, 10.0) for i in range(7)]
        self.job.write("dxf_semantic.json", {"entities": entities})

        index = build_floor_artifacts(self.job.path)

        per_floor = {
            f["key"]: [e["entity_id"] for e in self.job.read("floors", f["key"], "dxf_semantic.json")["entities"]]
            for f in index["floors"]
        }
        seen = [eid for ids in per_floor.values() for eid in ids]
        self.assertEqual(sorted(seen), sorted(e["entity_id"] for e in entities))
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(per_floor[UNASSIGNED_KEY]), 7)

    def test_sheet_wide_linework_is_not_claimed_by_the_plan_it_covers(self) -> None:
        """A border drawn around every view has its centre inside one of them. Attributing it
        there would put the sheet frame on a storey."""
        self.job.write("dxf_semantic.json", {"entities": [{
            "entity_id": "border",
            "type": "LWPOLYLINE",
            "layer": "FRAME",
            "geometry": {"points": [[-500.0, -500.0], [800.0, -500.0], [800.0, 600.0], [-500.0, 600.0]]},
        }]})

        build_floor_artifacts(self.job.path)

        outside = self.job.read("floors", UNASSIGNED_KEY, "dxf_semantic.json")
        self.assertEqual([e["entity_id"] for e in outside["entities"]], ["border"])

    def test_a_wall_spanning_a_whole_plan_still_belongs_to_it(self) -> None:
        """The oversize guard must reject only things bigger in *both* axes -- a wall running
        the full width of a storey is normal."""
        self.job.write("cad_model.json", {"documents": [{"walls": [
            {"entity_id": "w1", "type": "WALL", "layer": "A-Wall",
             "bounding_box": {"min_x": 0.0, "min_y": 50.0, "max_x": 100.0, "max_y": 50.2}},
        ]}]})

        build_floor_artifacts(self.job.path)

        ground = self.job.read("floors", "ground", "cad_model.json")["documents"][0]
        self.assertEqual([w["entity_id"] for w in ground["walls"]], ["w1"])

    def test_cad_derived_sections_follow_the_entities_they_describe(self) -> None:
        """A wall-to-wall relationship belongs to a floor exactly when both its walls do -- so
        the relationship list stays consistent with the wall list above it."""
        self.job.write("cad_model.json", {"documents": [{
            "walls": [_wall("a", 10.0, 10.0), _wall("b", 20.0, 10.0), _wall("c", 210.0, 10.0)],
            "topology": {
                "wall_relationships": [
                    {"entity_id_a": "a", "entity_id_b": "b", "relationship": "connected"},
                    {"entity_id_a": "b", "entity_id_b": "c", "relationship": "parallel"},
                ],
                "connected_wall_count": 99,
            },
            "evidence_records": [{"entity_id": "a"}, {"entity_id": "c"}],
        }]})

        build_floor_artifacts(self.job.path)

        ground = self.job.read("floors", "ground", "cad_model.json")["documents"][0]
        self.assertEqual(
            [(r["entity_id_a"], r["entity_id_b"]) for r in ground["topology"]["wall_relationships"]],
            [("a", "b")],
        )
        self.assertEqual([r["entity_id"] for r in ground["evidence_records"]], ["a"])
        self.assertEqual(ground["wall_count"], 2)
        # A whole-drawing total is not silently reused as a per-floor one.
        self.assertEqual(ground["topology"]["connected_wall_count_whole_drawing"], 99)
        self.assertNotIn("connected_wall_count", ground["topology"])

    def test_text_with_no_usable_position_is_reported_not_dropped(self) -> None:
        """cad_model.json positions every text label at [0, 0] (a known upstream gap). The
        labels must show up somewhere -- in the unassigned bucket, with the reason stated."""
        self.job.write("cad_model.json", {"documents": [{"text_labels": [
            {"entity_id": "tl1", "type": "TEXT", "text_content": "KITCHEN", "position": [0.0, 0.0]},
        ]}]})

        build_floor_artifacts(self.job.path)

        outside = self.job.read("floors", UNASSIGNED_KEY, "cad_model.json")["documents"][0]
        self.assertEqual([t["entity_id"] for t in outside["text_labels"]], ["tl1"])
        notes = self.job.read("floors", UNASSIGNED_KEY, "summary.json")["notes"]
        self.assertTrue(any("[0, 0]" in note for note in notes))


class TestSliceContent(_FloorTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.job.write("site_geometry.json", _site(
            [
                _view(0, GROUND_BOX, "ground", clearances_m=[3.0, 0.0], built_up_sqm=518.0),
                _view(1, MEZZ_BOX, "mezzanine", clearances_m=[3.0, 1.93], built_up_sqm=518.64),
            ],
            labels={"KITCHEN": {
                "label": "KITCHEN", "occurrences": 12, "per_view": {"0": 1, "1": 3},
                "physical_count": 10, "basis": "summed_across_storeys",
            }},
        ))

    def test_labels_carry_both_the_floor_tally_and_what_it_resolved_to(self) -> None:
        """The point of the labels slice: check a physical count against the per-storey
        occurrences it was summed from."""
        self.job.write("dxf_semantic.json", {"entities": [
            _text("k1", "KITCHEN", 210.0, 10.0),
            _text("k2", "KITCHEN", 220.0, 10.0),
            _text("k3", "KITCHEN", 230.0, 10.0),
        ]})

        build_floor_artifacts(self.job.path)

        labels = self.job.read("floors", "mezzanine", "labels.json")
        kitchen = next(l for l in labels["labels"] if l["label"] == "KITCHEN")
        self.assertEqual(kitchen["occurrences_on_this_floor"], 3)
        self.assertEqual(kitchen["occurrences_in_drawing"], 12)
        self.assertEqual(kitchen["per_view"], {"1": 3})
        self.assertEqual(kitchen["physical_count_whole_building"], 10)

    def test_units_come_from_the_design_schedule_for_that_storey(self) -> None:
        self.job.write("design.json", {
            "view_floors": {"0": "ground", "1": "mezzanine"},
            "units": [
                {"label": "SHOP-01", "floor": "ground", "area_sqm": 50.91},
                {"label": "STUDIO", "floor": "mezzanine", "area_sqm": 19.53},
                {"label": "MEZZANINE-01", "floor": "mezzanine"},
            ],
            "dwellings_by_floor": {"ground": 1, "mezzanine": 3},
            "total_unit_area_sqm": 306.79,
        })

        build_floor_artifacts(self.job.path)

        mezz = self.job.read("floors", "mezzanine", "units.json")
        self.assertEqual([u["label"] for u in mezz["units"]], ["STUDIO", "MEZZANINE-01"])
        self.assertEqual(mezz["unit_area_sqm"], 19.53)
        self.assertEqual(mezz["units_missing_area"], ["MEZZANINE-01"])
        self.assertEqual(mezz["dwellings"], 3)
        self.assertEqual(mezz["whole_building"]["total_unit_area_sqm"], 306.79)

    def test_a_finding_appears_on_the_storey_it_names_with_the_field_it_named_it_in(self) -> None:
        """Attribution by name is only defensible if it is auditable, so the slice records
        which fields matched rather than asking anyone to take it on trust."""
        self.job.write("compliance_report.json", {
            "summary": {"verdict": "NON_COMPLIANT", "total": 2},
            "evaluations": [
                {"rule_id": "R-PLOT-MEZZ-USE", "status": "FAILED",
                 "evidence": {"observed": "residential drawn on the mezzanine plan"}},
                {"rule_id": "R-PLOT-COVERAGE", "status": "PASSED",
                 "evidence": {"required": "60%", "observed": "80.4%"}},
            ],
        })

        build_floor_artifacts(self.job.path)

        mezz = self.job.read("floors", "mezzanine", "compliance.json")
        self.assertEqual([e["rule_id"] for e in mezz["evaluations"]], ["R-PLOT-MEZZ-USE"])
        self.assertEqual(mezz["evaluations"][0]["matched_this_floor_on"], ["observed"])
        # A plot-level rule names no storey and is not repeated onto one.
        ground = self.job.read("floors", "ground", "compliance.json")
        self.assertEqual(ground["evaluations"], [])
        self.assertEqual(ground["whole_report_summary"]["verdict"], "NON_COMPLIANT")

    def test_rooms_and_openings_follow_the_geometry_they_sit_in(self) -> None:
        """An opening carries no coordinate of its own -- it is matched to a wall -- so it goes
        to the floor of that wall, and an opening with no wall is never guessed onto a storey."""
        self.job.write("building_spatial_model.json", {
            "rooms": [
                {"id": "room_001", "centroid": [50.0, 50.0]},
                {"id": "room_002", "centroid": [250.0, 50.0]},
            ],
            "wall_network": {
                "nodes": [{"id": "n1", "point": [10.0, 10.0]}, {"id": "n2", "point": [20.0, 10.0]}],
                "edges": [
                    {"id": "e1", "wall_id": "w_ground", "start": [10.0, 10.0], "end": [20.0, 10.0],
                     "start_node": "n1", "end_node": "n2"},
                    {"id": "e2", "wall_id": "w_mezz", "start": [210.0, 10.0], "end": [220.0, 10.0],
                     "start_node": "n3", "end_node": "n4"},
                ],
            },
            "openings": [
                {"entity_id": "o1", "type": "door", "wall_id": "w_ground"},
                {"entity_id": "o2", "type": "door", "wall_id": "w_mezz"},
            ],
            "unmatched_openings": [{"entity_id": "o3", "reason": "no_placement_provenance"}],
            "spatial_containment": [{"room_id": "room_001", "contains": {"doors": []}}],
        })
        self.job.write("spatial_debug.json", {"relationships": {"room_polygons": {
            "room_001": [[0.0, 0.0], [100.0, 100.0]],
            "room_002": [[200.0, 0.0], [300.0, 100.0]],
        }}})

        build_floor_artifacts(self.job.path)

        ground = self.job.read("floors", "ground", "rooms.json")
        self.assertEqual([r["id"] for r in ground["rooms"]], ["room_001"])
        self.assertEqual(list(ground["room_polygons"]), ["room_001"])
        self.assertEqual([o["entity_id"] for o in ground["openings"]], ["o1"])
        self.assertEqual([e["id"] for e in ground["wall_edges"]], ["e1"])
        self.assertEqual([n["id"] for n in ground["wall_nodes"]], ["n1", "n2"])
        self.assertEqual([c["room_id"] for c in ground["spatial_containment"]], ["room_001"])
        self.assertEqual(ground["unmatched_openings"], [])
        outside = self.job.read("floors", UNASSIGNED_KEY, "rooms.json")
        self.assertEqual([o["entity_id"] for o in outside["unmatched_openings"]], ["o3"])

    def test_summary_reports_that_storeys_own_measurements(self) -> None:
        build_floor_artifacts(self.job.path)

        summary = self.job.read("floors", "mezzanine", "summary.json")
        self.assertEqual(summary["clearances_m"], [[3.0, 1.93]])
        self.assertEqual(summary["built_up_sqm"], [518.64])
        self.assertEqual(summary["plot"]["plot_area_sqm"], 645.0)

    def test_every_declared_file_exists_and_says_which_floor_it_is(self) -> None:
        index = build_floor_artifacts(self.job.path)

        for floor in index["floors"]:
            declared = {f["artifact"] for f in floor["files"]}
            self.assertEqual(declared, set(FLOOR_ARTIFACTS))
            for entry in floor["files"]:
                payload = self.job.read("floors", floor["key"], entry["filename"])
                self.assertEqual(payload["_floor"]["key"], floor["key"])
                self.assertGreater(entry["size_bytes"], 0)


class TestLocators(unittest.TestCase):
    def test_semantic_geometry_shapes_each_reduce_to_a_point(self) -> None:
        cases = {
            "polyline": ({"points": [[0.0, 0.0], [10.0, 20.0]]}, (5.0, 10.0)),
            "line": ({"start": [0.0, 0.0], "end": [10.0, 0.0]}, (5.0, 0.0)),
            "arc": ({"center": [3.0, 4.0], "radius": 2.0}, (3.0, 4.0)),
            "text": ({"insert": [7.0, 8.0, 0.0]}, (7.0, 8.0)),
            "dimension": ({"defpoint": [1.0, 2.0], "text_midpoint": [1.5, 2.5]}, (1.5, 2.5)),
        }
        for name, (geometry, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(_locate_semantic({"geometry": geometry})[0], expected)

    def test_an_entity_with_no_coordinate_yields_no_point(self) -> None:
        self.assertEqual(_locate_semantic({"geometry": {}})[0], None)
        self.assertEqual(_locate_semantic({})[0], None)
        self.assertEqual(_locate_cad({"entity_id": "x"})[0], None)

    def test_the_origin_sentinel_is_not_read_as_a_placement(self) -> None:
        """[0, 0] is what these artifacts emit when they have no coordinate. Reading it as one
        attributes every unplaced entity to whichever storey covers the origin."""
        self.assertIsNone(_locate_cad({"position": [0.0, 0.0]})[0])
        self.assertIsNone(_locate_semantic({"geometry": {"base_point": [0.0, 0.0, 0.0]}})[0])
        # Only the bare-position fallback is affected: geometry that genuinely measures out to
        # the origin still places the entity there.
        self.assertEqual(
            _locate_semantic({"geometry": {"points": [[-5.0, -5.0], [5.0, 5.0]]}})[0], (0.0, 0.0)
        )

    def test_cad_bounding_box_wins_over_a_bare_position(self) -> None:
        """A door's `position` is one corner of its symbol on the sample; the bounding box is
        the thing that actually says where the symbol sits."""
        located, extent = _locate_cad({
            "position": [0.0, 0.0],
            "bounding_box": {"min_x": 10.0, "min_y": 10.0, "max_x": 20.0, "max_y": 30.0},
        })

        self.assertEqual(located, (15.0, 20.0))
        self.assertEqual(extent, (10.0, 20.0))


if __name__ == "__main__":
    unittest.main()
