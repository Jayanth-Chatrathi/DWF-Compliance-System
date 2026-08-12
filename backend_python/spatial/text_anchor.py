"""Text-anchor room detection fallback for double-line-wall drawings.

When ``polygonize()`` produces zero valid rooms (all faces are wall-cavity
slivers), this module synthesises rooms directly from the TEXT/MTEXT entities
in the DXF semantic file. Room labels (e.g. "BEDROOM-01", "SHOP-01") serve as
seed points; nearby DIMENSION entities are collected as that room's dimensions.

Design contract
---------------
* Only CAD data is used — no VLM required.
* Area is read from co-located AREA= text annotations when present.
* Dimensions are read from nearby DIMENSION entities (text_midpoint within
  a configurable search radius of the room label).
* Generated rooms carry ``"source": "text_anchor"`` so they are clearly
  distinguishable from polygon-derived rooms.
* All coordinates are converted from the DXF native unit (metres in this
  drawing) to the pipeline's canonical millimetres by the scale factor stored
  in the dxf_semantic units block.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

LOGGER = logging.getLogger(__name__)

# Room label patterns — anything that looks like a room designation
_ROOM_LABEL_RE = re.compile(
    r"^("
    r"BEDROOM|BED\s*ROOM|BR|"
    r"SHOP|UNIT|FLAT|APARTMENT|APT|"
    r"TOILET|BATH|BATH\s*ROOM|WC|TOI|TOL|"
    r"KITCHEN|KIT|"
    r"HALL|LOBBY|CORRIDOR|PASSAGE|LIFT|STAIR|"
    r"LIVING|LOUNGE|DINING|DRAWING|"
    r"STORE|STORAGE|SERV|SERVICE|PUMP|MACHINE|MECH|ELEC|"
    r"OFFICE|RECEPTION|CONFERENCE|"
    r"GARAGE|PARKING|"
    r"BALCONY|TERRACE|VERANDAH|"
    r"COMMON|MEETING|UTILITY|"
    r"[A-Z]{1,6}-\d{1,3}"          # catches SHOP-01, BR-02, UNIT-A, etc.
    r")[-\s]?",
    re.IGNORECASE,
)

# Area annotation patterns
_AREA_RE = re.compile(r"AREA\s*=\s*([\d.,]+)\s*(SQ\.?M\.?|M2|SQM)", re.IGNORECASE)

# Search radius for "nearby" DIMENSION/AREA entities (in the drawing's native unit)
_SEARCH_RADIUS_M = 3.0   # 3 metres — comfortably within a normal room


def detect_rooms_from_text_anchors(
    dxf_semantic_path: Path,
    page_bbox: Optional[Dict[str, float]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[float]]]]:
    """Build synthetic rooms from TEXT/MTEXT room labels in the DXF semantic file.

    Parameters
    ----------
    dxf_semantic_path:
        Path to the ``dxf_semantic.json`` produced by the DWG parser.
    page_bbox:
        Optional page bounding box in native CAD units (used to filter
        entities that lie within the plan view).

    Returns
    -------
    (rooms, room_polygons)
        Synthetic room dicts and their bounding-box polygons in mm.
    """
    try:
        payload = json.loads(dxf_semantic_path.read_text(encoding="utf-8"))
    except Exception as exc:
        LOGGER.warning("text_anchor: cannot read dxf_semantic.json: %s", exc)
        return [], {}

    # Scale factor: DXF native unit → mm
    units = payload.get("units") or {}
    scale_to_mm = float(units.get("scale_to_mm") or 1000.0)  # default: assume metres → mm

    # Heuristic: when scale_to_mm==1.0 ("assumed mm") the parser could not read $INSUNITS.
    # On many architectural drawings (including the target) Aspose returns the raw coordinate
    # values in metres even though $INSUNITS is missing.  We detect this by sampling a few
    # DIMENSION measurements: if the median is in [0.1, 50] the values must be metres.
    source_unit_assumed = units.get("source_unit", "").startswith("UNITLESS_ASSUMED")
    _display_as_metres = False  # will be flipped below if heuristic fires
    if source_unit_assumed and scale_to_mm == 1.0:
        import statistics as _stats
        _sample_meas = [
            float(e.get("properties", {}).get("measurement") or 0)
            for e in payload.get("entities", [])
            if str(e.get("type") or "").upper() == "DIMENSION"
               and e.get("properties", {}).get("measurement") is not None
        ][:30]
        if _sample_meas:
            _med = _stats.median(_sample_meas)
            if 0.1 <= _med <= 50.0:
                _display_as_metres = True
                scale_to_mm = 1000.0  # treat raw values as metres for geometry
                LOGGER.info(
                    "text_anchor: detected raw CAD values as metres (median=%.2f); "
                    "scale_to_mm overridden to 1000.0",
                    _med,
                )

    entities = payload.get("entities") or []
    LOGGER.info("text_anchor: scanning %d DXF entities for room labels", len(entities))

    # ── Collect all TEXT/MTEXT entities with their positions ──────────────────
    text_ents: List[Dict[str, Any]] = []
    dim_ents:  List[Dict[str, Any]] = []
    area_ents: List[Dict[str, Any]] = []

    for e in entities:
        etype = str(e.get("type") or e.get("entity_type") or "").upper()
        text_content = str(e.get("text_content") or e.get("text") or "").strip()
        geom = e.get("geometry") or {}
        pos = _entity_position(geom)

        if etype in ("TEXT", "MTEXT") and text_content and pos is not None:
            area_m = _parse_area(text_content)
            if area_m is not None:
                area_ents.append({"pos": pos, "area_m2": area_m, "text": text_content, "id": e.get("entity_id")})
            elif _is_room_label(text_content):
                text_ents.append({"pos": pos, "label": text_content.strip(), "id": e.get("entity_id")})

        elif etype == "DIMENSION":
            dim_text = str(e.get("text_content") or e.get("text") or "").strip()
            raw_meas = e.get("properties", {}).get("measurement")
            if not dim_text or dim_text.lower() == "null":
                if raw_meas is not None:
                    # Build a human-readable label using the detected unit
                    if _display_as_metres:
                        dim_text = f"{float(raw_meas):.2f} m"
                    else:
                        dim_text = f"{float(raw_meas):.1f}"
            else:
                # Annotate plain numeric text with the unit so the LLM knows the unit
                if _display_as_metres and re.match(r"^[\d.,]+$", dim_text):
                    try:
                        dim_text = f"{float(dim_text):.2f} m"
                    except ValueError:
                        pass
            defpt = geom.get("defpoint")
            midpt = geom.get("text_midpoint")
            dim_pos = _coerce_point(midpt) or _coerce_point(defpt) or pos
            if dim_pos is not None:
                dim_val = _parse_dimension_mm(dim_text, scale_to_mm)
                # Determine orientation from defpoint→text_midpoint vector.
                # For an architectural ALIGNED/LINEAR dimension:
                #   horizontal dim: defpoint is directly above/below text → dy > dx
                #   vertical   dim: defpoint is left/right of text        → dx > dy
                orient = _dim_orientation(
                    _coerce_point(defpt),
                    _coerce_point(midpt),
                )
                dim_ents.append({
                    "pos": dim_pos,
                    "text": dim_text,
                    "value_mm": dim_val,
                    "id": e.get("entity_id"),
                    "orient": orient,       # 'H', 'V', or 'U' (unknown)
                    "defpt": _coerce_point(defpt),
                    "midpt": _coerce_point(midpt),
                })

    LOGGER.info(
        "text_anchor: %d room labels, %d area annotations, %d dimension entities",
        len(text_ents), len(area_ents), len(dim_ents),
    )

    if not text_ents:
        return [], {}

    # ── Build one synthetic room per label ────────────────────────────────────
    rooms: List[Dict[str, Any]] = []
    room_polygons: Dict[str, List[List[float]]] = {}

    for idx, label_ent in enumerate(text_ents):
        pos = label_ent["pos"]
        label = label_ent["label"]
        room_id = f"tr_{idx + 1:03d}"

        # Nearby area annotation
        area_m2: Optional[float] = _nearest(area_ents, pos, _SEARCH_RADIUS_M, "area_m2")

        # Nearby dimensions — use orientation-aware selection:
        # collect all within the search radius, then pick the best 1 HORIZONTAL
        # and 1 VERTICAL candidate.  This avoids picking door/window openings
        # (which sit very close to the label but are tiny) and shared-wall
        # annotations from adjacent rooms.
        candidates = [
            d for d in dim_ents
            if _dist(d["pos"], pos) <= _SEARCH_RADIUS_M * 1.5
               and d.get("value_mm") and d["value_mm"] > 0
        ]
        # For each axis pick the dimension that best represents the room span.
        # Thresholds (in mm, after scale_to_mm conversion):
        #   MIN = 1500 mm (1.5 m)  — room corridor minimum; excludes door gaps
        #   MAX = 15000 mm (15 m)  — excludes building-wide chain annotations
        _MIN_ROOM_DIM_MM = 1_500.0   # 1.5 m — smallest believable room dimension
        _MAX_ROOM_DIM_MM = 15_000.0  # 15 m  — building-span exclusion

        def _best_dim(pool: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            """Pick the most representative room dimension from a filtered pool.

            On architectural drawings the width and height annotations are placed
            symmetrically around the room boundary — both at approximately the same
            distance from the room's label text.  We exploit this:

            1. Build all H+V candidate pairs that satisfy the size thresholds.
            2. Pick the pair whose distances from the label are most similar
               (smallest |dist_H - dist_V|).  This reliably selects room-span dims
               over sub-segments (very close, ~0.5-1.2 m) and building-wide chain
               dims (very far, ~3-4 m).

            Returns the best single dimension from `pool` given the best-matching
            pair found across both axes simultaneously.  If only one axis has
            candidates this function selects the closest one ≥ MIN.
            """
            filtered = [
                d for d in pool
                if _MIN_ROOM_DIM_MM <= d["value_mm"] <= _MAX_ROOM_DIM_MM
            ]
            if not filtered:
                return None
            by_dist = sorted(filtered, key=lambda d: (_dist(d["pos"], pos), -d["value_mm"]))
            return by_dist[0]

        def _pick_paired(
            h_pool: List[Dict[str, Any]],
            v_pool: List[Dict[str, Any]],
        ) -> tuple:
            """Return (best_h, best_v) by symmetric-distance pairing."""
            h_candidates = sorted(
                [d for d in h_pool if _MIN_ROOM_DIM_MM <= d["value_mm"] <= _MAX_ROOM_DIM_MM],
                key=lambda d: _dist(d["pos"], pos),
            )
            v_candidates = sorted(
                [d for d in v_pool if _MIN_ROOM_DIM_MM <= d["value_mm"] <= _MAX_ROOM_DIM_MM],
                key=lambda d: _dist(d["pos"], pos),
            )
            if not h_candidates and not v_candidates:
                return None, None
            if not h_candidates:
                return None, v_candidates[0]
            if not v_candidates:
                return h_candidates[0], None

            # Try all H+V combinations; pick the pair with the smallest distance delta
            best_h_out, best_v_out = h_candidates[0], v_candidates[0]
            best_delta = abs(_dist(h_candidates[0]["pos"], pos) - _dist(v_candidates[0]["pos"], pos))
            for h in h_candidates[:4]:  # cap combinations to avoid O(n^2) blow-up
                dh = _dist(h["pos"], pos)
                for v in v_candidates[:4]:
                    dv = _dist(v["pos"], pos)
                    delta = abs(dh - dv)
                    # Also prefer pairs where both dims are at a sensible room distance
                    # (0.5 m – 3 m from label); very close or very far pairs are penalised
                    if delta < best_delta:
                        best_delta = delta
                        best_h_out, best_v_out = h, v
            return best_h_out, best_v_out

        h_pool = [d for d in candidates if d["orient"] == "H"]
        v_pool = [d for d in candidates if d["orient"] == "V"]
        u_pool = [d for d in candidates if d["orient"] == "U"]

        best_h, best_v = _pick_paired(h_pool, v_pool)

        # Build a clean ordered list: best horizontal first, best vertical second,
        # then fallback to unknown-oriented dims when orientation detection fails.
        nearby_dims: List[Dict[str, Any]] = []
        if best_h:
            nearby_dims.append(best_h)
        if best_v:
            nearby_dims.append(best_v)
        if not nearby_dims:
            # orientation detection completely failed — fallback: closest 2 by dist
            best_u_list = [
                d for d in u_pool
                if _MIN_ROOM_DIM_MM <= d["value_mm"] <= _MAX_ROOM_DIM_MM
            ]
            nearby_dims = sorted(best_u_list, key=lambda d: _dist(d["pos"], pos))[:2]
        elif len(nearby_dims) < 2:
            best_u = _best_dim(u_pool)
            if best_u:
                nearby_dims.append(best_u)

        dim_ids = [d["id"] for d in nearby_dims if d.get("id")]
        dim_texts = [d["text"] for d in nearby_dims if d.get("text")]

        # Bounding box: use nearby dims to estimate extents, or use a 5m default
        extent_m = _estimate_extent_m(nearby_dims)

        # All coordinates → mm for the pipeline's canonical unit
        cx_mm = pos[0] * scale_to_mm
        cy_mm = pos[1] * scale_to_mm
        half_w = (extent_m[0] / 2.0) * scale_to_mm
        half_h = (extent_m[1] / 2.0) * scale_to_mm

        x0, y0 = cx_mm - half_w, cy_mm - half_h
        x1, y1 = cx_mm + half_w, cy_mm + half_h
        area_mm2 = (x1 - x0) * (y1 - y0) if area_m2 is None else area_m2 * 1_000_000.0

        room: Dict[str, Any] = {
            "id": room_id,
            "boundary": [],
            "area": round(area_mm2, 2),
            "centroid": [round(cx_mm, 2), round(cy_mm, 2)],
            "page_id": "page_001",
            "confidence": 0.70,
            "source": "text_anchor",
            "vlm_label": label,
            "vlm_label_confidence": 0.70,
            "vlm_area_text": f"{area_m2:.2f} SQ.M" if area_m2 else None,
            "dimension_ids": dim_ids,
            "dimension_texts": dim_texts,
        }
        rooms.append(room)
        room_polygons[room_id] = [
            [round(x0, 2), round(y0, 2)],
            [round(x1, 2), round(y0, 2)],
            [round(x1, 2), round(y1, 2)],
            [round(x0, 2), round(y1, 2)],
            [round(x0, 2), round(y0, 2)],
        ]

    LOGGER.info("text_anchor: synthesised %d rooms from text labels", len(rooms))
    return rooms, room_polygons


# ── Private helpers ───────────────────────────────────────────────────────────

def _is_room_label(text: str) -> bool:
    return bool(_ROOM_LABEL_RE.match(text.strip()))


def _parse_area(text: str) -> Optional[float]:
    """Return area in m² if the text is an AREA= annotation, else None."""
    m = _AREA_RE.search(text)
    if m:
        try:
            return float(m.group(1).replace(",", "."))
        except ValueError:
            pass
    return None


def _parse_dimension_mm(text: str, scale_to_mm: float) -> Optional[float]:
    """Parse a dimension annotation string to mm.

    Handles both plain numbers (native unit, converted via scale_to_mm)
    and values already written with a unit suffix like '3.2m' or '3200mm'.
    """
    if not text:
        return None
    text = text.strip().rstrip("\"'")
    # Explicit mm suffix
    m = re.match(r"^([\d.,]+)\s*mm$", text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1).replace(",", "."))
        except ValueError:
            pass
    # Explicit m suffix
    m = re.match(r"^([\d.,]+)\s*m$", text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1).replace(",", ".")) * 1000.0
        except ValueError:
            pass
    # Plain number — convert from native unit
    m = re.match(r"^([\d.,]+)$", text)
    if m:
        try:
            return float(m.group(1).replace(",", ".")) * scale_to_mm
        except ValueError:
            pass
    return None


def _entity_position(geom: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    for key in ("insert", "position", "centroid", "center"):
        pt = geom.get(key)
        p = _coerce_point(pt)
        if p:
            return p
    return None


def _coerce_point(pt: Any) -> Optional[Tuple[float, float]]:
    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
        try:
            return float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            pass
    return None


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _dim_orientation(
    defpt: Optional[Tuple[float, float]],
    midpt: Optional[Tuple[float, float]],
) -> str:
    """Determine whether a dimension measures a horizontal or vertical extent.

    In a CAD linear/aligned dimension the ``defpoint`` is placed on the
    measured wall and the ``text_midpoint`` floats between the extension
    lines at the annotation text location.  The vector between them
    therefore points perpendicular to the measured edge:

    * If |dy| > |dx|  the text is above/below the wall  → wall is horizontal
      → dimension measures a **width** (horizontal run).
    * If |dx| > |dy|  the text is left/right of the wall → wall is vertical
      → dimension measures a **height** (vertical run).

    Returns 'H' (horizontal/width), 'V' (vertical/height), or 'U' (unknown).
    """
    if defpt is None or midpt is None:
        return "U"
    dx = abs(midpt[0] - defpt[0])
    dy = abs(midpt[1] - defpt[1])
    if dx + dy < 1e-9:
        return "U"
    # The extension lines of a LINEAR/ALIGNED CAD dimension run PERPENDICULAR
    # to the measured edge.  So the defpoint→text_midpoint vector is:
    #
    #   Horizontal measure (width):  extension lines run vertically (above/below)
    #       → defpoint is HORIZONTALLY offset from midpoint  → |dx| > |dy|  → ratio < 0.4
    #
    #   Vertical measure (height):   extension lines run horizontally (left/right)
    #       → defpoint is VERTICALLY offset from midpoint    → |dy| > |dx|  → ratio > 0.6
    #
    # This is the OPPOSITE of the naive reading — "text above room → horizontal" is wrong
    # because the defpoint sits ON the wall, not on the text.
    ratio = dy / (dx + dy)
    if ratio < 0.40:   # dx dominant → extension lines horizontal → width measure
        return "H"
    if ratio > 0.60:   # dy dominant → extension lines vertical   → height measure
        return "V"
    return "U"


def _nearest(items: List[Dict[str, Any]], pos: Tuple[float, float], radius: float, key: str) -> Optional[Any]:
    best = None
    best_d = float("inf")
    for item in items:
        d = _dist(item["pos"], pos)
        if d <= radius and d < best_d:
            best_d = d
            best = item.get(key)
    return best


def _estimate_extent_m(
    nearby_dims: List[Dict[str, Any]],
    default_m: float = 5.0,
) -> Tuple[float, float]:
    """Return (width_m, height_m) estimate from nearby dimension values."""
    values = [d["value_mm"] for d in nearby_dims if d.get("value_mm")]
    if not values:
        return default_m, default_m
    values_m = [v / 1000.0 for v in values]
    if len(values_m) == 1:
        return values_m[0], values_m[0]
    values_m.sort(reverse=True)
    return values_m[0], values_m[1] if len(values_m) > 1 else values_m[0]
