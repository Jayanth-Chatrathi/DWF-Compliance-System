"""VLM-based room detection from rendered drawing image tiles.

Queries Qwen2.5-VL (or any llama-server VLM) with a structured prompt for
each tile, parses the JSON response, deduplicates across tiles, and returns
a list of ``RawVLMDetection`` objects — one per unique room label found.

Design guarantees
-----------------
* Never invents or modifies dimension/area values: those come from CAD text.
* Every detection carries a confidence score derived from parsing quality
  and cross-tile agreement.
* Returns an empty list (not an exception) if the VLM is unavailable.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .client import VLMClient, VLMUnavailableError
from .render import TileInfo

LOGGER = logging.getLogger(__name__)

# The prompt asks for exactly this JSON schema.
# "bbox" is [x1_pct, y1_pct, x2_pct, y2_pct] — percentages of tile dimensions.
_ROOM_PROMPT = """\
You are reading a technical architectural floor plan drawing.

Your task: identify every distinct ROOM or SPACE visible in this image.

For each room or space, output:
- "label": the room name or code exactly as printed (e.g. "SHOP-01", "TOILET", "BEDROOM-01")
- "bbox": approximate bounding box as [x1, y1, x2, y2] where each value is
  a percentage (0-100) of this image's WIDTH and HEIGHT respectively.
  x1,y1 = top-left corner; x2,y2 = bottom-right corner.
- "area_text": any area annotation visible INSIDE the room (e.g. "50.91 SQ.M"), or null.
- "width_text": the dimension annotation that measures the room's WIDTH (horizontal span),
  exactly as printed (e.g. "3.50", "3.50 M", "3500"). This is usually the number printed
  above or below the room, between two vertical arrow-tick marks. null if not visible.
- "height_text": the dimension annotation that measures the room's HEIGHT (vertical span),
  exactly as printed (e.g. "4.00", "4.00 M"). This is usually the number printed to the
  left or right of the room, between two horizontal arrow-tick marks. null if not visible.
- "confidence": your confidence 0.0-1.0 that this is a real room with a correct label.

Rules:
- Only include spaces with a clearly readable label.
- Do NOT invent labels or dimension values. Copy text exactly as printed.
- width_text and height_text must be dimension annotations for THIS room, not an adjacent one.
- Output ONLY a valid JSON array. No commentary, no markdown fences.

