"""Geometry object builder for Phase 12 W2D semantic mapping.

Converts per-record coordinate + text extraction results into typed geometry
objects.  No opcode semantics are hardcoded; the caller already determined the
entity type.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .coordinate import CoordResult, best_extraction
from .entities import (
    AnyGeometry,
    EntityType,
    LineGeometry,
    PointGeometry,
    PolylineGeometry,
    TextGeometry,
)


def build_geometry(
    entity_type: EntityType,
    payload: bytes,
    text_candidates: Dict[str, List[str]],
) -> Optional[AnyGeometry]:
    """Return a geometry object appropriate for the entity type, or None."""
    if entity_type == EntityType.LINE:
        return _build_line(payload)
    if entity_type == EntityType.POLYLINE:
        return _build_polyline(payload)
    if entity_type == EntityType.POINT:
        return _build_point(payload)
    if entity_type == EntityType.TEXT:
        return _build_text(payload, text_candidates)
    return None


# ── per-type builders ─────────────────────────────────────────────────────────

def _build_line(payload: bytes) -> Optional[LineGeometry]:
    result = best_extraction(payload)
    if result is None or len(result.pairs) < 2:
        return None
    start = list(result.pairs[0])
    end = list(result.pairs[1])
    return LineGeometry(start=[round(start[0], 6), round(start[1], 6)],
                        end=[round(end[0], 6), round(end[1], 6)])


def _build_polyline(payload: bytes) -> Optional[PolylineGeometry]:
    result = best_extraction(payload)
    if result is None or len(result.pairs) < 2:
        return None
    return PolylineGeometry(points=result.as_lists())


def _build_point(payload: bytes) -> Optional[PointGeometry]:
    result = best_extraction(payload)
    if result is None or not result.pairs:
        return None
    pair = result.pairs[0]
    return PointGeometry(position=[round(float(pair[0]), 6), round(float(pair[1]), 6)])


def _build_text(
    payload: bytes,
    text_candidates: Dict[str, List[str]],
) -> Optional[TextGeometry]:
    # Pick the first non-empty text string
    text: Optional[str] = None
    for source in ("ascii", "utf16"):
        candidates = text_candidates.get(source, [])
        if candidates:
            text = candidates[0]
            break
    if text is None:
        return None

    # Try to extract a position; fall back to [0.0, 0.0] if unavailable
    result = best_extraction(payload)
    if result and result.pairs:
        pair = result.pairs[0]
        position = [round(float(pair[0]), 6), round(float(pair[1]), 6)]
    else:
        position = [0.0, 0.0]

    return TextGeometry(position=position, text=text)
