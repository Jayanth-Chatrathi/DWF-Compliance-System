"""Room, opening, and containment detection for Phase 17."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from progress import Heartbeat
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

ProgressCallback = Callable[[Dict[str, Any]], None]


def detect_rooms(wall_graph: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[float]]]]:
    nodes = {node["id"]: node["point"] for node in wall_graph.get("nodes", [])}
    edges = {edge["id"]: edge for edge in wall_graph.get("edges", [])}
    rooms: List[Dict[str, Any]] = []
    room_polygons: Dict[str, List[List[float]]] = {}

    for component in wall_graph.get("components", []):
        comp_edges = [edges[eid] for eid in component.get("edge_ids", []) if eid in edges]
        if not comp_edges:
            continue

        degrees: Dict[str, int] = {}
        for edge in comp_edges:
            degrees[edge["start_node"]] = degrees.get(edge["start_node"], 0) + 1
            degrees[edge["end_node"]] = degrees.get(edge["end_node"], 0) + 1

        if len(comp_edges) < 3 or not all(d == 2 for d in degrees.values()):
            continue

        polygon_nodes = _order_cycle_nodes(comp_edges)
        if len(polygon_nodes) < 3:
            continue

        polygon = [nodes[nid] for nid in polygon_nodes if nid in nodes]
        if len(polygon) < 3:
            continue

        area = _polygon_area(polygon)
        if area <= 1e-6:
            continue

        centroid = _polygon_centroid(polygon)
        room_id = f"room_{len(rooms) + 1:03d}"
        boundary_walls = sorted({edge["wall_id"] for edge in comp_edges})
        room = {
            "id": room_id,
            "boundary": boundary_walls,
            "area": round(area, 6),
            "centroid": [round(centroid[0], 6), round(centroid[1], 6)],
            "page_id": comp_edges[0].get("page_id"),
        }
        rooms.append(room)
        room_polygons[room_id] = [[float(p[0]), float(p[1])] for p in polygon]

    return rooms, room_polygons


def detect_openings(
    entities: Sequence[Dict[str, Any]],
    wall_segments: Sequence[Dict[str, Any]],
    threshold: float = 500.0,
    progress_callback: Optional[ProgressCallback] = None,
) -> List[Dict[str, Any]]:
    """For every door/window, find its nearest wall segment within `threshold`.

    Candidate walls are pre-filtered through a SpatialIndex query bounded to
    `threshold` around each door/window's center, instead of the previous
    O(doors_and_windows * wall_segments) full scan. This is exact, not
    approximate: a segment's own bounding box always sits at or nearer to the
    query point than the segment itself does (the bbox contains the segment),
    so distance-to-bbox <= distance-to-segment - any wall within `threshold`
    of the true segment is therefore guaranteed to also be within `threshold`
    of its bbox and show up in the candidate set.
    """
    openings: List[Dict[str, Any]] = []

    wall_index = SpatialIndex(cell_size=max(16.0, threshold / 2.0))
    wall_by_id: Dict[str, Dict[str, Any]] = {}
    for idx, wall in enumerate(wall_segments):
        key = str(idx)
        wall_by_id[key] = wall
        start = wall["start"]
        end = wall["end"]
        wall_index.insert(
            key,
            Bounds(min(start[0], end[0]), min(start[1], end[1]), max(start[0], end[0]), max(start[1], end[1])),
        )

    candidates = [e for e in entities if _entity_category(e) in {"door", "window"}]
    heartbeat = Heartbeat(total=len(candidates), callback=progress_callback, label="opening_detection")
    for entity in candidates:
        category = _entity_category(entity)
        center = _entity_center(entity)
        if center is None:
            heartbeat.tick()
            continue

        best_wall = None
        best_distance = float("inf")
        for key in wall_index.within_radius(center, threshold):
            wall = wall_by_id[key]
            d = _point_to_segment_distance(center, tuple(wall["start"]), tuple(wall["end"]))
            if d < best_distance:
                best_distance = d
                best_wall = wall

        heartbeat.tick()
        if best_wall is None or best_distance > threshold:
            continue

        openings.append(
            {
                "entity_id": str(entity.get("id") or entity.get("entity_id") or ""),
                "type": category,
                "wall_id": best_wall["entity_id"],
                "distance": round(best_distance, 6),
                "page_id": entity.get("page_id") or entity.get("source", {}).get("source_page"),
            }
        )
    heartbeat.finish()

    openings.sort(key=lambda item: (item["type"], item["entity_id"], item["wall_id"]))
    return openings


def detect_spatial_containment(
    rooms: Sequence[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    entities: Sequence[Dict[str, Any]],
    progress_callback: Optional[ProgressCallback] = None,
) -> List[Dict[str, Any]]:
    """For every room, find which door/window/furniture/symbol entities it contains.

    Entity centers are indexed once; each room only queries entities whose
    center falls inside the room's own bounding box (a necessary condition
    for point-in-polygon) instead of the previous O(rooms * all_entities)
    full scan against every entity in the drawing. The exact point-in-polygon
    test still runs on that narrowed candidate set, so results are identical.
    """
    containment: List[Dict[str, Any]] = []

    entity_index = SpatialIndex(cell_size=256.0)
    entity_by_id: Dict[str, Dict[str, Any]] = {}
    for entity in entities:
        entity_id = str(entity.get("id") or entity.get("entity_id") or "")
        if not entity_id:
            continue
        center = _entity_center(entity)
        if center is None:
            continue
        entity_by_id[entity_id] = entity
        entity_index.insert(entity_id, Bounds(center[0], center[1], center[0], center[1]))

    rooms_with_polygons = [r for r in rooms if len(room_polygons.get(r["id"]) or []) >= 3]
    heartbeat = Heartbeat(total=len(rooms_with_polygons), callback=progress_callback, label="spatial_containment")
    for room in rooms_with_polygons:
        room_id = room["id"]
        polygon = room_polygons[room_id]
        xs = [p[0] for p in polygon]
        ys = [p[1] for p in polygon]
        room_bounds = Bounds(min(xs), min(ys), max(xs), max(ys))

        contained = {
            "doors": [],
            "windows": [],
            "furniture": [],
            "symbols": [],
        }

        for entity_id in entity_index.intersects(room_bounds):
            entity = entity_by_id[entity_id]
            center = _entity_center(entity)
            if center is None or not _point_in_polygon(center, polygon):
                continue

            category = _entity_category(entity)
            if category == "door":
                contained["doors"].append(entity_id)
            elif category == "window":
                contained["windows"].append(entity_id)
            elif category == "furniture":
                contained["furniture"].append(entity_id)
            elif category == "symbol":
                contained["symbols"].append(entity_id)

        containment.append(
            {
                "room_id": room_id,
                "contains": {k: sorted(v) for k, v in contained.items()},
            }
        )
        heartbeat.tick()
    heartbeat.finish()

    containment.sort(key=lambda item: item["room_id"])
    return containment


def _order_cycle_nodes(edges: Sequence[Dict[str, Any]]) -> List[str]:
    adjacency: Dict[str, List[str]] = {}
    for edge in edges:
        adjacency.setdefault(edge["start_node"], []).append(edge["end_node"])
        adjacency.setdefault(edge["end_node"], []).append(edge["start_node"])

    start = sorted(adjacency.keys())[0]
    cycle = [start]
    prev = None
    cur = start

    while True:
        next_candidates = [n for n in adjacency[cur] if n != prev]
        if not next_candidates:
            break
        nxt = sorted(next_candidates)[0]
        if nxt == start:
            break
        cycle.append(nxt)
        prev, cur = cur, nxt
        if len(cycle) > len(edges) + 2:
            break

    return cycle


def _entity_category(entity: Dict[str, Any]) -> str:
    properties = entity.get("properties") or {}
    source = entity.get("source") or {}

    semantic = str(properties.get("semantic_type") or properties.get("category") or "").lower()
    if semantic in {"wall", "door", "window", "furniture", "symbol"}:
        return semantic

    layer = str(source.get("original_layer") or properties.get("layer") or "").lower()
    if "door" in layer:
        return "door"
    if "window" in layer:
        return "window"
    if "furn" in layer or "chair" in layer or "table" in layer:
        return "furniture"
    if "symbol" in layer or "tag" in layer or "equip" in layer:
        return "symbol"
    if "wall" in layer:
        return "wall"

    primitive = str(entity.get("primitive_type") or entity.get("type") or "").upper()
    if primitive == "INSERT":
        return "symbol"

    return "other"


def _entity_center(entity: Dict[str, Any]) -> Tuple[float, float] | None:
    geometry = entity.get("geometry") or {}
    if isinstance(geometry.get("centroid"), (list, tuple)) and len(geometry["centroid"]) >= 2:
        return float(geometry["centroid"][0]), float(geometry["centroid"][1])

    for key in ("insert", "center", "position"):
        value = geometry.get(key)
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return float(value[0]), float(value[1])

    if isinstance(geometry.get("start"), (list, tuple)) and isinstance(geometry.get("end"), (list, tuple)):
        start = geometry["start"]
        end = geometry["end"]
        if len(start) >= 2 and len(end) >= 2:
            return (float(start[0]) + float(end[0])) / 2.0, (float(start[1]) + float(end[1])) / 2.0

    points = geometry.get("vertices") or geometry.get("points") or []
    valid = [p for p in points if isinstance(p, (list, tuple)) and len(p) >= 2]
    if valid:
        return (
            sum(float(p[0]) for p in valid) / len(valid),
            sum(float(p[1]) for p in valid) / len(valid),
        )

    return None


def _polygon_area(points: Sequence[Sequence[float]]) -> float:
    if len(points) < 3:
        return 0.0
    area = 0.0
    for i in range(len(points)):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % len(points)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _polygon_centroid(points: Sequence[Sequence[float]]) -> Tuple[float, float]:
    if len(points) < 3:
        return (0.0, 0.0)
    signed_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(len(points)):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % len(points)]
        cross = x0 * y1 - x1 * y0
        signed_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross

    signed_area *= 0.5
    if abs(signed_area) < 1e-9:
        return (0.0, 0.0)
    cx /= 6.0 * signed_area
    cy /= 6.0 * signed_area
    return (cx, cy)


def _point_to_segment_distance(point: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    px, py = point
    dx = bx - ax
    dy = by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _point_in_polygon(point: Tuple[float, float], polygon: Sequence[Sequence[float]]) -> bool:
    x, y = point
    inside = False
    j = len(polygon) - 1
    for i in range(len(polygon)):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) + 1e-12) + xi)
        if intersects:
            inside = not inside
        j = i
    return inside
