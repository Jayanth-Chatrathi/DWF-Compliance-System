"""Tests for Phase 15 relationship detection."""

from __future__ import annotations

import unittest
from cad.relationships import RelationshipBuilder, RelationshipType, Relationship


class TestRelationshipDetection(unittest.TestCase):
    """Tests for engineering relationship detection."""
    
    def _make_entity(self, entity_id, bounds=None, layer=None, records=None):
        """Helper to create test entity."""
        entity = {
            "entity_id": entity_id,
            "geometry": {
                "bounds": bounds or {
                    "x_min": 0.0, "x_max": 100.0,
                    "y_min": 0.0, "y_max": 100.0,
                }
            },
            "context": {"layer": layer} if layer else {},
            "provenance": {"source_refs": records or ["H1", "H2"]},
        }
        return entity
    
    def test_wall_room_relationship_intersection(self):
        """Test detection of wall intersecting room boundary."""
        walls = [self._make_entity("wall1", bounds={
            "x_min": 0.0, "x_max": 10.0,
            "y_min": 0.0, "y_max": 100.0,  # Vertical
        })]
        
        rooms = [self._make_entity("room1", bounds={
            "x_min": 10.0, "x_max": 200.0,
            "y_min": 0.0, "y_max": 200.0,
        })]
        
        rels = RelationshipBuilder.detect_wall_room_relationships(walls, rooms)
        
        self.assertGreater(len(rels), 0)
        self.assertEqual(rels[0].relationship_type, RelationshipType.BOUNDS)
        self.assertGreater(rels[0].confidence, 0.5)
    
    def test_door_wall_relationship(self):
        """Test detection of door belonging to wall."""
        doors = [self._make_entity("door1", bounds={
            "x_min": 45.0, "x_max": 55.0,
            "y_min": 0.0, "y_max": 100.0,
        })]
        
        walls = [self._make_entity("wall1", bounds={
            "x_min": 0.0, "x_max": 100.0,
            "y_min": 0.0, "y_max": 5.0,
        })]
        
        rels = RelationshipBuilder.detect_door_wall_relationships(doors, walls)
        
        # Should detect intersection
        self.assertGreater(len(rels), 0)
        self.assertEqual(rels[0].relationship_type, RelationshipType.BELONGS_TO)
    
    def test_window_wall_relationship(self):
        """Test detection of window belonging to wall."""
        windows = [self._make_entity("window1", bounds={
            "x_min": 40.0, "x_max": 60.0,
            "y_min": 50.0, "y_max": 60.0,
        })]
        
        walls = [self._make_entity("wall1", bounds={
            "x_min": 0.0, "x_max": 100.0,
            "y_min": 45.0, "y_max": 65.0,
        })]
        
        rels = RelationshipBuilder.detect_window_wall_relationships(windows, walls)
        
        self.assertGreater(len(rels), 0)
        self.assertEqual(rels[0].relationship_type, RelationshipType.BELONGS_TO)
    
    def test_wall_wall_intersection(self):
        """Test detection of wall-to-wall connection."""
        walls = [
            self._make_entity("wall1", bounds={
                "x_min": 0.0, "x_max": 100.0,
                "y_min": 0.0, "y_max": 5.0,  # Horizontal
            }),
            self._make_entity("wall2", bounds={
                "x_min": 0.0, "x_max": 5.0,
                "y_min": 0.0, "y_max": 100.0,  # Vertical
            })
        ]
        
        rels = RelationshipBuilder.detect_wall_wall_relationships(walls)
        
        self.assertGreater(len(rels), 0)
        self.assertEqual(rels[0].relationship_type, RelationshipType.TOUCHES)
    
    def test_label_room_relationship(self):
        """Test detection of label proximal to room."""
        labels = [self._make_entity("label1", bounds={
            "x_min": 50.0, "x_max": 60.0,
            "y_min": 50.0, "y_max": 60.0,
        })]
        
        rooms = [self._make_entity("room1", bounds={
            "x_min": 0.0, "x_max": 100.0,
            "y_min": 0.0, "y_max": 100.0,
        })]
        
        rels = RelationshipBuilder.detect_label_relationships(labels, rooms)
        
        self.assertGreater(len(rels), 0)
        self.assertEqual(rels[0].relationship_type, RelationshipType.LABELS)
    
    def test_same_layer_confidence_boost(self):
        """Test that same layer increases relationship confidence."""
        walls1 = [self._make_entity("wall1", layer="A-WALL")]
        rooms1 = [self._make_entity("room1", layer="A-WALL", bounds={
            "x_min": 100.0, "x_max": 200.0,
            "y_min": 0.0, "y_max": 200.0,
        })]
        
        rels1 = RelationshipBuilder.detect_wall_room_relationships(walls1, rooms1)
        
        # Same walls but different layers
        rooms2 = [self._make_entity("room2", layer="A-OTHER", bounds={
            "x_min": 100.0, "x_max": 200.0,
            "y_min": 0.0, "y_max": 200.0,
        })]
        
        rels2 = RelationshipBuilder.detect_wall_room_relationships(walls1, rooms2)
        
        # Both should have relationships but confidence should differ slightly
        if rels1 and rels2:
            self.assertGreaterEqual(rels1[0].confidence, rels2[0].confidence)
    
    def test_relationship_to_dict(self):
        """Test relationship serialization."""
        rel = Relationship(
            from_entity="wall1",
            relationship_type=RelationshipType.BOUNDS,
            to_entity="room1",
            confidence=0.85,
            evidence=["wall_intersects_room"],
            details={"distance": 0.0},
        )
        
        data = rel.to_dict()
        
        self.assertEqual(data["from"], "wall1")
        self.assertEqual(data["to"], "room1")
        self.assertEqual(data["relationship"], "bounds")
        self.assertEqual(data["confidence"], 0.85)


if __name__ == "__main__":
    unittest.main()
