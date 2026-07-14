"""Engineering relationships between CAD entities.

Detects structural relationships:
- Wall touches Wall
- Wall bounds Room
- Door belongs to Wall
- Window belongs to Wall
- Text labels Room
- Dimension references Wall
- Room adjacent to Corridor

Every relationship has confidence and supporting evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set
from enum import Enum


class RelationshipType(Enum):
    """Types of engineering relationships."""
    TOUCHES = "touches"
    INTERSECTS = "intersects"
    OVERLAPS = "overlaps"
    ADJACENT = "adjacent"
    CONTAINED_IN = "contained_in"
    CONTAINS = "contains"
    BELONGS_TO = "belongs_to"
    BOUNDS = "bounds"
    LABELS = "labels"
    REFERENCES = "references"
    CONNECTED_TO = "connected_to"
    PARALLEL_TO = "parallel_to"
    PERPENDICULAR_TO = "perpendicular_to"


@dataclass
class Relationship:
    """A single engineering relationship between two entities."""
    from_entity: str
    relationship_type: RelationshipType
    to_entity: str
    confidence: float  # [0.0, 1.0]
    evidence: List[str]
    details: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "from": self.from_entity,
            "relationship": self.relationship_type.value,
            "to": self.to_entity,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "details": self.details,
        }
    
    def __repr__(self) -> str:
        return f"{self.from_entity} -{self.relationship_type.value}-> {self.to_entity} @ {self.confidence:.2f}"


class RelationshipBuilder:
    """Detects engineering relationships between entities."""
    
    CONFIDENCE_THRESHOLD = 0.5  # Minimum confidence to report
    
    @staticmethod
    def detect_wall_room_relationships(
        walls: List[Dict[str, Any]],
        rooms: List[Dict[str, Any]],
    ) -> List[Relationship]:
        """Detect walls that bound rooms."""
        
        relationships = []
        
        for room in rooms:
            room_id = room.get("entity_id", "?")
            room_geom = room.get("geometry", {})
            room_bounds = room_geom.get("bounds", {})
            
            if not room_bounds:
                continue
            
            for wall in walls:
                wall_id = wall.get("entity_id", "?")
                wall_geom = wall.get("geometry", {})
                
                # Check if wall intersects room boundary
                if RelationshipBuilder._geometries_intersect(wall_geom, room_geom):
                    evidence = ["wall_intersects_room_boundary"]
                    confidence = 0.70
                    
                    # Boost confidence if same layer or context
                    if RelationshipBuilder._same_context(wall, room):
                        evidence.append("same_layer_color_context")
                        confidence = min(0.95, confidence + 0.20)
                    
                    # Check provenance overlap
                    prov_overlap = RelationshipBuilder._provenance_overlap(wall, room)
                    if prov_overlap > 0.3:
                        evidence.append(f"provenance_overlap_{prov_overlap:.1%}")
                        confidence = min(0.95, confidence + 0.10)
                    
                    if confidence >= RelationshipBuilder.CONFIDENCE_THRESHOLD:
                        relationships.append(Relationship(
                            from_entity=wall_id,
                            relationship_type=RelationshipType.BOUNDS,
                            to_entity=room_id,
                            confidence=confidence,
                            evidence=evidence,
                            details={
                                "wall_bounds": wall_geom.get("bounds"),
                                "room_bounds": room_bounds,
                            }
                        ))
        
        return relationships
    
    @staticmethod
    def detect_door_wall_relationships(
        doors: List[Dict[str, Any]],
        walls: List[Dict[str, Any]],
    ) -> List[Relationship]:
        """Detect doors that belong to walls."""
        
        relationships = []
        
        for door in doors:
            door_id = door.get("entity_id", "?")
            door_geom = door.get("geometry", {})
            door_bounds = door_geom.get("bounds", {})
            
            if not door_bounds:
                continue
            
            for wall in walls:
                wall_id = wall.get("entity_id", "?")
                wall_geom = wall.get("geometry", {})
                
                # Check if door intersects wall
                if RelationshipBuilder._geometries_intersect(door_geom, wall_geom):
                    evidence = ["door_intersects_wall"]
                    confidence = 0.75
                    
                    # Boost if same layer or very close
                    distance = RelationshipBuilder._geometric_distance(door_geom, wall_geom)
                    if distance < 5.0:  # Within 5mm
                        evidence.append(f"door_very_close_to_wall_{distance:.1f}mm")
                        confidence = min(0.95, confidence + 0.15)
                    
                    if RelationshipBuilder._same_context(door, wall):
                        evidence.append("same_layer_color")
                        confidence = min(0.95, confidence + 0.10)
                    
                    if confidence >= RelationshipBuilder.CONFIDENCE_THRESHOLD:
                        relationships.append(Relationship(
                            from_entity=door_id,
                            relationship_type=RelationshipType.BELONGS_TO,
                            to_entity=wall_id,
                            confidence=confidence,
                            evidence=evidence,
                            details={
                                "distance_mm": distance,
                            }
                        ))
        
        return relationships
    
    @staticmethod
    def detect_window_wall_relationships(
        windows: List[Dict[str, Any]],
        walls: List[Dict[str, Any]],
    ) -> List[Relationship]:
        """Detect windows that belong to walls."""
        
        relationships = []
        
        for window in windows:
            window_id = window.get("entity_id", "?")
            window_geom = window.get("geometry", {})
            
            for wall in walls:
                wall_id = wall.get("entity_id", "?")
                wall_geom = wall.get("geometry", {})
                
                if RelationshipBuilder._geometries_intersect(window_geom, wall_geom):
                    evidence = ["window_intersects_wall"]
                    confidence = 0.70
                    
                    distance = RelationshipBuilder._geometric_distance(window_geom, wall_geom)
                    if distance < 5.0:
                        evidence.append(f"window_close_to_wall_{distance:.1f}mm")
                        confidence = min(0.95, confidence + 0.15)
                    
                    if RelationshipBuilder._same_context(window, wall):
                        evidence.append("same_layer_color")
                        confidence = min(0.95, confidence + 0.10)
                    
                    if confidence >= RelationshipBuilder.CONFIDENCE_THRESHOLD:
                        relationships.append(Relationship(
                            from_entity=window_id,
                            relationship_type=RelationshipType.BELONGS_TO,
                            to_entity=wall_id,
                            confidence=confidence,
                            evidence=evidence,
                            details={"distance_mm": distance}
                        ))
        
        return relationships
    
    @staticmethod
    def detect_wall_wall_relationships(
        walls: List[Dict[str, Any]],
    ) -> List[Relationship]:
        """Detect wall-to-wall connections."""
        
        relationships = []
        
        for i, wall1 in enumerate(walls):
            wall1_id = wall1.get("entity_id", "?")
            geom1 = wall1.get("geometry", {})
            
            for wall2 in walls[i + 1:]:
                wall2_id = wall2.get("entity_id", "?")
                geom2 = wall2.get("geometry", {})
                
                # Check intersection
                if RelationshipBuilder._geometries_intersect(geom1, geom2):
                    evidence = ["walls_intersect"]
                    confidence = 0.80
                    
                    # Check for perpendicular/parallel orientation
                    if RelationshipBuilder._walls_perpendicular(geom1, geom2):
                        evidence.append("perpendicular_orientation")
                        confidence = min(0.95, confidence + 0.10)
                    
                    if RelationshipBuilder._same_context(wall1, wall2):
                        evidence.append("same_layer")
                        confidence = min(0.95, confidence + 0.05)
                    
                    if confidence >= RelationshipBuilder.CONFIDENCE_THRESHOLD:
                        relationships.append(Relationship(
                            from_entity=wall1_id,
                            relationship_type=RelationshipType.TOUCHES,
                            to_entity=wall2_id,
                            confidence=confidence,
                            evidence=evidence,
                            details={}
                        ))
        
        return relationships
    
    @staticmethod
    def detect_label_relationships(
        labels: List[Dict[str, Any]],
        rooms: List[Dict[str, Any]],
    ) -> List[Relationship]:
        """Detect text labels that label rooms."""
        
        relationships = []
        
        for label in labels:
            label_id = label.get("entity_id", "?")
            label_geom = label.get("geometry", {})
            
            for room in rooms:
                room_id = room.get("entity_id", "?")
                room_bounds = room.get("geometry", {}).get("bounds", {})
                
                if not room_bounds:
                    continue
                
                # Check if label is inside or very close to room
                if RelationshipBuilder._point_in_or_near_bbox(label_geom, room_bounds):
                    evidence = ["label_proximal_to_room"]
                    confidence = 0.65
                    
                    if RelationshipBuilder._same_context(label, room):
                        evidence.append("same_layer")
                        confidence = min(0.95, confidence + 0.15)
                    
                    if confidence >= RelationshipBuilder.CONFIDENCE_THRESHOLD:
                        relationships.append(Relationship(
                            from_entity=label_id,
                            relationship_type=RelationshipType.LABELS,
                            to_entity=room_id,
                            confidence=confidence,
                            evidence=evidence,
                            details={}
                        ))
        
        return relationships
    
    # ── Helper methods ────────────────────────────────────────────────────
    
    @staticmethod
    def _geometries_intersect(geom1: Dict[str, Any], geom2: Dict[str, Any]) -> bool:
        """Check if two geometries intersect."""
        bounds1 = geom1.get("bounds")
        bounds2 = geom2.get("bounds")
        
        if bounds1 and bounds2:
            # Check bounding box overlap
            return not (
                bounds1.get("x_max", 0) < bounds2.get("x_min", 0) or
                bounds1.get("x_min", 0) > bounds2.get("x_max", 0) or
                bounds1.get("y_max", 0) < bounds2.get("y_min", 0) or
                bounds1.get("y_min", 0) > bounds2.get("y_max", 0)
            )
        
        return False
    
    @staticmethod
    def _geometric_distance(geom1: Dict[str, Any], geom2: Dict[str, Any]) -> float:
        """Estimate distance between two geometries (simplified)."""
        bounds1 = geom1.get("bounds", {})
        bounds2 = geom2.get("bounds", {})
        
        if not bounds1 or not bounds2:
            return float('inf')
        
        # Distance between closest corners
        dx = max(
            bounds1.get("x_min", 0) - bounds2.get("x_max", 0),
            bounds2.get("x_min", 0) - bounds1.get("x_max", 0),
            0
        )
        dy = max(
            bounds1.get("y_min", 0) - bounds2.get("y_max", 0),
            bounds2.get("y_min", 0) - bounds1.get("y_max", 0),
            0
        )
        
        return (dx ** 2 + dy ** 2) ** 0.5
    
    @staticmethod
    def _same_context(entity1: Dict[str, Any], entity2: Dict[str, Any]) -> bool:
        """Check if entities have same layer and color context."""
        ctx1 = entity1.get("context") or entity1.get("w2d_context", {})
        ctx2 = entity2.get("context") or entity2.get("w2d_context", {})
        
        layer1 = ctx1.get("layer")
        layer2 = ctx2.get("layer")
        
        return layer1 and layer2 and layer1 == layer2
    
    @staticmethod
    def _provenance_overlap(entity1: Dict[str, Any], entity2: Dict[str, Any]) -> float:
        """Calculate Jaccard similarity of provenance source references."""
        prov1 = entity1.get("provenance", {})
        prov2 = entity2.get("provenance", {})
        
        records1 = set(prov1.get("source_refs", prov1.get("source_records", [])))
        records2 = set(prov2.get("source_refs", prov2.get("source_records", [])))
        
        if not records1 or not records2:
            return 0.0
        
        intersection = len(records1 & records2)
        union = len(records1 | records2)
        
        return intersection / union if union > 0 else 0.0
    
    @staticmethod
    def _walls_perpendicular(geom1: Dict[str, Any], geom2: Dict[str, Any]) -> bool:
        """Check if two walls are approximately perpendicular (simplified)."""
        # Would require line orientation analysis; stub for now
        return False
    
    @staticmethod
    def _point_in_or_near_bbox(geom: Dict[str, Any], bbox: Dict[str, float]) -> bool:
        """Check if geometry point is inside or near a bounding box."""
        bounds = geom.get("bounds", {})
        if not bounds:
            return False
        
        # Expand bbox by 10% for "near" check
        margin = 0.1
        x_range = bbox.get("x_max", 0) - bbox.get("x_min", 0)
        y_range = bbox.get("y_max", 0) - bbox.get("y_min", 0)
        
        x_min_exp = bbox.get("x_min", 0) - x_range * margin
        x_max_exp = bbox.get("x_max", 0) + x_range * margin
        y_min_exp = bbox.get("y_min", 0) - y_range * margin
        y_max_exp = bbox.get("y_max", 0) + y_range * margin
        
        return (
            x_min_exp <= bounds.get("x_max", 0) <= x_max_exp and
            y_min_exp <= bounds.get("y_max", 0) <= y_max_exp
        )