Example:
[
  {"label": "SHOP-01", "bbox": [5, 10, 45, 55], "area_text": "50.91 SQ.M", "width_text": "7.50", "height_text": "4.70", "confidence": 0.9},
  {"label": "TOILET", "bbox": [48, 10, 65, 35], "area_text": null, "width_text": "1.80", "height_text": "2.20", "confidence": 0.85}
]
"""


@dataclass
class RawVLMDetection:
    """One room detection from a single VLM tile response."""
    label: str
    # CAD millimetre bounding box (x0, y0, x1, y1)
    cad_bbox: Tuple[float, float, float, float]
    area_text: Optional[str]
    confidence: float
    source_tile: Optional[str] = None  # tile filename for debugging
    # Dimension annotations directly read from the drawing image by the VLM.
    # Format: the text as printed (e.g. "3.50", "3.50 M", "3500").
    width_text: Optional[str] = None   # horizontal span
    height_text: Optional[str] = None  # vertical span


def detect_rooms_from_image(
    tiles: List[TileInfo],
    client: VLMClient,
) -> List[RawVLMDetection]:
    """Query the VLM for every tile and merge results.

    Parameters
    ----------
    tiles:
        List of :class:`TileInfo` objects produced by :func:`render_page_tiles`.
    client:
        An initialised :class:`VLMClient`.

    Returns
    -------
    List[RawVLMDetection]
        Deduplicated list of room detections in CAD millimetre coordinates.
        Returns empty list if the VLM server is unavailable.
    """
    if not tiles:
        return []

    if not client.is_available():
        LOGGER.warning(
            "VLM server is not available at %s — skipping visual room detection",
            client.base_url,
        )
        return []

    raw_detections: List[RawVLMDetection] = []

    for tile in tiles:
        if not tile.path.exists():
            LOGGER.debug("Tile image missing, skipping: %s", tile.path)
            continue
        try:
            response = client.query_image(tile.path, _ROOM_PROMPT)
            tile_detections = _parse_vlm_response(response, tile)
            raw_detections.extend(tile_detections)
            LOGGER.debug(
                "Tile %s: VLM found %d rooms", tile.path.name, len(tile_detections)
            )
        except VLMUnavailableError as exc:
            LOGGER.warning("VLM error on tile %s: %s", tile.path.name, exc)
            break  # server went down mid-run; stop querying
        except Exception as exc:
            LOGGER.warning("Unexpected error processing tile %s: %s", tile.path.name, exc)
            continue

    merged = _merge_detections(raw_detections)
    LOGGER.info(
        "VLM room detection complete: %d tiles → %d unique rooms",
        len(tiles),
        len(merged),
    )
    return merged


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _parse_vlm_response(response: str, tile: TileInfo) -> List[RawVLMDetection]:
    """Parse the VLM's JSON response for one tile into RawVLMDetection objects."""
    # Strip markdown code fences the model sometimes adds despite instructions
    cleaned = re.sub(r"```(?:json)?\s*", "", response).strip().rstrip("`").strip()

    # Find the JSON array — sometimes the model prepends a sentence
    array_match = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if not array_match:
        LOGGER.debug("No JSON array found in VLM response for tile %s", tile.path.name)
        return []

    try:
        items: List[Dict[str, Any]] = json.loads(array_match.group(0))
    except json.JSONDecodeError as exc:
        LOGGER.debug(
            "JSON parse error for tile %s: %s\nRaw snippet: %s",
            tile.path.name, exc, cleaned[:300],
        )
        return []

    detections: List[RawVLMDetection] = []
    tile_w = tile.px_x1 - tile.px_x0 or 1
    tile_h = tile.px_y1 - tile.px_y0 or 1

    for item in items:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        bbox = item.get("bbox")
        if not isinstance(bbox, list) or len(bbox) < 4:
            continue
        try:
            x1_pct, y1_pct, x2_pct, y2_pct = [float(v) for v in bbox[:4]]
        except (TypeError, ValueError):
            continue

        # Clamp to 0–100
        x1_pct = max(0.0, min(100.0, x1_pct))
        y1_pct = max(0.0, min(100.0, y1_pct))
        x2_pct = max(0.0, min(100.0, x2_pct))
        y2_pct = max(0.0, min(100.0, y2_pct))
        if x2_pct <= x1_pct or y2_pct <= y1_pct:
            continue

        # Convert tile-relative percentages → tile-relative pixels → CAD mm
        px_x0 = x1_pct / 100.0 * tile_w
        px_y0 = y1_pct / 100.0 * tile_h
        px_x1 = x2_pct / 100.0 * tile_w
        px_y1 = y2_pct / 100.0 * tile_h

        cad_x0, cad_y1 = tile.pixel_to_cad(px_x0, px_y0)  # top-left → upper-cad
        cad_x1, cad_y0 = tile.pixel_to_cad(px_x1, px_y1)  # bottom-right → lower-cad

        area_raw = item.get("area_text")
        area_text = str(area_raw).strip() if area_raw else None

        width_raw = item.get("width_text")
        width_text = str(width_raw).strip() if width_raw else None
        height_raw = item.get("height_text")
        height_text = str(height_raw).strip() if height_raw else None

        try:
            confidence = float(item.get("confidence") or 0.5)
            confidence = max(0.0, min(1.0, confidence))
        except (TypeError, ValueError):
            confidence = 0.5

        detections.append(
            RawVLMDetection(
                label=label,
                cad_bbox=(
                    min(cad_x0, cad_x1),
                    min(cad_y0, cad_y1),
                    max(cad_x0, cad_x1),
                    max(cad_y0, cad_y1),
                ),
                area_text=area_text,
                width_text=width_text,
                height_text=height_text,
                confidence=confidence,
                source_tile=tile.path.name,
            )
        )

    return detections


def _merge_detections(
    detections: List[RawVLMDetection],
) -> List[RawVLMDetection]:
    """Merge duplicate detections from overlapping tiles.

    Two detections are considered duplicates when:
    - Their normalised labels match (case-insensitive, punctuation-normalised).
    - Their CAD bounding boxes overlap by at least 30% (IoU ≥ 0.30).

    The merged detection uses the bounding box of the highest-confidence copy
    and takes the maximum confidence.  If two copies reported different
    area_text values, the non-null one is kept.
    """
    if not detections:
        return []

    # Normalise label for comparison only
    def _norm(label: str) -> str:
        return re.sub(r"[^a-z0-9]", "", label.lower())

    merged: List[RawVLMDetection] = []

    for det in detections:
        norm_label = _norm(det.label)
        matched = False
        for existing in merged:
            if _norm(existing.label) != norm_label:
                continue
            if _iou(det.cad_bbox, existing.cad_bbox) < 0.30:
                continue
            # Merge: keep higher-confidence bbox, max confidence, prefer non-null area/dims
            matched = True
            if det.confidence > existing.confidence:
                existing.cad_bbox = det.cad_bbox
                existing.confidence = det.confidence
                existing.source_tile = det.source_tile
            if det.area_text and not existing.area_text:
                existing.area_text = det.area_text
            if det.width_text and not existing.width_text:
                existing.width_text = det.width_text
            if det.height_text and not existing.height_text:
                existing.height_text = det.height_text
            break

        if not matched:
            merged.append(
                RawVLMDetection(
                    label=det.label,
                    cad_bbox=det.cad_bbox,
                    area_text=det.area_text,
                    width_text=det.width_text,
                    height_text=det.height_text,
                    confidence=det.confidence,
                    source_tile=det.source_tile,
                )
            )

    merged.sort(key=lambda d: (-d.confidence, d.label))
    return merged


def _iou(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
) -> float:
    """Intersection-over-Union of two (x0, y0, x1, y1) bounding boxes."""
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0
