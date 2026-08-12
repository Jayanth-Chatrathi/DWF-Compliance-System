"""Room-dimension enrichment using Voronoi label ownership.

Algorithm
---------
1. Parse ``dxf_semantic.json`` for TEXT/MTEXT room labels and DIMENSION entities.
2. Detect the drawing''s true unit scale (metres vs mm) by sampling DIMENSION
   measurements -- the ``$INSUNITS`` field is often missing on architectural DWGs
   exported from Aspose.CAD, which labels them ``UNITLESS_ASSUMED_MM`` even when
   the raw coordinate values are in metres.
3. For every DIMENSION, assign it to the nearest room label (Voronoi ownership).
   A dimension''s ``text_midpoint`` is where the drafter placed the annotation
   number; that position unambiguously belongs to whichever room label is closest.
4. From each room''s owned dimensions, pick the best horizontal (H) and vertical
   (V) dimension within a plausible room-size range.
5. Also collect the nearest level-datum annotation (e.g. ``+11.45M FFL``).
6. Write ``room_spatial.json`` -- one record per room -- for RAG ingestion.

This module does **not** use VLM or attempt wall-polygon reconstruction.
"""
from __future__ import annotations

import json
import logging
import math
import re
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)

# Room-label patterns
_ROOM_LABEL_RE = re.compile(
    r"^("
    r"BEDROOM|BED\s*ROOM|BR|"
    r"SHOP|UNIT|FLAT|APARTMENT|APT|"
    r"TOILET|BATH|BATH\s*ROOM|WC|TOI|TOL|"
    r"KITCHEN|KIT|"
    r"HALL|LOBBY|CORRIDOR|PASSAGE|LIFT|STAIR|"
    r"LIVING|LOUNGE|DINING|DRAWING|"
    r"STORE|STORAGE|SERV|SERVICE|PUMP|MACHINE|MECH|ELEC|GENERATOR|TANK|"
    r"OFFICE|RECEPTION|CONFERENCE|"
    r"GARAGE|PARKING|"
    r"BALCONY|TERRACE|VERANDAH|"
    r"COMMON|MEETING|UTILITY|OTS|"
    r"L\.V\s*ROOM|TELE|GARBAGE|WATCHMAN|"
    r"[A-Z]{2,6}-\d{1,3}"  # unit codes like FLAT-01, not A-105 sheet refs
    r")[-\s]?",
    re.IGNORECASE,
)

# Level datum: "+11.45M FFL", "+12.80M M", etc.
_LEVEL_RE = re.compile(
    r"\+\s*([0-9]+(?:\.[0-9]+)?)\s*M\b\s*(FFL|SSL|RCC|PL|M)?",
    re.IGNORECASE,
)

# Plausible single-room dimension span in metres
_MIN_DIM_M = 0.5
_MAX_DIM_M = 20.0

# Non-room text that looks like room labels but is not
_IGNORE_LABELS = {
    "ROOF PLAN", "GROUND FLOOR PLAN", "FIRST FLOOR PLAN", "SECOND FLOOR PLAN",
    "MEZZANINE FLOOR PLAN", "FLOOR PLAN", "PLAN", "SCALE", "DRAWN", "CHECKED",
    "DRAWING TITLE:", "DRAWING TITLE", "BLOCK NAME", "CONSULTANT", "CLIENT",
}


