"""Tests for Phase 19 compliance engine."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from compliance.engine import (
    evaluate_knowledge_model,
    evaluate_knowledge_model_file,
    evaluate_knowledge_model_file_with_rules,
)
from compliance.report import write_report


class TestComplianceEngine(unittest.TestCase):
    def _knowledge_model(self) -> dict:
        return {
            "building": {
                "id": "building_001",
                "pages": [
                    {
                        "id": "page_001",
                        "name": "Floor Plan",
                        "rooms": [
                            {
                                "id": "room_corridor_01",
                                "name": "Corridor 1",
                                "area": 1500000.0,
                                "centroid": [1000.0, 500.0],
                                "provenance": {"source_page": "page_001"},
                                "walls": [
                                    {"id": "wall_a", "start": [0, 0], "end": [3000, 0], "provenance": {}},
                                    {"id": "wall_b", "start": [3000, 0], "end": [3000, 1200], "provenance": {}},
                                    {"id": "wall_c", "start": [3000, 1200], "end": [0, 1200], "provenance": {}},
                                    {"id": "wall_d", "start": [0, 1200], "end": [0, 0], "provenance": {}},
                                ],
                                "doors": [
                                    {
                                        "id": "door_12",
                                        "opening_type": "door",
                                        "wall_id": "wall_a",
                                        "width": 700.0,
                                        "position": [500.0, 10.0],
                                        "provenance": {"dxf_handle": "D12"},
                                    },
                                    {
                                        "id": "door_13",
                                        "opening_type": "door",
                                        "wall_id": "wall_b",
                                        "width": 950.0,
                                        "position": [2800.0, 600.0],
                                        "provenance": {"dxf_handle": "D13"},
                                    },
                                ],
                                "windows": [
                                    {
                                        "id": "window_1",
                                        "opening_type": "window",
                                        "wall_id": "wall_c",
                                        "width": 1200.0,
                                        "position": [1500.0, 1200.0],
                                        "provenance": {"dxf_handle": "W1"},
                                    }
                                ],
                                "annotations": [
                                    {
                                        "id": "furn_1",
                                        "annotation_type": "furniture",
                                        "position": [520.0, 40.0],
                                        "provenance": {"dxf_handle": "F1"},
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        }

    def test_evaluate_knowledge_model_produces_mixed_results(self) -> None:
        report = evaluate_knowledge_model(self._knowledge_model(), source_label="test")
        payload = report.to_dict()

        self.assertEqual(payload["source_knowledge_model"], "test")
        self.assertGreater(payload["summary"]["total"], 0)
        self.assertGreaterEqual(payload["summary"]["failed"], 1)

        by_rule = {}
        for ev in payload["evaluations"]:
            by_rule.setdefault(ev["rule_id"], []).append(ev)

        self.assertIn("R-CORRIDOR-MIN-WIDTH", by_rule)
        self.assertIn("R-DOOR-MIN-WIDTH", by_rule)
        self.assertIn("R-EMERGENCY-EXIT-PRESENCE", by_rule)
        self.assertIn("R-ACCESSIBILITY-CLEARANCE", by_rule)

        door_rule = by_rule["R-DOOR-MIN-WIDTH"]
        door12 = next(item for item in door_rule if item["entity"] == "door_12")
        self.assertEqual(door12["status"], "FAILED")
        self.assertEqual(door12["evidence"]["measured"], 700.0)
        self.assertEqual(door12["evidence"]["required"], 900.0)

    def test_report_writer_and_file_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            knowledge_path = root / "building_knowledge_model.json"
            out_path = root / "compliance_report.json"

            knowledge_path.write_text(json.dumps(self._knowledge_model(), indent=2), encoding="utf-8")
            report = evaluate_knowledge_model_file(knowledge_path)
            payload = write_report(report, out_path)

            self.assertTrue(out_path.exists())
            self.assertEqual(payload["summary"]["total"], len(payload["evaluations"]))

    def test_ocr_threshold_overrides_change_rule_requirements(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            knowledge_path = root / "building_knowledge_model.json"
            rules_path = root / "ocr_rules.json"

            knowledge_path.write_text(json.dumps(self._knowledge_model(), indent=2), encoding="utf-8")
            rules_payload = {
                "thresholds": {
                    "door_min_width": 1000,
                    "corridor_min_width": 1300,
                }
            }
            rules_path.write_text(json.dumps(rules_payload, indent=2), encoding="utf-8")

            report = evaluate_knowledge_model_file_with_rules(knowledge_path, rules_path)
            payload = report.to_dict()

            door_findings = [
                item for item in payload["evaluations"] if item["rule_id"] == "R-DOOR-MIN-WIDTH"
            ]
            door13 = next(item for item in door_findings if item["entity"] == "door_13")
            self.assertEqual(door13["status"], "FAILED")
            self.assertEqual(door13["evidence"]["required"], 1000.0)

    def test_industrial_domain_profile_uses_aisle_as_corridor_term(self) -> None:
        model = self._knowledge_model()
        room = model["building"]["pages"][0]["rooms"][0]
        room["id"] = "unit_001"
        room["name"] = "Service Aisle"

        report = evaluate_knowledge_model(model, source_label="industrial-test", domain_profile="industrial")
        payload = report.to_dict()

        corridor_entries = [
            item for item in payload["evaluations"] if item["rule_id"] == "R-CORRIDOR-MIN-WIDTH"
        ]
        self.assertTrue(corridor_entries)
        self.assertNotEqual(corridor_entries[0]["status"], "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
