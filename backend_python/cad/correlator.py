"""Entity correlator: Groups primitives into higher-level engineering objects.

Maps collections of primitives (lines, arcs, polylines, text) to semantic objects:
- Door
- Window
- Room
- Symbol
- Label

Uses evidence-only, confidence-scored approach.
Never forces classification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from enum import Enum

from .matcher import Matcher


class CorrelatedType(Enum):
    """Higher-level object types from primitive grouping."""
    DOOR = "Door"
    WINDOW = "Window"
    ROOM = "Room"
    ROOM_LABEL = "RoomLabel"
    DIMENSION = "Dimension"
    ANNOTATION = "Annotation"
    COMPONENT = "Component"
    UNCORRELATED = "Uncorrelated"


@dataclass
class CorrelationResult:
    """Result of attempting to correlate a group of primitives."""
    primitive_ids: List[str]
    candidate_type: CorrelatedType
    confidence: float  # [0.0, 1.0]
    evidence: List[str]
    details: Dict[str, Any]
    
    def __repr__(self) -> str:
        return f"Correlation({self.candidate_type.value} @ {self.confidence:.2f}, {len(self.primitive_ids)} primitives)"


class EntityCorrelator:
    """Groups primitives into semantic objects."""
    
    # Correlation thresholds
    DOOR_CONFIDENCE_THRESHOLD = 0.60
    WINDOW_CONFIDENCE_THRESHOLD = 0.60
    ROOM_CONFIDENCE_THRESHOLD = 0.65
    
    @staticmethod
    def correlate_primitive_group(
        primitives: List[Dict[str, Any]],
        context: Dict[str, Any] = None,
    ) -> List[CorrelationResult]:
        """Attempt to correlate a group of primitives.
        
        Returns all viable correlations (candidate types) with confidence > 0.3.
        Caller chooses best match or rejects all.
        """
        
        if not primitives:
            return []
        
        context = context or {}
        results = []
        
        # Extract primitive types
        types = [p.get("primitive_type", "UNKNOWN") for p in primitives]
        type_counts = {}
        for t in types:
            type_counts[t] = type_counts.get(t, 0) + 1
        
        # Try door correlation
        door_result = EntityCorrelator._try_door_correlation(primitives, type_counts, context)
        if door_result and door_result.confidence > 0.3:
            results.append(door_result)
        
        # Try window correlation
        window_result = EntityCorrelator._try_window_correlation(primitives, type_counts, context)
        if window_result and window_result.confidence > 0.3:
            results.append(window_result)
        
        # Try room correlation
        room_result = EntityCorrelator._try_room_correlation(primitives, type_counts, context)
        if room_result and room_result.confidence > 0.3:
            results.append(room_result)
        
        # Try annotation/label
        label_result = EntityCorrelator._try_label_correlation(primitives, type_counts, context)
        if label_result and label_result.confidence > 0.3:
            results.append(label_result)
        
        return results
    
    @staticmethod
    def _try_door_correlation(
        primitives: List[Dict[str, Any]],
        type_counts: Dict[str, int],
        context: Dict[str, Any],
    ) -> Optional[CorrelationResult]:
        """Attempt to classify group as a door."""
        
        evidence = []
        confidence = 0.0
        
        # Doors typically have specific geometry patterns
        # LINE + ARC (swing)  OR  POLYLINE (frame)
        has_lines = type_counts.get("LINE", 0) > 0
        has_arcs = type_counts.get("ARC", 0) > 0
        has_polylines = type_counts.get("POLYLINE", 0) > 0
        
        # Check layer hints
        layer = context.get("layer", "")
        if "door" in layer.lower():
            evidence.append("layer_name_suggests_door")
            confidence += 0.30
        elif "opening" in layer.lower():
            evidence.append("layer_name_suggests_opening")
            confidence += 0.15
        
        # Check geometry pattern
        if (has_lines or has_arcs or has_polylines) and 1 <= len(primitives) <= 4:
            evidence.append("reasonable_primitive_count")
            confidence += 0.15
        
        # Check size hints from context
        if context.get("units"):
            evidence.append("has_context_units")
            confidence += 0.10
        
        # Check shared provenance (all primitives from same record range)
        src_records = []
        for p in primitives:
            prov = p.get("provenance", {})
            src_records.extend(prov.get("source_refs", prov.get("source_records", [])))
        if len(set(src_records)) <= len(primitives) * 2:
            evidence.append("tight_provenance_clustering")
            confidence += 0.10
        
        if confidence > 0.3:
            return CorrelationResult(
                primitive_ids=[p.get("entity_id", "?") for p in primitives],
                candidate_type=CorrelatedType.DOOR,
                confidence=min(0.95, confidence),
                evidence=evidence,
                details={
                    "type_counts": type_counts,
                    "layer": layer,
                    "primitive_count": len(primitives),
                },
            )
        
        return None
    
    @staticmethod
    def _try_window_correlation(
        primitives: List[Dict[str, Any]],
        type_counts: Dict[str, int],
        context: Dict[str, Any],
    ) -> Optional[CorrelationResult]:
        """Attempt to classify group as a window."""
        
        evidence = []
        confidence = 0.0
        
        # Windows typically have specific patterns
        has_lines = type_counts.get("LINE", 0) > 0
        has_polylines = type_counts.get("POLYLINE", 0) > 0
        
        layer = context.get("layer", "")
        if "window" in layer.lower():
            evidence.append("layer_name_suggests_window")
            confidence += 0.40
        elif "opening" in layer.lower():
            evidence.append("layer_name_suggests_opening")
            confidence += 0.15
        
        if (has_lines or has_polylines) and 1 <= len(primitives) <= 5:
            evidence.append("geometry_matches_window_pattern")
            confidence += 0.20
        
        if context.get("units"):
            evidence.append("has_context_units")
            confidence += 0.05
        
        if confidence > 0.3:
            return CorrelationResult(
                primitive_ids=[p.get("entity_id", "?") for p in primitives],
                candidate_type=CorrelatedType.WINDOW,
                confidence=min(0.95, confidence),
                evidence=evidence,
                details={
                    "type_counts": type_counts,
                    "layer": layer,
                    "primitive_count": len(primitives),
                },
            )
        
        return None
    
    @staticmethod
    def _try_room_correlation(
        primitives: List[Dict[str, Any]],
        type_counts: Dict[str, int],
        context: Dict[str, Any],
    ) -> Optional[CorrelationResult]:
        """Attempt to classify group as a room boundary."""
        
        evidence = []
        confidence = 0.0
        
        # Rooms are typically closed polylines or set of connected lines
        has_polylines = type_counts.get("POLYLINE", 0) > 0
        has_lines = type_counts.get("LINE", 0) > 0
        
        # Check for "ROOM" in layer
        layer = context.get("layer", "")
        if "room" in layer.lower():
            evidence.append("layer_name_suggests_room")
            confidence += 0.45
        
        # Check for closed polygon geometry
        if has_polylines and len(primitives) >= 1:
            evidence.append("has_polyline_primitives")
            confidence += 0.20
        elif has_lines and len(primitives) >= 3:
            evidence.append("has_multiple_lines")
            confidence += 0.15
        
        if confidence > 0.3:
            return CorrelationResult(
                primitive_ids=[p.get("entity_id", "?") for p in primitives],
                candidate_type=CorrelatedType.ROOM,
                confidence=min(0.95, confidence),
                evidence=evidence,
                details={
                    "type_counts": type_counts,
                    "layer": layer,
                    "primitive_count": len(primitives),
                },
            )
        
        return None
    
    @staticmethod
    def _try_label_correlation(
        primitives: List[Dict[str, Any]],
        type_counts: Dict[str, int],
        context: Dict[str, Any],
    ) -> Optional[CorrelationResult]:
        """Attempt to classify group as a label/annotation."""
        
        evidence = []
        confidence = 0.0
        
        # Labels are typically TEXT primitives with optional leaders
        has_text = type_counts.get("TEXT", 0) > 0
        has_leaders = type_counts.get("LEADER", 0) > 0
        
        if has_text:
            evidence.append("contains_text_primitive")
            confidence += 0.50
            
            if has_leaders:
                evidence.append("has_leader_lines")
                confidence += 0.20
            elif len(primitives) == 1:
                evidence.append("single_text_primitive")
                confidence += 0.15
        
        if confidence > 0.3:
            result_type = CorrelatedType.ROOM_LABEL if "room" in context.get("layer", "").lower() \
                         else CorrelatedType.ANNOTATION
            
            return CorrelationResult(
                primitive_ids=[p.get("entity_id", "?") for p in primitives],
                candidate_type=result_type,
                confidence=min(0.95, confidence),
                evidence=evidence,
                details={
                    "type_counts": type_counts,
                    "layer": context.get("layer", ""),
                    "primitive_count": len(primitives),
                },
            )
        
        return None