def enrich_room_dimensions(
    dxf_semantic_path: Path,
    output_path: Path,
    floor: str = "",
) -> List[Dict[str, Any]]:
    """Build room_spatial.json from dxf_semantic.json."""
    try:
        payload = json.loads(dxf_semantic_path.read_text(encoding="utf-8"))
    except Exception as exc:
        LOGGER.warning("room_enricher: cannot read %s: %s", dxf_semantic_path, exc)
        return []

    entities = payload.get("entities") or []
    units = payload.get("units") or {}
    scale_to_mm = float(units.get("scale_to_mm") or 1.0)

    # Detect actual unit scale
    source_assumed = str(units.get("source_unit", "")).startswith("UNITLESS_ASSUMED")
    dim_measurements = [
        float(e.get("properties", {}).get("measurement") or 0)
        for e in entities
        if str(e.get("type", "")).upper() == "DIMENSION"
        and e.get("properties", {}).get("measurement") is not None
    ][:40]

    native_unit = "mm"
    if source_assumed and dim_measurements:
        med = statistics.median(dim_measurements)
        if 0.1 <= med <= 50.0:
            native_unit = "m"
            LOGGER.info(
                "room_enricher: raw coords appear to be metres (median dim=%.2f)", med
            )

    # Collect TEXT/MTEXT room labels and level datums
    room_labels: List[Dict[str, Any]] = []
    level_texts: List[Dict[str, Any]] = []

    for e in entities:
        etype = str(e.get("type") or "").upper()
        if etype not in ("TEXT", "MTEXT"):
            continue
        raw = str(e.get("text_content") or "").strip()
        text = re.sub(r"\\[A-Za-z][^;\\]*;", "", raw).strip()
        text = re.sub(r"\{[^}]*\}", "", text).strip()
        if not text:
            continue

        geom = e.get("geometry") or {}
        pos = _entity_pos(geom)
        if pos is None:
            continue

        lm = _LEVEL_RE.search(text)
        if lm:
            level_texts.append({"level_str": text.strip(), "x": pos[0], "y": pos[1]})
            continue

        clean = text.upper().strip()
        if clean in _IGNORE_LABELS:
            continue
        if _ROOM_LABEL_RE.match(text):
            room_labels.append({"label": text.strip(), "x": pos[0], "y": pos[1]})

    if not room_labels:
        LOGGER.info("room_enricher: no room labels found")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps({"rooms": []}, indent=2), encoding="utf-8")
        return []

    LOGGER.info("room_enricher: found %d room label(s)", len(room_labels))

    # Collect DIMENSION entities
    dims: List[Dict[str, Any]] = []
    for e in entities:
        if str(e.get("type") or "").upper() != "DIMENSION":
            continue
        geom = e.get("geometry") or {}
        defpt = _coerce_pt(geom.get("defpoint"))
        midpt = _coerce_pt(geom.get("text_midpoint"))
        if midpt is None:
            continue
        meas_raw = e.get("properties", {}).get("measurement")
        if meas_raw is None:
            continue
        meas = float(meas_raw)
        meas_m = meas if native_unit == "m" else meas / 1000.0
        orient = _orientation(defpt, midpt)
        dims.append({
            "id": e.get("entity_id", ""),
            "defpt": defpt,
            "midpt": midpt,
            "meas_m": meas_m,
            "orient": orient,
        })

    LOGGER.info("room_enricher: found %d dimension(s)", len(dims))

    # Voronoi: assign each dim to the nearest room label
    owned: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(room_labels))}
    for d in dims:
        mx, my = d["midpt"]
        best_idx, _ = _nearest_label(mx, my, room_labels)
        if best_idx >= 0:
            owned[best_idx].append(d)

    # Build room records
    rooms: List[Dict[str, Any]] = []
    for idx, rl in enumerate(room_labels):
        lx, ly = rl["x"], rl["y"]
        label = rl["label"]

        room_dims = owned[idx]
        valid_dims = [d for d in room_dims if _MIN_DIM_M <= d["meas_m"] <= _MAX_DIM_M]

        h_dims = [d for d in valid_dims if d["orient"] == "H"]
        v_dims = [d for d in valid_dims if d["orient"] == "V"]

        # Sort by distance to the room label
        h_dims.sort(key=lambda d: _dist((lx, ly), d["midpt"]))
        v_dims.sort(key=lambda d: _dist((lx, ly), d["midpt"]))

        width_m = h_dims[0]["meas_m"] if h_dims else None
        depth_m = v_dims[0]["meas_m"] if v_dims else None

        area_sqm = round(width_m * depth_m, 2) if width_m and depth_m else None
        level_str = _nearest_level(lx, ly, level_texts)

        room: Dict[str, Any] = {
            "id": f"room_{idx + 1:03d}",
            "label": label,
            "floor": floor,
            "level": level_str or "",
            "label_position": [round(lx, 4), round(ly, 4)],
            "dimensions": {
                "width_m": width_m,
                "depth_m": depth_m,
            },
            "area_sqm": area_sqm,
            "all_dimensions_m": sorted([d["meas_m"] for d in room_dims]),
            "owned_dim_count": len(room_dims),
        }

        rooms.append(room)
        LOGGER.info(
            "room_enricher: %s  w=%s  d=%s  level=%s",
            label,
            width_m,
            depth_m,
            level_str or "-",
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps({"rooms": rooms, "unit": "metres"}, indent=2), encoding="utf-8"
    )
    LOGGER.info("room_enricher: wrote %d room(s) to %s", len(rooms), output_path)
    return rooms


# Private helpers

def _entity_pos(geom: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    for key in ("insert", "position", "centroid", "center"):
        pt = _coerce_pt(geom.get(key))
        if pt:
            return pt
    return None


def _coerce_pt(pt: Any) -> Optional[Tuple[float, float]]:
    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
        try:
            return float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            pass
    return None


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def _nearest_label(
    x: float, y: float, labels: List[Dict[str, Any]]
) -> Tuple[int, float]:
    best_idx = -1
    best_d = float("inf")
    for i, rl in enumerate(labels):
        d = _dist((x, y), (rl["x"], rl["y"]))
        if d < best_d:
            best_d = d
            best_idx = i
    return best_idx, best_d


def _nearest_level(
    x: float, y: float, level_texts: List[Dict[str, Any]], max_dist: float = 3.0
) -> Optional[str]:
    best = None
    best_d = float("inf")
    for lt in level_texts:
        d = _dist((x, y), (lt["x"], lt["y"]))
        if d < best_d and d <= max_dist:
            best_d = d
            best = lt["level_str"]
    return best


def _orientation(
    defpt: Optional[Tuple[float, float]],
    midpt: Tuple[float, float],
) -> str:
    if defpt is None:
        return "U"
    dx = abs(midpt[0] - defpt[0])
    dy = abs(midpt[1] - defpt[1])
    total = dx + dy
    if total < 1e-9:
        return "U"
    ratio = dy / total
    if ratio < 0.40:
        return "H"
    if ratio > 0.60:
        return "V"
    return "U"
