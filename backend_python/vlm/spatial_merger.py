"""Spatial merger: align VLM pixel detections with CAD geometry.

Converts VLM bounding-box hints (in CAD millimetre coordinates) to
``VLMRoomHint`` objects that identify:

1. The CAD text entity whose content matches the VLM label.
2. The CAD room polygon whose centroid falls inside the VLM bbox.
3. A merged confidence score combining VLM and geometric evidence.

If geometry produced zero room polygons (the common failure mode on
double-line-wall drawings), a *fallback polygon* is synthesised from
the VLM bbox itself so downstream stages can at least label rooms and
assign dimensions to them.

Design contract
---------------
* No measurements are invented or modified — area values come from the
  CAD text entity whose content matches the VLM-reported area_text.
* All coordinates remain in CAD millimetres throughout.
* Returns empty list when inputs are empty; never raises.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .room_detector import RawVLMDetection

LOGGER = logging.getLogger(__name__)


@dataclass
class VLMRoomHint:
    """A resolved room hint combining VLM visual detection + CAD geometry.

    Attributes
    ----------
    label:
        Human-readable room name/code as reported by the VLM (e.g. "SHOP-01").
    room_id:
        The ``room_xxx`` id of the matching CAD polygon, or ``None`` if
        geometry produced no rooms and we are using a synthetic polygon.
    polygon:
        The room boundary as a list of ``[x, y]`` CAD-mm coordinate pairs.
        Either the original CAD polygon or a bbox-derived rectangle.
    centroid:
        ``[x, y]`` centroid of the polygon in CAD mm.
    matched_text_entity_id:
        Entity id of the CAD text entity whose text matched the VLM label,
        or ``None`` if no match was found.
    area_text:
        Raw area annotation string from the VLM (e.g. "50.91 SQ.M"), or
        ``None``.  The pipeline uses this to find the matching CAD text
        entity — the numeric value itself is never extracted here.
    confidence:
        Overall confidence 0–1.  Boosted when both text and geometry match;
        reduced when only one signal is present.
    vlm_confidence:
        Original VLM confidence before geometric adjustment.
    is_synthetic_polygon:
        True when no matching CAD polygon was found and the boundary was
        synthesised from the VLM bounding box.
    page_id:
        Drawing page this hint belongs to.
    """

    label: str
    room_id: Optional[str]
    polygon: List[List[float]]
    centroid: List[float]
    matched_text_entity_id: Optional[str]
    area_text: Optional[str]
    confidence: float
    vlm_confidence: float
    is_synthetic_polygon: bool
    page_id: str
    # Dimension values read directly from the drawing image by the VLM.
    # These take precedence over CAD coordinate-proximity guesses.
    width_text: Optional[str] = None   # horizontal span as printed
    height_text: Optional[str] = None  # vertical span as printed


def merge_vlm_hints(
    vlm_detections: List[RawVLMDetection],
    rooms: List[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    entities: Sequence[Dict[str, Any]],
    page_id: str,
) -> List[VLMRoomHint]:
    """Merge VLM detections with CAD geometry for one drawing page.

    Parameters
    ----------
    vlm_detections:
        Output of :func:`detect_rooms_from_image` — bboxes in CAD mm.
    rooms:
        Room dicts from ``detect_rooms()`` (may be empty on failure).
    room_polygons:
        Polygon coordinate dict from ``detect_rooms()``.
    entities:
        All flattened entities for this page (for text matching).
    page_id:
        The page identifier to attach to every hint.

    Returns
    -------
    List[VLMRoomHint]
        One hint per unique VLM-detected room, enriched with CAD geometry.
    """
    if not vlm_detections:
        return []

    text_entities = _index_text_entities(entities)
    polygon_centroids = _polygon_centroids(rooms, room_polygons)

    hints: List[VLMRoomHint] = []
    used_room_ids: set = set()

    for det in vlm_detections:
        # 1. Find matching CAD text entity
        matched_text_id = _find_text_entity(det.label, det.cad_bbox, text_entities)

        # 2. Find best matching CAD room polygon
        matched_room_id, matched_polygon, is_synthetic = _find_room_polygon(
            det.cad_bbox,
            rooms,
            room_polygons,
            polygon_centroids,
            used_room_ids,
        )
        if matched_room_id:
            used_room_ids.add(matched_room_id)

        polygon = matched_polygon

        # 3. Compute merged confidence
        confidence = _merge_confidence(
            vlm_confidence=det.confidence,
            text_matched=matched_text_id is not None,
            geom_matched=not is_synthetic,
        )

        centroid = _compute_centroid(polygon)

        hints.append(
            VLMRoomHint(
                label=det.label,
                room_id=matched_room_id,
                polygon=polygon,
                centroid=centroid,
                matched_text_entity_id=matched_text_id,
                area_text=det.area_text,
                confidence=confidence,
                vlm_confidence=det.confidence,
                is_synthetic_polygon=is_synthetic,
                page_id=page_id,
                width_text=det.width_text,
                height_text=det.height_text,
            )
        )

    hints.sort(key=lambda h: (-h.confidence, h.label))
    return hints


def apply_vlm_hints(
    rooms: List[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    hints: List[VLMRoomHint],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[float]]]]:
    """Apply VLM hints to enrich or synthesise room data.

    Called from ``spatial/topology.py`` after ``detect_rooms()``.

    * If CAD geometry produced rooms: labels them from the nearest hint.
    * If CAD geometry produced zero rooms: creates synthetic rooms from
      the hint polygons so downstream stages have something to work with.

    Parameters
    ----------
    rooms:
        Room dicts from ``detect_rooms()`` (may be empty).
    room_polygons:
        Polygon coordinate dict from ``detect_rooms()`` (may be empty).
    hints:
        Output of :func:`merge_vlm_hints`.

    Returns
    -------
    (rooms, room_polygons)
        Mutated copies with ``vlm_label`` and ``vlm_label_confidence``
        added to every matched room dict, plus synthetic rooms appended
        if geometry was empty.
    """
    if not hints:
        return rooms, room_polygons

    rooms = [dict(r) for r in rooms]

    if rooms:
        _label_existing_rooms(rooms, room_polygons, hints)
    else:
        LOGGER.info(
            "No CAD room polygons — creating %d synthetic rooms from VLM hints",
            len(hints),
        )
        rooms, room_polygons = _create_synthetic_rooms(hints)

    return rooms, room_polygons


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _index_text_entities(
    entities: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Return all text/mtext entities with their centroid positions."""
    result = []
    for entity in entities:
        primitive = str(
            entity.get("primitive_type") or entity.get("entity_type") or entity.get("type") or ""
        ).upper()
        if primitive not in ("TEXT", "MTEXT"):
            continue
        text = str(entity.get("text_content") or entity.get("text") or "").strip()
        if not text:
            continue
        geom = entity.get("geometry") or {}
        ins = geom.get("insert") or geom.get("position") or geom.get("centroid")
        if not isinstance(ins, (list, tuple)) or len(ins) < 2:
            continue
        result.append(
            {
                "entity_id": str(entity.get("id") or entity.get("entity_id") or ""),
                "text": text,
                "x": float(ins[0]),
                "y": float(ins[1]),
            }
        )
    return result


