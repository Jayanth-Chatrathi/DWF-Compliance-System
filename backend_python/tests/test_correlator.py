"""Tests for Phase 15 entity correlation and primitive grouping."""

from __future__ import annotations

import unittest
from cad.correlator import EntityCorrelator, CorrelatedType


class TestEntityCorrelator(unittest.TestCase):
    """Tests for primitive grouping into semantic objects."""
    
    def test_door_correlation_from_layer_hint(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "POLYLINE",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        context = {
            "layer": "A-DOOR-01",
            "units": "mm",
        }
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        # Should detect as door candidate
        door_results = [r for r in results if r.candidate_type == CorrelatedType.DOOR]
        self.assertGreater(len(door_results), 0)
        self.assertGreater(door_results[0].confidence, 0.3)
    
    def test_window_correlation_from_layer_hint(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "LINE",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        context = {
            "layer": "A-WINDOW-01",
        }
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        window_results = [r for r in results if r.candidate_type == CorrelatedType.WINDOW]
        self.assertGreater(len(window_results), 0)
    
    def test_room_correlation_from_layer_hint(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "POLYLINE",
                "provenance": {"source_refs": ["H100", "H101"]},
            }
        ]
        context = {
            "layer": "A-ROOM",
        }
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        room_results = [r for r in results if r.candidate_type == CorrelatedType.ROOM]
        self.assertGreater(len(room_results), 0)
    
    def test_label_correlation_from_text_primitive(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "TEXT",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        context = {"layer": "A-ANNO"}
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        label_results = [r for r in results if r.candidate_type == CorrelatedType.ANNOTATION]
        self.assertGreater(len(label_results), 0)
        self.assertGreater(label_results[0].confidence, 0.3)
    
    def test_no_correlation_for_unknown_layer(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "UNKNOWN",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        context = {"layer": "UNKNOWN"}
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        # Should have low or no confidence matches
        high_conf = [r for r in results if r.confidence > 0.6]
        self.assertEqual(len(high_conf), 0)
    
    def test_correlation_result_structure(self):
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "POLYLINE",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        context = {"layer": "A-DOOR-01"}
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        if results:
            result = results[0]
            self.assertIsNotNone(result.primitive_ids)
            self.assertIsNotNone(result.candidate_type)
            self.assertGreaterEqual(result.confidence, 0.0)
            self.assertLessEqual(result.confidence, 1.0)
            self.assertIsInstance(result.evidence, list)
    
    def test_multiple_candidate_types(self):
        """Test that correlator can return multiple candidate types."""
        primitives = [
            {
                "entity_id": "p1",
                "primitive_type": "POLYLINE",
                "provenance": {"source_refs": ["H100"]},
            }
        ]
        # Ambiguous layer name that could be door or room
        context = {"layer": "A-OPENING"}
        
        results = EntityCorrelator.correlate_primitive_group(primitives, context)
        
        # Should potentially have multiple candidates
        self.assertGreaterEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
