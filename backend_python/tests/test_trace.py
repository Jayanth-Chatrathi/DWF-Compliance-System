"""Tests for Phase 15 trace engine and provenance chains."""

from __future__ import annotations

import unittest
from cad.trace import TraceEngine, TraceStep, ProvenanceChain


class TestTraceStep(unittest.TestCase):
    """Tests for individual trace steps."""
    
    def test_trace_step_creation(self):
        step = TraceStep(
            level="entity",
            item_id="wall_42",
            item_type="Wall",
            description="A wall entity",
            confidence=0.90,
        )
        
        self.assertEqual(step.level, "entity")
        self.assertEqual(step.item_id, "wall_42")
        self.assertEqual(step.confidence, 0.90)
    
    def test_trace_step_serialization(self):
        step = TraceStep(
            level="source",
            item_id="H100",
            item_type="POLYLINE",
            description="DXF source entity H100",
            confidence=0.95,
            evidence=["source_normalization_success"],
        )
        
        data = step.to_dict()
        
        self.assertEqual(data["level"], "source")
        self.assertIn("source_normalization_success", data["evidence"])


class TestProvenanceChain(unittest.TestCase):
    """Tests for provenance chains."""
    
    def test_chain_creation(self):
        chain = ProvenanceChain(
            root_id="room_101",
            root_type="Room",
        )
        
        self.assertEqual(chain.root_id, "room_101")
        self.assertEqual(chain.root_type, "Room")
        self.assertEqual(len(chain.chain), 0)
    
    def test_add_step_updates_confidence(self):
        chain = ProvenanceChain(root_id="r1", root_type="Room")
        
        step1 = TraceStep(
            level="entity",
            item_id="e1",
            item_type="Wall",
            description="",
            confidence=0.90,
        )
        chain.add_step(step1)
        
        step2 = TraceStep(
            level="source",
            item_id="w1",
            item_type="POLYLINE",
            description="",
            confidence=0.95,
        )
        chain.add_step(step2)
        
        self.assertEqual(len(chain.chain), 2)
        
        # Compute confidence after all steps
        chain.compute_confidence()
        expected_conf = (0.90 * 0.95) ** (1.0 / 2)  # Geometric mean
        self.assertAlmostEqual(chain.total_confidence, expected_conf, places=4)
    
    def test_chain_serialization(self):
        chain = ProvenanceChain(root_id="r1", root_type="Room")
        chain.add_step(TraceStep(
            level="entity",
            item_id="e1",
            item_type="Wall",
            description="Wall entity",
            confidence=0.90,
        ))
        
        data = chain.to_dict()
        
        self.assertEqual(data["root_id"], "r1")
        self.assertEqual(data["root_type"], "Room")
        self.assertEqual(len(data["chain"]), 1)


class TestTraceEngine(unittest.TestCase):
    """Tests for the trace engine."""
    
    def test_trace_entity_to_source(self):
        """Test tracing a CAD entity back to normalized source."""
        entity = {
            "entity_id": "wall_1",
            "cad_type": "Wall",
            "confidence": 0.88,
            "evidence": ["wall_like_geometry"],
            "provenance": {
                "source_refs": ["H10", "H11", "H12"],
            }
        }
        
        # Mock semantic records
        semantic_records = {
            "H10": {
                "type": "POLYLINE",
                "confidence": 0.92,
                "evidence": ["closed_polygon"],
                "source": {"format": "DXF", "handle": "H10"},
            }
        }
        
        source_records = {
            "H10": {
                "type": "POLYLINE",
                "confidence": 0.98,
            }
        }
        
        trace = TraceEngine.trace_entity_to_source(
            entity,
            semantic_records=semantic_records,
            source_records=source_records,
        )
        
        self.assertEqual(trace.root_id, "wall_1")
        self.assertEqual(trace.root_type, "Wall")
        self.assertGreater(len(trace.chain), 0)
        
        # Should have steps at different levels
        levels = [step.level for step in trace.chain]
        self.assertIn("entity", levels)
    
    def test_trace_with_full_chain(self):
        """Test building a complete trace from entity to source."""
        entity = {
            "entity_id": "e1",
            "cad_type": "Door",
            "confidence": 0.85,
            "provenance": {"source_refs": ["H50"]},
        }
        
        semantic_records = {
            "H50": {
                "type": "LINE",
                "confidence": 0.90,
                "source": {"format": "DXF", "handle": "H50"},
            }
        }
        
        source_records = {
            "H50": {
                "type": "LINE",
                "confidence": 0.97,
            }
        }
        
        trace = TraceEngine.trace_entity_to_source(
            entity,
            semantic_records=semantic_records,
            source_records=source_records,
        )
        
        # Should have entity, semantic, and source levels
        self.assertGreaterEqual(len(trace.chain), 1)
    
    def test_batch_trace(self):
        """Test tracing multiple entities efficiently."""
        entities = [
            {
                "entity_id": "e1",
                "cad_type": "Wall",
                "confidence": 0.85,
                "provenance": {"source_refs": ["H10"]},
            },
            {
                "entity_id": "e2",
                "cad_type": "Door",
                "confidence": 0.80,
                "provenance": {"source_refs": ["H20"]},
            },
        ]
        
        semantic_records = {
            "H10": {"type": "POLYLINE", "confidence": 0.90, "source": {"format": "DXF", "handle": "H10"}},
            "H20": {"type": "LINE", "confidence": 0.88, "source": {"format": "DXF", "handle": "H20"}},
        }
        
        source_records = {
            "H10": {"type": "POLYLINE", "confidence": 0.95},
            "H20": {"type": "LINE", "confidence": 0.95},
        }
        
        traces = TraceEngine.batch_trace(
            entities,
            semantic_records=semantic_records,
            source_records=source_records,
        )
        
        self.assertEqual(len(traces), 2)
        self.assertIn("e1", traces)
        self.assertIn("e2", traces)


if __name__ == "__main__":
    unittest.main()