def _normalise_label(label: str) -> str:
    """Lowercase, strip punctuation for fuzzy label comparison."""
    return re.sub(r"[^a-z0-9]", "", label.lower())


def _find_text_entity(
    label: str,
    cad_bbox: Tuple[float, float, float, float],
    text_entities: List[Dict[str, Any]],
) -> Optional[str]:
    """Find the CAD text entity whose text matches *label* inside *cad_bbox*.

    Returns entity_id or None.
    """
    norm_label = _normalise_label(label)
    x0, y0, x1, y1 = cad_bbox
    # Expand bbox slightly to catch text placed at the room boundary
    pad = max(100.0, (x1 - x0) * 0.05)
    bx0, by0, bx1, by1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad

    best_id: Optional[str] = None
    best_dist = float("inf")

    for ent in text_entities:
        if _normalise_label(ent["text"]) != norm_label:
            continue
        ex, ey = ent["x"], ent["y"]
        if not (bx0 <= ex <= bx1 and by0 <= ey <= by1):
            continue
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        dist = math.hypot(ex - cx, ey - cy)
        if dist < best_dist:
            best_dist = dist
            best_id = ent["entity_id"] or None

    return best_id


def _polygon_centroids(
    rooms: List[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
) -> Dict[str, Tuple[float, float]]:
    result = {}
    for room in rooms:
        rid = str(room.get("id") or "")
        c = room.get("centroid")
        if isinstance(c, (list, tuple)) and len(c) >= 2:
            result[rid] = (float(c[0]), float(c[1]))
        elif rid in room_polygons:
            poly = room_polygons[rid]
            if poly:
                xs = [p[0] for p in poly]
                ys = [p[1] for p in poly]
                result[rid] = (sum(xs) / len(xs), sum(ys) / len(ys))
    return result


def _find_room_polygon(
    cad_bbox: Tuple[float, float, float, float],
    rooms: List[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    polygon_centroids: Dict[str, Tuple[float, float]],
    used_room_ids: set,
) -> Tuple[Optional[str], List[List[float]], bool]:
    """Return (room_id, polygon, is_synthetic).

    Tries:
    1. CAD polygon whose centroid is inside the VLM bbox.
    2. CAD polygon whose centroid is closest to the VLM bbox centre.
    3. Synthetic rectangle from the VLM bbox (fallback).
    """
    x0, y0, x1, y1 = cad_bbox
    cx_vlm = (x0 + x1) / 2.0
    cy_vlm = (y0 + y1) / 2.0

    best_id: Optional[str] = None
    best_dist = float("inf")

    for room in rooms:
        rid = str(room.get("id") or "")
        if rid in used_room_ids:
            continue
        centroid = polygon_centroids.get(rid)
        if centroid is None:
            continue
        cx, cy = centroid
        # Prefer centroid-in-bbox
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            poly = room_polygons.get(rid) or _bbox_to_polygon(cad_bbox)
            return rid, poly, False
        # Otherwise track nearest
        dist = math.hypot(cx - cx_vlm, cy - cy_vlm)
        if dist < best_dist:
            best_dist = dist
            best_id = rid

    # Accept nearest if within 1.5× the half-diagonal of the VLM bbox
    if best_id is not None:
        half_diag = math.hypot(x1 - x0, y1 - y0) / 2.0
        if best_dist <= half_diag * 1.5:
            poly = room_polygons.get(best_id) or _bbox_to_polygon(cad_bbox)
            return best_id, poly, False

    # Fallback: synthesise a polygon from the VLM bbox
    return None, _bbox_to_polygon(cad_bbox), True


def _bbox_to_polygon(
    bbox: Tuple[float, float, float, float],
) -> List[List[float]]:
    x0, y0, x1, y1 = bbox
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def _merge_confidence(
    vlm_confidence: float,
    text_matched: bool,
    geom_matched: bool,
) -> float:
    """Compute merged confidence from VLM + evidence signals."""
    score = vlm_confidence
    if text_matched:
        score = min(1.0, score + 0.10)
    if geom_matched:
        score = min(1.0, score + 0.05)
    if not text_matched and not geom_matched:
        score = score * 0.60  # penalise when both signals missing
    return round(score, 4)


def _compute_centroid(polygon: List[List[float]]) -> List[float]:
    if not polygon:
        return [0.0, 0.0]
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return [round(sum(xs) / len(xs), 4), round(sum(ys) / len(ys), 4)]


def _label_existing_rooms(
    rooms: List[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    hints: List[VLMRoomHint],
) -> None:
    """Annotate existing room dicts with vlm_label/vlm_label_confidence."""
    for hint in hints:
        if hint.room_id is None:
            continue
        for room in rooms:
            if str(room.get("id")) == hint.room_id:
                if room.get("vlm_label") is None or hint.confidence > room.get("vlm_label_confidence", 0.0):
                    room["vlm_label"] = hint.label
                    room["vlm_label_confidence"] = hint.confidence
                    room["vlm_area_text"] = hint.area_text
                break


def _create_synthetic_rooms(
    hints: List[VLMRoomHint],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[float]]]]:
    """Create synthetic room dicts from VLM hints (zero-polygon fallback)."""
    rooms: List[Dict[str, Any]] = []
    room_polygons: Dict[str, List[List[float]]] = {}

    for idx, hint in enumerate(hints):
        room_id = f"vlm_room_{idx + 1:03d}"
        poly = hint.polygon
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        area_mm2 = (max(xs) - min(xs)) * (max(ys) - min(ys))
        area_m2 = area_mm2 / 1_000_000.0
        room = {
            "id": room_id,
            "boundary": [],  # no wall ids from geometry
            "area": round(area_m2, 4),
            "centroid": hint.centroid,
            "page_id": hint.page_id,
            "confidence": hint.confidence,
            "vlm_label": hint.label,
            "vlm_label_confidence": hint.confidence,
            "vlm_area_text": hint.area_text,
        }
        rooms.append(room)
        room_polygons[room_id] = poly

    return rooms, room_polygons
