"""Tests for Phase 15 provenance tracking."""

from __future__ import annotations

import unittest
from cad.provenance import EntityProvenance, ProvAnnStore, ProvAnnExecution


class TestEntityProvenance(unittest.TestCase):
    """Tests for individual entity provenance tracking."""
    
    def test_provenance_creation(self):
        prov = EntityProvenance(
            entity_id="wall_42",
            source_refs=["10", "11", "12"],
            normalization_confidence=0.93,
            semantic_confidence=0.91,
        )
        self.assertEqual(prov.entity_id, "wall_42")
        self.assertEqual(len(prov.source_refs), 3)
        self.assertEqual(prov.normalization_confidence, 0.93)
    
    def test_add_execution(self):
        prov = EntityProvenance(entity_id="e1")
        exec1 = ProvAnnExecution(
            stage="classifier",
            confidence=0.85,
            evidence=["wall_like_geometry"],
        )
        prov.add_execution(exec1)
        
        self.assertEqual(len(prov.pipeline_executions), 1)
        self.assertEqual(prov.classifier_confidence, 0.85)
    
    def test_cumulative_confidence_geometric_mean(self):
        prov = EntityProvenance(
            entity_id="e1",
            normalization_confidence=0.90,
            semantic_confidence=0.80,
            classifier_confidence=0.85,
        )
        cumulative = prov.compute_cumulative_confidence()
        
        # Geometric mean of 0.90, 0.80, 0.85
        expected = (0.90 * 0.80 * 0.85) ** (1/3)
        self.assertAlmostEqual(cumulative, expected, places=4)
    
    def test_quality_rating_high(self):
        prov = EntityProvenance(
            entity_id="e1",
            normalization_confidence=0.95,
            semantic_confidence=0.90,
            classifier_confidence=0.88,
        )
        prov.compute_cumulative_confidence()
        
        self.assertEqual(prov.quality_rating, "high")
    
    def test_quality_rating_medium(self):
        prov = EntityProvenance(
            entity_id="e1",
            normalization_confidence=0.70,
            semantic_confidence=0.65,
            classifier_confidence=0.68,
        )
        prov.compute_cumulative_confidence()
        
        self.assertEqual(prov.quality_rating, "medium")
    
    def test_to_dict_serialization(self):
        prov = EntityProvenance(
            entity_id="e1",
            source_refs=["10", "11"],
            normalization_confidence=0.90,
        )
        prov.compute_cumulative_confidence()
        
        data = prov.to_dict()
        self.assertEqual(data["entity_id"], "e1")
        self.assertEqual(data["source_refs"], ["10", "11"])
        self.assertEqual(data["quality_rating"], "high")
    
    def test_from_dict_reconstruction(self):
        original = EntityProvenance(
            entity_id="e1",
            source_refs=["10", "11"],
            normalization_confidence=0.90,
            semantic_confidence=0.85,
        )
        original.compute_cumulative_confidence()
        
        data = original.to_dict()
        restored = EntityProvenance.from_dict(data)
        
        self.assertEqual(restored.entity_id, "e1")
        self.assertEqual(restored.source_refs, ["10", "11"])
        self.assertEqual(restored.normalization_confidence, 0.90)


class TestProvAnnStore(unittest.TestCase):
    """Tests for provenance repository."""
    
    def test_add_and_retrieve_entity(self):
        store = ProvAnnStore(document_name="test.dxf")
        
        prov = EntityProvenance(entity_id="e1", normalization_confidence=0.90)
        store.add_entity(prov)
        
        retrieved = store.get_entity("e1")
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.entity_id, "e1")
    
    def test_summary_generation(self):
        store = ProvAnnStore(document_name="test.dxf")
        
        # Add entities with different quality levels
        high_prov = EntityProvenance(
            entity_id="high",
            normalization_confidence=0.95,
            semantic_confidence=0.92,
        )
        high_prov.compute_cumulative_confidence()
        store.add_entity(high_prov)
        
        low_prov = EntityProvenance(entity_id="low", normalization_confidence=0.40)
        low_prov.compute_cumulative_confidence()
        store.add_entity(low_prov)
        
        summary = store.summary()
        
        self.assertEqual(summary["total_entities"], 2)
        self.assertEqual(summary["high_quality"], 1)
        self.assertEqual(summary["low_quality"], 1)
    
    def test_empty_store_summary(self):
        store = ProvAnnStore(document_name="empty.dxf")
        summary = store.summary()
        
        self.assertEqual(summary["total_entities"], 0)
        self.assertEqual(summary["average_cumulative_confidence"], 0.0)


if __name__ == "__main__":
    unittest.main()
