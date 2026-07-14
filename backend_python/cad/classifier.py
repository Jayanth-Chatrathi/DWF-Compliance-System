"""CAD entity classifier for Phase 13 / 13.5.

Converts semantic primitives (LINE / POLYLINE / TEXT / POINT / UNKNOWN)
into engineering types (WALL / DOOR / WINDOW / ROOM / DIMENSION / SYMBOL /
TEXT / ARC / CIRCLE / BLOCK / HATCH / LEADER).

All decisions use additive confidence scoring.
The default is UNKNOWN when evidence is insufficient.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from domain_profiles import resolve_domain_profile

from .layers import LayerPurpose, LayerInfo
from .layer_classifier import classify_by_layer  # FIX #3: Layer-based fallback
from .models import CADEntityType, CLASSIFICATION_THRESHOLD
from .spatial import bbox_from_points, line_length

# ── text-content heuristics ──────────────────────────────────────────────────

_DIMENSION_RE = re.compile(
    r"""
    \d+\s*(?:mm|cm|m|ft|in|'|")   |   # e.g.  2400mm  3.0m  8ft
    ^\s*[\d.,]+\s*$                |   # bare number
    \\A[01];                           # AutoCAD MTEXT alignment code
    """,
    re.VERBOSE | re.IGNORECASE,
)

def _clean_text(raw: Optional[str]) -> str:
    if not raw:
        return ""
    # Strip AutoCAD MTEXT formatting codes  {\P ... } \\A1; etc.
    text = re.sub(r"\\[A-Za-z][^;]*;", "", raw)
    text = re.sub(r"\{[^}]*\}", "", text)
    return text.strip()


# ── scoring constants ─────────────────────────────────────────────────────────

_W_LAYER_MATCH    = 0.35   # layer purpose matches candidate type
_W_LAYER_PARTIAL  = 0.15   # layer partially matches (lower confidence layer)
_W_LENGTH_SIGNAL  = 0.22   # length in wall-likely range
_W_ASPECT_RATIO   = 0.12   # very elongated bounding box → wall
_W_TEXT_DIMENSION = 0.30   # text looks like a dimension
_W_TEXT_ROOM      = 0.28   # text looks like a room label
_W_CLOSED_POLY    = 0.30   # closed polyline → room candidate
_W_SMALL_POLY     = 0.20   # small closed polyline → door/window symbol
_W_SEM_CONFIDENCE = 0.30   # carry-over of semantic-layer confidence


class EntityClassifier:
    def __init__(
        self,
        layer_table: Optional[Dict[str, LayerInfo]] = None,
        wall_length_min: float = 200.0,
        wall_length_max: float = 50_000.0,
        domain_profile: str = "building",
        # Context maps — populated by KnowledgeBuilder for a second pass
        wall_entity_ids: Optional[Set[str]] = None,
    ) -> None:
        self._layers = layer_table or {}
        self._wall_min = wall_length_min
        self._wall_max = wall_length_max
        self._domain_terms = resolve_domain_profile(domain_profile)
        self._room_label_re = _compile_keyword_regex(self._domain_terms.get("room_label_terms", []))
        self._wall_ids: Set[str] = wall_entity_ids or set()

    def classify(self, entity: Dict[str, Any]) -> Tuple[CADEntityType, float, List[str]]:
        """Return (cad_type, confidence, evidence) for one semantic entity dict."""
        ptype = entity.get("primitive_type", entity.get("type", "UNKNOWN"))
        sem_conf = entity.get("confidence", 0.0)
        geo = entity.get("geometry") or {}
        layer_name = entity.get("layer") or ""
        text_raw = entity.get("text_content") or geo.get("text") or ""
        text = _clean_text(text_raw)

        if ptype in {"TEXT", "MTEXT"}:
            return self._classify_text(entity, text, layer_name, sem_conf)
        if ptype == "LINE":
            return self._classify_line(entity, geo, layer_name, sem_conf)
        if ptype in {"POLYLINE", "LWPOLYLINE", "SPLINE"}:
            return self._classify_polyline(entity, geo, layer_name, sem_conf)
        if ptype == "ARC":
            score = sem_conf * _W_SEM_CONFIDENCE + 0.45
            return CADEntityType.ARC, min(score, 1.0), ["primitive_is_arc"]
        if ptype == "CIRCLE":
            score = sem_conf * _W_SEM_CONFIDENCE + 0.45
            return CADEntityType.CIRCLE, min(score, 1.0), ["primitive_is_circle"]
        if ptype == "DIMENSION":
            score = sem_conf * _W_SEM_CONFIDENCE + 0.45
            return CADEntityType.DIMENSION, min(score, 1.0), ["primitive_is_dimension"]
        if ptype in {"BLOCK", "INSERT"}:
            score = sem_conf * _W_SEM_CONFIDENCE + 0.40
            return CADEntityType.BLOCK, min(score, 1.0), ["primitive_is_block"]
        if ptype == "HATCH":
            score = sem_conf * _W_SEM_CONFIDENCE + 0.40
            return CADEntityType.HATCH, min(score, 1.0), ["primitive_is_hatch"]
        if ptype == "POINT":
            return CADEntityType.UNKNOWN, sem_conf * 0.5, ["point_type_unclassified"]
        return CADEntityType.UNKNOWN, 0.0, ["unknown_primitive"]

    # ── private ───────────────────────────────────────────────────────────────

    def _classify_text(
        self,
        entity: Dict[str, Any],
        text: str,
        layer_name: str,
        sem_conf: float,
    ) -> Tuple[CADEntityType, float, List[str]]:
        score = sem_conf * _W_SEM_CONFIDENCE
        evidence: List[str] = ["primitive_is_text"]

        if _DIMENSION_RE.search(text):
            score += _W_TEXT_DIMENSION
            evidence.append("text_content_looks_like_dimension")
        if self._room_label_re.search(text):
            score += _W_TEXT_ROOM
            evidence.append("text_content_looks_like_room_label")
        layer_bonus, layer_ev = self._layer_bonus(layer_name, [LayerPurpose.ANNOTATION, LayerPurpose.DIMENSION])
        score += layer_bonus
        evidence.extend(layer_ev)

        if score < CLASSIFICATION_THRESHOLD:
            # FIX #3: Try layer-based fallback before returning TEXT
            result_type, result_score, result_evidence = self._apply_layer_fallback(
                layer_name, CADEntityType.TEXT, max(score, 0.30), evidence
            )
            return result_type, result_score, result_evidence

        # Prefer DIMENSION if dimension regex matched more strongly
        dim_score = _W_TEXT_DIMENSION if _DIMENSION_RE.search(text) else 0
        room_score = _W_TEXT_ROOM if self._room_label_re.search(text) else 0
        if dim_score > room_score:
            return CADEntityType.DIMENSION, min(score, 1.0), evidence
        return CADEntityType.TEXT, min(score, 1.0), evidence

    def _classify_line(
        self,
        entity: Dict[str, Any],
        geo: Dict[str, Any],
        layer_name: str,
        sem_conf: float,
    ) -> Tuple[CADEntityType, float, List[str]]:
        score = sem_conf * _W_SEM_CONFIDENCE
        evidence: List[str] = ["primitive_is_line"]

        start = geo.get("start", [0.0, 0.0])
        end   = geo.get("end",   [0.0, 0.0])
        if start == [0.0, 0.0] and end == [0.0, 0.0]:
            evidence.append("zero_coordinate_geometry")
            # FIX #3: Try layer-based fallback for zero-coordinate geometry
            return self._apply_layer_fallback(layer_name, CADEntityType.UNKNOWN, score, evidence)

        length = line_length(start, end)
        if self._wall_min <= length <= self._wall_max:
            score += _W_LENGTH_SIGNAL
            evidence.append(f"length_{int(length)}_in_wall_range")

        # Aspect ratio: very elongated lines are wall candidates
        dx = abs(end[0] - start[0])
        dy = abs(end[1] - start[1])
        if dx > 0 and dy > 0:
            aspect = max(dx, dy) / min(dx, dy)
            if aspect > 5:
                score += _W_ASPECT_RATIO
                evidence.append(f"aspect_ratio_{round(aspect, 1)}_elongated")

        layer_bonus, layer_ev = self._layer_bonus(layer_name, [LayerPurpose.WALL])
        score += layer_bonus
        evidence.extend(layer_ev)

        if score >= CLASSIFICATION_THRESHOLD:
            return CADEntityType.WALL, min(score, 1.0), evidence
        
        # FIX #3: Try layer-based fallback before returning UNKNOWN
        return self._apply_layer_fallback(layer_name, CADEntityType.UNKNOWN, score, evidence)

    def _classify_polyline(
        self,
        entity: Dict[str, Any],
        geo: Dict[str, Any],
        layer_name: str,
        sem_conf: float,
    ) -> Tuple[CADEntityType, float, List[str]]:
        score = sem_conf * _W_SEM_CONFIDENCE
        evidence: List[str] = ["primitive_is_polyline"]

        points: List[List[float]] = geo.get("points", [])
        non_zero = [p for p in points if p != [0.0, 0.0]]
        if len(non_zero) < 2:
            evidence.append("insufficient_non_zero_points")
            # FIX #3: Try layer-based fallback for polylines with insufficient geometry
            return self._apply_layer_fallback(layer_name, CADEntityType.UNKNOWN, score, evidence)

        bbox = bbox_from_points(non_zero)

        # Closed polygon: check on ORIGINAL points so first==last closure is preserved
        is_closed = (
            len(points) >= 3
            and math.hypot(
                points[0][0] - points[-1][0],
                points[0][1] - points[-1][1]
            ) <= 10.0
        )
        if is_closed:
            score += _W_CLOSED_POLY
            evidence.append("closed_polyline_boundary")
            if bbox and bbox.area > 10_000:
                score += 0.15
                evidence.append("large_enclosed_area")
            layer_bonus, layer_ev = self._layer_bonus(layer_name, [LayerPurpose.ROOM, LayerPurpose.WALL])
            score += layer_bonus
            evidence.extend(layer_ev)
            if score >= CLASSIFICATION_THRESHOLD:
                return CADEntityType.ROOM, min(score, 1.0), evidence

        # Small polylines with 3-5 points → symbol / door / window / arc / circle
        if bbox and 2 <= len(non_zero) <= 6:
            w = bbox.width if bbox else 0
            h = bbox.height if bbox else 0
            area = bbox.area if bbox else 0

            # Circle: approximately square bounding box, 4–8 points
            if h > 0 and abs(w - h) / max(w, h) < 0.15 and len(non_zero) >= 4:
                score += _W_SMALL_POLY + 0.05
                evidence.append("square_bbox_circle_candidate")
                if score >= CLASSIFICATION_THRESHOLD:
                    return CADEntityType.CIRCLE, min(score, 1.0), evidence

            # Arc: non-closed, 3-6 points, moderate aspect
            if not is_closed and 3 <= len(non_zero) <= 6:
                score += _W_SMALL_POLY
                evidence.append("short_open_polyline_arc_candidate")
                if score >= CLASSIFICATION_THRESHOLD:
                    return CADEntityType.ARC, min(score, 1.0), evidence

            if area < 200_000:
                score += _W_SMALL_POLY
                evidence.append("small_closed_polyline_symbol_candidate")
                layer_bonus, layer_ev = self._layer_bonus(
                    layer_name, [LayerPurpose.DOOR, LayerPurpose.WINDOW]
                )
                score += layer_bonus
                evidence.extend(layer_ev)
                if score >= CLASSIFICATION_THRESHOLD:
                    layer_info = self._layers.get(layer_name)
                    if layer_info and layer_info.purpose == LayerPurpose.DOOR:
                        return CADEntityType.DOOR, min(score, 1.0), evidence
                    if layer_info and layer_info.purpose == LayerPurpose.WINDOW:
                        return CADEntityType.WINDOW, min(score, 1.0), evidence
                    return CADEntityType.SYMBOL, min(score, 1.0), evidence

        # Elongated polyline → wall
        if bbox and bbox.width > 0 and bbox.height > 0:
            aspect = max(bbox.width, bbox.height) / min(bbox.width, bbox.height)
            if aspect > 4 and max(bbox.width, bbox.height) > self._wall_min:
                score += _W_ASPECT_RATIO
                evidence.append(f"elongated_polyline_aspect_{round(aspect, 1)}")
                layer_bonus, layer_ev = self._layer_bonus(layer_name, [LayerPurpose.WALL])
                score += layer_bonus
                evidence.extend(layer_ev)
                if score >= CLASSIFICATION_THRESHOLD:
                    return CADEntityType.WALL, min(score, 1.0), evidence

        # FIX #3: Try layer-based fallback before returning UNKNOWN
        return self._apply_layer_fallback(layer_name, CADEntityType.UNKNOWN, score, evidence)

    def _layer_bonus(
        self, layer_name: str, target_purposes: List[str]
    ) -> Tuple[float, List[str]]:
        info = self._layers.get(layer_name)
        if not info:
            return 0.0, []
        if info.purpose in target_purposes:
            bonus = info.confidence * _W_LAYER_MATCH
            return bonus, [f"layer_purpose_{info.purpose.lower()}_conf_{round(info.confidence, 2)}"]
        return 0.0, []

    def _apply_layer_fallback(
        self,
        layer_name: str,
        current_type: CADEntityType,
        current_score: float,
        evidence: List[str],
    ) -> Tuple[CADEntityType, float, List[str]]:
        """FIX #3: As a FALLBACK, try to classify by layer name if score is too low.
        
        This handles cases where geometry is corrupted/missing but the DWF layer name
        provides a clear hint about entity type. Only applies if current confidence
        is insufficient (score < CLASSIFICATION_THRESHOLD).
        """
        # Don't override if already classified with good confidence
        if current_type != CADEntityType.UNKNOWN and current_score >= 0.35:
            return current_type, current_score, evidence
        
        # Try layer-based classification
        layer_type, layer_conf, pattern = classify_by_layer(layer_name)
        if not layer_type or layer_conf < 0.40:
            # Layer classification not confident enough
            return current_type, current_score, evidence
        
        # Convert string type name to CADEntityType
        try:
            cad_type = CADEntityType[layer_type.upper()]
        except (KeyError, AttributeError):
            return current_type, current_score, evidence
        
        # Use layer classification as fallback
        final_score = max(current_score, layer_conf * 0.85)  # Slightly reduce confidence for fallback
        evidence.append(f"fallback_layer_classification_{layer_type.lower()}_conf_{round(layer_conf, 2)}")
        
        return cad_type, min(final_score, 1.0), evidence


def _compile_keyword_regex(keywords: List[str]) -> re.Pattern[str]:
    words = [str(k).strip() for k in keywords if str(k).strip()]
    if not words:
        return re.compile(r"$^")
    escaped = "|".join(re.escape(word) for word in words)
    return re.compile(rf"(?:{escaped})\b", re.IGNORECASE)
