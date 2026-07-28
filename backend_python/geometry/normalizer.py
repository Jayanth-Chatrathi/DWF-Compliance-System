"""Geometry normalization for segmented DXF page JSON files."""

from __future__ import annotations
from envvars import getenv

import json
import math
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import ezdxf.math as ezdxf_math

from .models import NormalizedGeometryEntity, NormalizedPageGeometry
from .relationships import apply_relationships

_SUPPORTED_MAP = {
    "LINE": "LINE",
    "ARC": "ARC",
    "CIRCLE": "CIRCLE",
    "POLYLINE": "POLYLINE",
    "LWPOLYLINE": "POLYLINE",
    "SPLINE": "SPLINE",
}


ProgressCallback = Callable[[str, Dict[str, Any]], None]


def _emit(callback: Optional[ProgressCallback], name: str, details: Optional[Dict[str, Any]] = None) -> None:
    if callback is None:
        return
    callback(name, details or {})


def normalize_page_file(
    page_file: Path,
    output_dir: Path = Path("normalized"),
    spatial_index_backend: str | None = None,
    progress_callback: Optional[ProgressCallback] = None,
    compute_relationships: bool = True,
) -> NormalizedPageGeometry:
    payload = json.loads(page_file.read_text(encoding="utf-8"))
    page_id = str(payload.get("page_id", page_file.stem))
    page_name = payload.get("page_name")
    _emit(progress_callback, "Normalize page started", {"page_id": page_id, "file": str(page_file)})

    normalized_entities: List[NormalizedGeometryEntity] = []
    for raw in payload.get("entities", []):
        entity = _normalize_entity(raw)
        if entity is not None:
            normalized_entities.append(entity)
    _emit(
        progress_callback,
        "Normalize entity mapping complete",
        {"page_id": page_id, "normalized_entities": len(normalized_entities)},
    )

    entities_dict = [e.to_dict() for e in normalized_entities]
    if compute_relationships:
        # Full-pipeline callers (process_dwg.py) skip this: it only relates
        # entities within this single page, and its output is superseded by
        # the whole-drawing RelationEngine pass that builds relation_graph.json
        # from every page's entities together (also catches cross-page
        # relations this per-page pass can't see). Running both duplicated the
        # single most expensive pass in the pipeline. Kept opt-in for direct/
        # standalone callers (tests, CLI) that only have one page's data.
        apply_relationships(
            entities_dict,
            spatial_index_backend=spatial_index_backend,
            progress_callback=lambda name, details: _emit(progress_callback, name, {"page_id": page_id, **details}),
        )
        _emit(
            progress_callback,
            "Relationship detection complete",
            {
                "page_id": page_id,
                "entity_count": len(entities_dict),
                "relationship_mode": "full",
            },
        )
    else:
        _emit(
            progress_callback,
            "Relationship detection skipped",
            {
                "page_id": page_id,
                "entity_count": len(entities_dict),
                "relationship_mode": "deferred_to_whole_drawing_pass",
            },
        )

    entity_objects = [NormalizedGeometryEntity(**e) for e in entities_dict]
    counts = dict(Counter(e.primitive_type for e in entity_objects))

    page_bbox = _merge_bounding_boxes([e.geometry.get("bounding_box") for e in entity_objects])
    normalized_page = NormalizedPageGeometry(
        page_id=page_id,
        page_name=page_name,
        bounding_box=page_bbox,
        entities=sorted(entity_objects, key=lambda e: e.id),
        entity_counts=dict(sorted(counts.items())),
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / f"{page_id}_geometry.json"
    out_file.write_text(json.dumps(normalized_page.to_dict(), indent=2), encoding="utf-8")
    _emit(progress_callback, "Normalize page written", {"page_id": page_id, "output": str(out_file)})
    return normalized_page


def normalize_pages_directory(
    pages_dir: Path,
    output_dir: Path = Path("normalized"),
    progress_callback: Optional[ProgressCallback] = None,
    max_workers: Optional[int] = None,
    spatial_index_backend: str | None = None,
    compute_relationships: bool = True,
) -> List[NormalizedPageGeometry]:
    page_files = sorted(pages_dir.glob("page_*.json"))
    total = len(page_files)

    resolved_workers = _resolve_workers(max_workers=max_workers, total=total)
    results: List[NormalizedPageGeometry] = []

    if total <= 1 or resolved_workers <= 1:
        for idx, page_file in enumerate(page_files, start=1):
            _emit(progress_callback, "Normalize directory page begin", {"index": idx, "total": total, "file": str(page_file)})
            results.append(
                normalize_page_file(
                    page_file,
                    output_dir=output_dir,
                    spatial_index_backend=spatial_index_backend,
                    progress_callback=progress_callback,
                    compute_relationships=compute_relationships,
                )
            )
            _emit(progress_callback, "Normalize directory page complete", {"index": idx, "total": total, "file": str(page_file)})
        return results

    for idx, page_file in enumerate(page_files, start=1):
        _emit(progress_callback, "Normalize directory page begin", {"index": idx, "total": total, "file": str(page_file)})

    payload_by_index: Dict[int, Dict[str, Any]] = {}
    with ProcessPoolExecutor(max_workers=resolved_workers) as executor:
        futures = {
            idx: executor.submit(
                _normalize_page_worker, str(page_file), str(output_dir), spatial_index_backend, compute_relationships
            )
            for idx, page_file in enumerate(page_files, start=1)
        }
        for idx in sorted(futures):
            payload_by_index[idx] = futures[idx].result()

    for idx, page_file in enumerate(page_files, start=1):
        payload = payload_by_index[idx]
        for event in payload.get("events", []):
            _emit(progress_callback, str(event.get("name") or ""), dict(event.get("details") or {}))
        results.append(_page_from_dict(payload["page"]))
        _emit(progress_callback, "Normalize directory page complete", {"index": idx, "total": total, "file": str(page_file)})
    return results


def _normalize_page_worker(
    page_file: str, output_dir: str, spatial_index_backend: str | None, compute_relationships: bool = True
) -> Dict[str, Any]:
    captured_events: List[Dict[str, Any]] = []

    def _capture(name: str, details: Dict[str, Any]) -> None:
        captured_events.append({"name": name, "details": dict(details or {})})

    page = normalize_page_file(
        Path(page_file),
        output_dir=Path(output_dir),
        spatial_index_backend=spatial_index_backend,
        progress_callback=_capture,
        compute_relationships=compute_relationships,
    )
    return {
        "page": page.to_dict(),
        "events": captured_events,
    }


def _page_from_dict(payload: Dict[str, Any]) -> NormalizedPageGeometry:
    entities = [NormalizedGeometryEntity(**item) for item in payload.get("entities", [])]
    return NormalizedPageGeometry(
        page_id=str(payload.get("page_id") or ""),
        page_name=payload.get("page_name"),
        bounding_box=payload.get("bounding_box"),
        entities=entities,
        entity_counts=dict(payload.get("entity_counts") or {}),
    )


def _resolve_workers(max_workers: Optional[int], total: int) -> int:
    if total <= 1:
        return 1

    if max_workers is not None:
        return max(1, min(int(max_workers), total))

    env_value = (getenv("DWG_NORMALIZE_WORKERS", "") or "").strip()
    if env_value:
        try:
            return max(1, min(int(env_value), total))
        except ValueError:
            pass

    # Default to single-worker for deterministic live progress streaming in UI.
    # Parallel mode remains available via max_workers or DWG_NORMALIZE_WORKERS.
    return 1


def _normalize_entity(raw: Dict[str, Any]) -> Optional[NormalizedGeometryEntity]:
    original_type = str(raw.get("original_entity_type") or raw.get("type") or "").upper()
    primitive_type = _SUPPORTED_MAP.get(original_type)
    if primitive_type is None:
        return None

    entity_id = str(raw.get("entity_id") or raw.get("id") or "")
    if not entity_id:
        return None

    geometry_raw = dict(raw.get("geometry") or {})
    normalized_geometry = _normalize_geometry(primitive_type, geometry_raw)

    source = {
        "dxf_handle": raw.get("dxf_handle"),
        "original_layer": raw.get("original_layer"),
        "original_entity_type": original_type,
        "source_page": raw.get("source_page"),
        "source": dict(raw.get("source") or {}),
    }

    return NormalizedGeometryEntity(
        id=entity_id,
        primitive_type=primitive_type,
        geometry=normalized_geometry,
        properties=dict(raw.get("properties") or {}),
        relationships={
            "connected_to": [],
            "nearby": [],
            "parallel_to": [],
            "perpendicular_to": [],
            "contains": [],
            "contained_by": [],
        },
        source=source,
    )


def _normalize_geometry(primitive_type: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    if primitive_type == "LINE":
        start = _point2(raw.get("start"))
        end = _point2(raw.get("end"))
        length = _distance(start, end)
        angle = _angle_deg(start, end)
        bbox = _bbox_from_points([start, end])
        return {
            "start": start,
            "end": end,
            "length": round(length, 6),
            "angle": round(angle, 6),
            "orientation": _orientation_from_angle(angle),
            "centroid": _centroid_from_points([start, end]),
            "bounding_box": bbox,
            "spatial_coordinates": [start, end],
        }

    if primitive_type == "ARC":
        center = _point2(raw.get("center"))
        radius = float(raw.get("radius", 0.0))
        start_angle = float(raw.get("start_angle", raw.get("start_angle_deg", 0.0)))
        end_angle = float(raw.get("end_angle", raw.get("end_angle_deg", 0.0)))
        sweep = _arc_sweep(start_angle, end_angle)
        length = radius * math.radians(sweep)
        bbox = {
            "min_x": round(center[0] - radius, 6),
            "min_y": round(center[1] - radius, 6),
            "max_x": round(center[0] + radius, 6),
            "max_y": round(center[1] + radius, 6),
        }
        return {
            "center": center,
            "radius": round(radius, 6),
            "start_angle": round(start_angle, 6),
            "end_angle": round(end_angle, 6),
            "length": round(length, 6),
            "centroid": center,
            "bounding_box": bbox,
            "spatial_coordinates": [center],
        }

    if primitive_type == "CIRCLE":
        center = _point2(raw.get("center"))
        radius = float(raw.get("radius", 0.0))
        bbox = {
            "min_x": round(center[0] - radius, 6),
            "min_y": round(center[1] - radius, 6),
            "max_x": round(center[0] + radius, 6),
            "max_y": round(center[1] + radius, 6),
        }
        return {
            "center": center,
            "radius": round(radius, 6),
            "centroid": center,
            "bounding_box": bbox,
            "spatial_coordinates": [center],
        }

    if primitive_type in {"POLYLINE", "SPLINE"}:
        vertices = _vertices_from_raw(raw)
        bulges = _bulges_from_raw(raw, len(vertices))
        closed = bool(raw.get("closed", False))
        has_arcs = any(abs(b) > 1e-9 for b in bulges)
        # Bulge != 0 means this segment is a true circular arc, not a straight
        # chord. Densify those segments into arc-following points (via ezdxf's
        # own bulge_to_arc math) before computing perimeter/area/bounding-box,
        # otherwise curved walls/boundaries would silently report the wrong
        # (shorter) perimeter, wrong area, and a bounding box that clips the
        # true extent of the arc. "vertices" itself stays as the original
        # corner points - relation detection (CONNECTED/INTERSECTS/...) still
        # treats segments as straight chords between corners, which remains a
        # good approximation for adjacency/connectivity purposes.
        measurement_points = _densify_polyline_with_bulges(vertices, bulges, closed) if has_arcs else vertices
        perimeter = _polyline_perimeter(measurement_points, closed)
        area = _polygon_area(measurement_points) if closed and len(measurement_points) >= 3 else 0.0
        bbox = _bbox_from_points(measurement_points)
        centroid = _centroid_from_points(measurement_points)
        return {
            "vertices": vertices,
            "bulges": bulges,
            "closed": closed,
            "area": round(area, 6),
            "perimeter": round(perimeter, 6),
            "centroid": centroid,
            "bounding_box": bbox,
            "spatial_coordinates": vertices,
        }

    return {
        "centroid": [0.0, 0.0],
        "bounding_box": None,
        "spatial_coordinates": [],
    }


def _vertices_from_raw(raw: Dict[str, Any]) -> List[List[float]]:
    if isinstance(raw.get("points"), list) and raw["points"]:
        return [_point2(p) for p in raw["points"] if isinstance(p, (list, tuple))]
    if isinstance(raw.get("fit_points"), list) and raw["fit_points"]:
        return [_point2(p) for p in raw["fit_points"] if isinstance(p, (list, tuple))]
    if isinstance(raw.get("control_points"), list) and raw["control_points"]:
        return [_point2(p) for p in raw["control_points"] if isinstance(p, (list, tuple))]
    return []


def _bulges_from_raw(raw: Dict[str, Any], vertex_count: int) -> List[float]:
    """Extract per-vertex bulge values (arc segment FROM this vertex TO the next),
    padding/truncating to match vertex_count so callers can always zip 1:1."""
    raw_bulges = raw.get("bulges")
    if isinstance(raw_bulges, list) and raw_bulges:
        try:
            out = [float(b) for b in raw_bulges]
        except (TypeError, ValueError):
            return [0.0] * vertex_count
        if len(out) < vertex_count:
            out.extend([0.0] * (vertex_count - len(out)))
        return out[:vertex_count]
    return [0.0] * vertex_count


def _bulge_to_arc_points(p1: List[float], p2: List[float], bulge: float, segments_per_circle: int = 96) -> List[List[float]]:
    """Expand a single bulged polyline segment (p1 -> p2) into a dense list of
    points tracing the true arc. Uses ezdxf.math.bulge_to_arc (the same trusted
    utility ezdxf itself uses) to recover the arc's center/angles/radius from
    the DXF bulge value, then samples points along it. Does not include p1
    (callers already have it); the final point is forced to exactly equal p2
    to prevent trig round-off from accumulating into perimeter/bbox error.
    """
    if abs(bulge) < 1e-9:
        return [p2]
    try:
        center, start_angle, end_angle, radius = ezdxf_math.bulge_to_arc((p1[0], p1[1]), (p2[0], p2[1]), bulge)
    except (ValueError, ZeroDivisionError):
        return [p2]
    if radius <= 1e-9:
        return [p2]

    sweep = (end_angle - start_angle) % (2 * math.pi)
    if sweep <= 1e-9:
        return [p2]

    steps = max(8, min(192, round(segments_per_circle * sweep / (2 * math.pi))))
    cx, cy = float(center[0]), float(center[1])
    points: List[List[float]] = []
    for i in range(1, steps + 1):
        angle = start_angle + sweep * (i / steps)
        points.append([cx + radius * math.cos(angle), cy + radius * math.sin(angle)])
    points[-1] = [float(p2[0]), float(p2[1])]
    return points


def _densify_polyline_with_bulges(vertices: List[List[float]], bulges: List[float], closed: bool) -> List[List[float]]:
    """Expand vertices+per-vertex bulges into a dense point list that follows
    true arcs wherever bulge != 0, suitable for perimeter/area/bbox calculation
    via the existing straight-segment formulas."""
    if len(vertices) < 2:
        return list(vertices)
    n = len(vertices)
    dense: List[List[float]] = [vertices[0]]
    edge_count = n if closed else n - 1
    for i in range(edge_count):
        p1 = vertices[i]
        p2 = vertices[(i + 1) % n]
        bulge = bulges[i] if i < len(bulges) else 0.0
        if abs(bulge) < 1e-9:
            dense.append(p2)
        else:
            dense.extend(_bulge_to_arc_points(p1, p2, bulge))
    return dense


def _point2(value: Any) -> List[float]:
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return [round(float(value[0]), 6), round(float(value[1]), 6)]
    return [0.0, 0.0]


def _distance(a: List[float], b: List[float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _angle_deg(a: List[float], b: List[float]) -> float:
    return (math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) + 360.0) % 360.0


def _orientation_from_angle(angle: float) -> str:
    a = angle % 180.0
    if a <= 15.0 or a >= 165.0:
        return "HORIZONTAL"
    if 75.0 <= a <= 105.0:
        return "VERTICAL"
    return "DIAGONAL"


def _bbox_from_points(points: List[List[float]]) -> Dict[str, float]:
    if not points:
        return {"min_x": 0.0, "min_y": 0.0, "max_x": 0.0, "max_y": 0.0}
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return {
        "min_x": round(min(xs), 6),
        "min_y": round(min(ys), 6),
        "max_x": round(max(xs), 6),
        "max_y": round(max(ys), 6),
    }


def _centroid_from_points(points: List[List[float]]) -> List[float]:
    if not points:
        return [0.0, 0.0]
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    return [round(cx, 6), round(cy, 6)]


def _polyline_perimeter(vertices: List[List[float]], closed: bool) -> float:
    if len(vertices) < 2:
        return 0.0
    total = 0.0
    for i in range(len(vertices) - 1):
        total += _distance(vertices[i], vertices[i + 1])
    if closed:
        total += _distance(vertices[-1], vertices[0])
    return total


def _polygon_area(vertices: List[List[float]]) -> float:
    if len(vertices) < 3:
        return 0.0
    area = 0.0
    pts = vertices[:]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    for i in range(len(pts) - 1):
        area += pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1]
    return abs(area) / 2.0


def _arc_sweep(start_deg: float, end_deg: float) -> float:
    sweep = (end_deg - start_deg) % 360.0
    if sweep == 0.0:
        sweep = 360.0
    return sweep


def _merge_bounding_boxes(boxes: List[Optional[Dict[str, float]]]) -> Optional[Dict[str, float]]:
    valid = [b for b in boxes if b]
    if not valid:
        return None
    return {
        "min_x": round(min(b["min_x"] for b in valid), 6),
        "min_y": round(min(b["min_y"] for b in valid), 6),
        "max_x": round(max(b["max_x"] for b in valid), 6),
        "max_y": round(max(b["max_y"] for b in valid), 6),
    }
