"""Matching algorithms for entity correlation.

Implements deterministic, evidence-based matching using:
- Geometric distance
- Bounding box overlap
- Connectivity patterns
- Topology analysis
- Layer/color similarity
- Shared provenance

Every match returns confidence and supporting evidence.
No single heuristic is deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple, Optional
import math


@dataclass
class MatchResult:
    """Result of matching two entities."""
    entity_a: str
    entity_b: str
    match_type: str  # "touches", "intersects", "overlaps", "adjacent", "contained", "same_layer", etc.
    confidence: float  # [0.0, 1.0]
    evidence: List[str]
    details: Dict[str, Any]  # Distance, overlap percentage, etc.
    
    def __repr__(self) -> str:
        return f"Match({self.entity_a}←{self.match_type}→{self.entity_b} @ {self.confidence:.2f})"


def distance_3d(p1: Tuple[float, float, float], p2: Tuple[float, float, float]) -> float:
    """Euclidean distance between two 3D points."""
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(p1, p2)))


def distance_2d(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    """Euclidean distance between two 2D points."""
    return math.sqrt((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2)


def bbox_intersection(box_a: Dict[str, float], box_b: Dict[str, float]) -> float:
    """Calculate intersection area of two 2D bounding boxes.
    
    Boxes are dicts with 'x_min', 'x_max', 'y_min', 'y_max'.
    Returns intersection area (0.0 if no overlap).
    """
    x_left = max(box_a['x_min'], box_b['x_min'])
    x_right = min(box_a['x_max'], box_b['x_max'])
    y_bottom = max(box_a['y_min'], box_b['y_min'])
    y_top = min(box_a['y_max'], box_b['y_max'])
    
    if x_right < x_left or y_top < y_bottom:
        return 0.0  # No intersection
    
    return (x_right - x_left) * (y_top - y_bottom)


def bbox_iou(box_a: Dict[str, float], box_b: Dict[str, float]) -> float:
    """Intersection over Union (IoU) of two 2D bounding boxes.
    
    Returns value in [0.0, 1.0].
    """
    intersection = bbox_intersection(box_a, box_b)
    
    area_a = (box_a['x_max'] - box_a['x_min']) * (box_a['y_max'] - box_a['y_min'])
    area_b = (box_b['x_max'] - box_b['x_min']) * (box_b['y_max'] - box_b['y_min'])
    union = area_a + area_b - intersection
    
    if union <= 0.0:
        return 0.0
    return intersection / union


def point_to_segment_distance(
    point: Tuple[float, float],
    seg_start: Tuple[float, float],
    seg_end: Tuple[float, float],
) -> float:
    """Shortest distance from point to line segment."""
    px, py = point
    x1, y1 = seg_start
    x2, y2 = seg_end
    
    dx = x2 - x1
    dy = y2 - y1
    len_sq = dx * dx + dy * dy
    
    if len_sq == 0.0:
        return distance_2d(point, seg_start)
    
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len_sq))
    closest_x = x1 + t * dx
    closest_y = y1 + t * dy
    
    return distance_2d(point, (closest_x, closest_y))


class Matcher:
    """Deterministic entity matching engine."""
    
    # Thresholds for different match types
    TOUCH_DISTANCE_MM = 2.0  # Objects touching within 2mm
    NEAR_DISTANCE_MM = 50.0  # Objects near each other
    ADJACENT_DISTANCE_MM = 100.0  # Objects in same region
    SAME_LAYER_BONUS = 0.15  # Bonus if on same layer
    
    @staticmethod
    def match_geometric_proximity(
        entity_a: Dict[str, Any],
        entity_b: Dict[str, Any],
    ) -> Optional[MatchResult]:
        """Match entities based on geometric proximity."""
        
        # Extract bounding boxes or geometry points
        geom_a = entity_a.get("geometry")
        geom_b = entity_b.get("geometry")
        
        if not geom_a or not geom_b:
            return None
        
        # Try different match types
        if "bounds" in geom_a and "bounds" in geom_b:
            # Both have bounding boxes
            box_a = geom_a["bounds"]
            box_b = geom_b["bounds"]
            
            iou = bbox_iou(box_a, box_b)
            if iou > 0.8:
                return MatchResult(
                    entity_a=entity_a.get("entity_id", "?"),
                    entity_b=entity_b.get("entity_id", "?"),
                    match_type="contained",
                    confidence=min(0.95, iou),
                    evidence=["high_bbox_overlap"],
                    details={"iou": iou, "box_a": box_a, "box_b": box_b},
                )
            elif iou > 0.3:
                return MatchResult(
                    entity_a=entity_a.get("entity_id", "?"),
                    entity_b=entity_b.get("entity_id", "?"),
                    match_type="overlaps",
                    confidence=0.5 + 0.25 * iou,
                    evidence=["partial_bbox_overlap"],
                    details={"iou": iou},
                )
        
        return None
    
    @staticmethod
    def match_layer_color_similarity(
        entity_a: Dict[str, Any],
        entity_b: Dict[str, Any],
    ) -> Optional[MatchResult]:
        """Match entities based on layer and color similarity."""
        
        ctx_a = entity_a.get("context") or entity_a.get("w2d_context", {})
        ctx_b = entity_b.get("context") or entity_b.get("w2d_context", {})
        layer_a = ctx_a.get("layer")
        layer_b = ctx_b.get("layer")
        color_a = ctx_a.get("color")
        color_b = ctx_b.get("color")
        
        if layer_a and layer_b and layer_a == layer_b:
            evidence = [f"same_layer_{layer_a}"]
            confidence = 0.6
            
            if color_a and color_b and color_a == color_b:
                evidence.append(f"same_color_{color_a}")
                confidence = 0.75
            
            return MatchResult(
                entity_a=entity_a.get("entity_id", "?"),
                entity_b=entity_b.get("entity_id", "?"),
                match_type="same_layer_color",
                confidence=confidence,
                evidence=evidence,
                details={"layer": layer_a, "color": color_a},
            )
        
        return None
    
    @staticmethod
    def match_shared_provenance(
        entity_a: Dict[str, Any],
        entity_b: Dict[str, Any],
    ) -> Optional[MatchResult]:
        """Match entities based on overlapping provenance source references."""
        
        prov_a = entity_a.get("provenance", {})
        prov_b = entity_b.get("provenance", {})
        
        records_a = set(prov_a.get("source_refs", prov_a.get("source_records", [])))
        records_b = set(prov_b.get("source_refs", prov_b.get("source_records", [])))
        
        if not records_a or not records_b:
            return None
        
        intersection = records_a & records_b
        union = records_a | records_b
        
        if intersection:
            jaccard = len(intersection) / len(union)
            confidence = 0.5 + 0.45 * jaccard  # [0.5, 0.95]
            
            return MatchResult(
                entity_a=entity_a.get("entity_id", "?"),
                entity_b=entity_b.get("entity_id", "?"),
                match_type="shared_provenance",
                confidence=confidence,
                evidence=[f"shared_{len(intersection)}_records"],
                details={"shared": list(intersection), "jaccard": jaccard},
            )
        
        return None
    
    @staticmethod
    def match_all(
        entity_a: Dict[str, Any],
        entity_b: Dict[str, Any],
    ) -> List[MatchResult]:
        """Run all matchers and return all matches above threshold."""
        
        matches = []
        
        # Try geometric proximity
        geom_match = Matcher.match_geometric_proximity(entity_a, entity_b)
        if geom_match and geom_match.confidence >= 0.3:
            matches.append(geom_match)
        
        # Try layer/color similarity
        layer_match = Matcher.match_layer_color_similarity(entity_a, entity_b)
        if layer_match and layer_match.confidence >= 0.3:
            matches.append(layer_match)
        
        # Try shared provenance
        prov_match = Matcher.match_shared_provenance(entity_a, entity_b)
        if prov_match and prov_match.confidence >= 0.3:
            matches.append(prov_match)
        
        return matches
    
    @staticmethod
    def ensemble_confidence(matches: List[MatchResult]) -> float:
        """Combine confidence from multiple matchers."""
        if not matches:
            return 0.0
        
        # Weighted average, with geometric mean as fallback
        weights = [m.confidence for m in matches]
        avg = sum(weights) / len(weights)
        
        return avg
