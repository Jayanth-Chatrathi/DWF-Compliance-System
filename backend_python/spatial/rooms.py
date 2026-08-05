"""Room, opening, and containment detection for Phase 17."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from shapely.geometry import LineString
from shapely.ops import polygonize

from progress import Heartbeat
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

ProgressCallback = Callable[[Dict[str, Any]], None]

# A wall is drawn as two parallel lines, so polygonize() finds the *cavity between them* as a
# perfectly valid bounded face - and there are far more of those than there are rooms. On the
# sample drawing 68 of 102 detected "rooms" were these slivers: 0.021-0.086 m2, and 63-86 mm
# across. Area alone does not separate them (a long corridor-shaped cavity has a respectable
# area), but width does, and it is a physical rather than arbitrary test: nothing narrower than
# the walls themselves can be a space. The drawing's own note puts external walls at "atleast
# 20cm thick", so 250 mm sits above every cavity measured (widest 86 mm) and an order of
# magnitude below the narrowest real face (1,434 mm) - a 17x gap, so the exact value is not
# load-bearing. In the pipeline's canonical millimetres (see dwg/parser.py).
_MIN_ROOM_WIDTH_MM = 250.0


def _face_width_mm(area: float, perimeter: float) -> float:
    """Approximate narrowest dimension of a face, as 2 x area / perimeter.

    Exact for a long thin rectangle (w x L, L >> w, gives w) and degrades gracefully toward the
    inradius for compact shapes - which is the right direction, since a compact face is never the
    thing being rejected. Cheap enough to run on every face, unlike a true inscribed-circle solve.
    """
    return (2.0 * area / perimeter) if perimeter > 0 else 0.0


def detect_rooms(
    wall_graph: Dict[str, Any],
    stats: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[float]]]]:
    """Detect room polygons via planar-face extraction over the wall graph.

    Previously this required every node in an entire *connected component* of
    walls to have degree exactly 2 (i.e. the whole component had to be one
    single simple cycle with no branching) - which only ever matched a room
    that was structurally isolated from every other wall. Any real floor plan
    where an interior partition wall meets another wall at a T/X-junction
    (degree 3+) - the norm, not the exception - had its *entire* connected
    component (often dozens of rooms) discarded, not just the offending
    junction.

    shapely's polygonize() instead finds every minimal bounded face formed by
    the wall segments directly, regardless of how many other walls also touch
    those junctions - a wall shared between two rooms correctly borders both.

    Faces narrower than `_MIN_ROOM_WIDTH_MM` are the cavity *inside* a drawn
    wall rather than a room, and are dropped; `stats`, if given, is filled with
    the before/after counts so callers can report what was excluded instead of
    the drop being invisible.
    """
    edges = wall_graph.get("edges", [])
    if stats is not None:
        stats.update({"faces_total": 0, "faces_rejected_too_narrow": 0})
    if not edges:
        return [], {}

    lines: List[LineString] = []
    for edge in edges:
        start = edge.get("start")
        end = edge.get("end")
        if not start or not end or len(start) < 2 or len(end) < 2:
            continue
        line = LineString([(float(start[0]), float(start[1])), (float(end[0]), float(end[1]))])
        if line.length <= 0:
            continue
        lines.append(line)

    if not lines:
        return [], {}

    faces = [face for face in polygonize(lines) if face.area > 1e-6]
    # polygonize()'s output order is an artifact of GEOS's internal noding, not
    # the input order - sort by bounds so room ids don't depend on that and
    # stay deterministic run to run (see feedback_verify_before_build / the
    # project's determinism requirement).
    faces.sort(key=lambda f: tuple(round(v, 6) for v in f.bounds))

    edge_lookup = _edge_endpoint_lookup(edges)

    rooms: List[Dict[str, Any]] = []
    room_polygons: Dict[str, List[List[float]]] = {}
    rejected_too_narrow = 0

    for face in faces:
        if _face_width_mm(face.area, face.length) < _MIN_ROOM_WIDTH_MM:
            rejected_too_narrow += 1
            continue

        boundary_walls, page_id, wall_confidences = _boundary_walls_for_face(face, edge_lookup)
        if not boundary_walls:
            continue

        # Room confidence reflects its weakest bordering wall, not a flat
        # constant: a room fully bounded by clean layer-name-matched walls is
        # far more trustworthy than one where even one bordering wall was only
        # a low-confidence geometry_fallback guess.
        confidence = round(min(wall_confidences), 4) if wall_confidences else 0.5

        centroid = face.centroid
        room_id = f"room_{len(rooms) + 1:03d}"
        room = {
            "id": room_id,
            "boundary": boundary_walls,
            "area": round(face.area, 6),
            "centroid": [round(centroid.x, 6), round(centroid.y, 6)],
            "page_id": page_id,
            "confidence": confidence,
        }
        rooms.append(room)
        room_polygons[room_id] = [
            [round(float(x), 6), round(float(y), 6)] for x, y in face.exterior.coords
        ]

    if stats is not None:
        stats["faces_total"] = len(faces)
        stats["faces_rejected_too_narrow"] = rejected_too_narrow

    return rooms, room_polygons


def _edge_endpoint_lookup(
    edges: Sequence[Dict[str, Any]],
) -> Dict[Tuple[Tuple[float, float], Tuple[float, float]], Dict[str, Any]]:
    """Map each wall segment's (start, end) endpoint pair - in either direction -
    to its source edge, so a polygon ring's sides can be matched back to the
    wall(s) that produced them without an O(faces * edges) geometric scan."""
    lookup: Dict[Tuple[Tuple[float, float], Tuple[float, float]], Dict[str, Any]] = {}
    for edge in edges:
        start = edge.get("start")
        end = edge.get("end")
        if not start or not end:
            continue
        a = (round(float(start[0]), 6), round(float(start[1]), 6))
        b = (round(float(end[0]), 6), round(float(end[1]), 6))
        lookup[(a, b)] = edge
        lookup[(b, a)] = edge
    return lookup


def _boundary_walls_for_face(
    face: Any,
    edge_lookup: Dict[Tuple[Tuple[float, float], Tuple[float, float]], Dict[str, Any]],
) -> Tuple[List[str], Optional[str], List[float]]:
    coords = list(face.exterior.coords)
    wall_ids: List[str] = []
    confidences: List[float] = []
    page_id: Optional[str] = None
    for i in range(len(coords) - 1):
        a = (round(coords[i][0], 6), round(coords[i][1], 6))
        b = (round(coords[i + 1][0], 6), round(coords[i + 1][1], 6))
        edge = edge_lookup.get((a, b))
        if edge is None:
            # A wall crossed another without a shared node at that point (messy
            # source data) - GEOS split both there, so this ring side isn't a
            # single original wall segment. Skip it rather than guess.
            continue
        wall_ids.append(edge["wall_id"])
        confidences.append(float(edge.get("confidence", 0.75)))
        if page_id is None:
            page_id = edge.get("page_id")
    return sorted(set(wall_ids)), page_id, confidences


def _adaptive_wall_threshold(
    wall_segments: Sequence[Dict[str, Any]],
    default: float = 500.0,
    min_threshold: float = 50.0,
    max_threshold: float = 2000.0,
    scale_factor: float = 0.25,
) -> float:
    """Derive the door/window-to-wall matching distance from the drawing's own
    wall lengths instead of a fixed 500mm constant.

    A hardcoded millimetre constant is fragile in two ways: this pipeline has
    no verified way to read a DWG's real drawing units (all geometry is
    *assumed* mm - see wiki/architecture.md), and even within mm, wall/door
    scale varies a lot between drawings. Scaling the threshold off the
    drawing's own median wall length adapts to whatever scale the drawing
    actually turns out to be at, rather than assuming every drawing matches
    the one 500mm constant was tuned against.
    """
    lengths = [
        math.hypot(w["end"][0] - w["start"][0], w["end"][1] - w["start"][1])
        for w in wall_segments
        if w.get("start") and w.get("end")
    ]
    lengths = sorted(length for length in lengths if length > 0)
    if not lengths:
        return default

    mid = len(lengths) // 2
    median = lengths[mid] if len(lengths) % 2 else (lengths[mid - 1] + lengths[mid]) / 2.0
    return max(min_threshold, min(max_threshold, median * scale_factor))


def _opening_placements(
    entities: Sequence[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Regroup exploded door/window linework into the symbols that were placed.

    A door is drawn as a block - leaf, swing arc, jambs - and the normalizer explodes every
    INSERT into its primitives before this stage ever sees it (no INSERT survives into
    `page_semantic.json`). Counting those primitives counts pen strokes, not openings: on the
    sample drawing one placed door block yields ~93 of them, which is how 34 placed doors were
    reported as 813.

    The regrouping key is the pipeline's own record of the placement each primitive came from
    (`properties.insert_handle`, written by dwg/parser.py's block expansion), qualified by the
    block name so two different symbols placed by one INSERT stay apart. Known limitation: for a
    block nested inside another block, `dwg/parser.py::_expand_block_definition` propagates the
    *outer* INSERT's handle down, so several symbols placed by one outer INSERT of the same block
    would merge into one placement here. That does not arise on the sample (every handle maps to
    a single door symbol spanning ~2 m), and fixing it belongs in the parser, not here.

    Returns `(placements, unplaced)`. `unplaced` is linework carrying no placement provenance at
    all - on the sample, elevation and section glazing drawn directly on the WINDOW layer rather
    than placed as symbols. Where the drawing *does* place symbols of that kind, it is deliberately
    not clustered into invented openings: a window drawn in an elevation is a depiction of an
    opening, not a second opening, and turning every such cluster into one is the same category
    error as counting primitives. The caller reports it, so the exclusion is visible rather than
    silent.

    Not every drawing uses blocks, though, and a drawing that draws its doors as plain linework
    would otherwise report no openings at all. So the exclusion is conditional per category: if a
    category has *no* placements anywhere in the drawing, its loose primitives are promoted to
    one-primitive placements instead, tagged `method="primitive_fallback"`. This mirrors the
    recall-over-silence fallback `spatial/graph.py::build_wall_graph` already applies to walls -
    over-counting is recoverable, reporting an empty building is not.
    """
    grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    loose: Dict[str, List[Dict[str, Any]]] = {"door": [], "window": []}

    for entity in entities:
        category = _entity_category(entity)
        if category not in {"door", "window"}:
            continue
        entity_id = str(entity.get("id") or entity.get("entity_id") or "")
        properties = entity.get("properties") or {}
        handle = str(properties.get("insert_handle") or "")
        if not handle:
            loose[category].append(entity)
            continue

        key = (category, handle, str(properties.get("expanded_from_block") or ""))
        placement = grouped.setdefault(key, {
            "type": category,
            "insert_handle": handle,
            "block": key[2],
            "members": [],
            "page_id": entity.get("page_id") or (entity.get("source") or {}).get("source_page"),
        })
        placement["members"].append((entity_id, _entity_center(entity)))

    placed_categories = {key[0] for key in grouped}
    unplaced: List[Dict[str, Any]] = []
    for category, entities_without_placement in loose.items():
        if category in placed_categories:
            # The drawing does place symbols of this kind, so loose linework is depiction.
            unplaced.extend(
                {"entity_id": str(e.get("id") or e.get("entity_id") or ""), "type": category}
                for e in entities_without_placement
            )
            continue
        for entity in entities_without_placement:
            entity_id = str(entity.get("id") or entity.get("entity_id") or "")
            grouped[(category, f"primitive:{entity_id}", "")] = {
                "type": category,
                "insert_handle": "",
                "block": "",
                "method": "primitive_fallback",
                "members": [(entity_id, _entity_center(entity))],
                "page_id": entity.get("page_id") or (entity.get("source") or {}).get("source_page"),
            }

    placements: List[Dict[str, Any]] = []
    for key in sorted(grouped):
        placement = grouped[key]
        placement.setdefault("method", "block_placement")
        members = sorted(placement.pop("members"), key=lambda m: m[0])
        centers = [c for _, c in members if c is not None]
        placement["entity_ids"] = [eid for eid, _ in members]
        placement["primitive_count"] = len(members)
        placement["centers"] = centers
        # The symbol's stand-in for containment ("which room is this door in?"). The medoid sits
        # in the body of the swing rather than on the wall line, so a point-in-polygon test puts
        # it in the room the door opens into; the first id in sort order - the obvious cheap
        # choice - is an arbitrary jamb tick that lands on the boundary or outside it.
        placement["entity_id"] = _medoid_entity_id(members) or (members[0][0] if members else "")
        placements.append(placement)
    unplaced.sort(key=lambda item: (item["type"], item["entity_id"]))
    return placements, unplaced


def _medoid_entity_id(members: Sequence[Tuple[str, Optional[Tuple[float, float]]]]) -> str:
    """Id of the member whose center is closest to the group's centroid. Ties keep sort order."""
    located = [(eid, c) for eid, c in members if c is not None]
    if not located:
        return ""
    cx = sum(c[0] for _, c in located) / len(located)
    cy = sum(c[1] for _, c in located) / len(located)
    return min(located, key=lambda m: (m[1][0] - cx) ** 2 + (m[1][1] - cy) ** 2)[0]


def detect_openings(
    entities: Sequence[Dict[str, Any]],
    wall_segments: Sequence[Dict[str, Any]],
    threshold: Optional[float] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """For every *placed* door/window symbol, find its nearest wall within `threshold`.

    The unit here is one opening per placed symbol, not one per primitive - see
    `_opening_placements` for why, and for what is excluded.

    Candidate walls are pre-filtered through a SpatialIndex query bounded to
    `threshold` around each door/window's center, instead of the previous
    O(doors_and_windows * wall_segments) full scan. This is exact, not
    approximate: a segment's own bounding box always sits at or nearer to the
    query point than the segment itself does (the bbox contains the segment),
    so distance-to-bbox <= distance-to-segment - any wall within `threshold`
    of the true segment is therefore guaranteed to also be within `threshold`
    of its bbox and show up in the candidate set.

    `threshold=None` (the default) derives an adaptive threshold from the
    drawing's own wall lengths (see `_adaptive_wall_threshold`) instead of a
    fixed constant; pass an explicit value to override.

    Returns `(openings, unmatched)`. Previously any door/window with no wall
    within `threshold` was silently dropped - it never appeared in any room's
    containment and left no trace of why. `unmatched` now records every such
    placement (with its nearest distance, if any) so callers can warn instead of
    the door just quietly vanishing from the data, plus every primitive that
    carried no placement provenance, as `reason="no_placement_provenance"`.
    """
    if threshold is None:
        threshold = _adaptive_wall_threshold(wall_segments)

    openings: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []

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

    placements, unplaced = _opening_placements(entities)
    for item in unplaced:
        unmatched.append({
            "entity_id": item["entity_id"],
            "type": item["type"],
            "reason": "no_placement_provenance",
        })

    heartbeat = Heartbeat(total=len(placements), callback=progress_callback, label="opening_detection")
    for placement in placements:
        category = placement["type"]
        entity_id = placement["entity_id"]
        centers = placement["centers"]
        if not centers:
            unmatched.append({"entity_id": entity_id, "type": category, "reason": "no_resolvable_position"})
            heartbeat.tick()
            continue

        # The symbol as a whole sits in the wall, but its *centroid* generally does not - it lands
        # in the middle of the swing arc, metres from anything, while the leaf and jambs lie right
        # on the wall. So match on the closest approach of any of the symbol's own primitives,
        # which is the same measurement the per-primitive version made, just resolved once per
        # opening instead of once per pen stroke.
        best_wall = None
        best_distance = float("inf")
        for center in centers:
            for key in wall_index.within_radius(center, threshold):
                wall = wall_by_id[key]
                d = _point_to_segment_distance(center, tuple(wall["start"]), tuple(wall["end"]))
                if d < best_distance:
                    best_distance = d
                    best_wall = wall

        heartbeat.tick()
        if best_wall is None or best_distance > threshold:
            unmatched.append({
                "entity_id": entity_id,
                "type": category,
                "reason": "no_wall_within_threshold",
                "nearest_distance": round(best_distance, 6) if best_wall is not None else None,
                "threshold": round(threshold, 6),
            })
            continue

        openings.append(
            {
                "entity_id": entity_id,
                "type": category,
                "wall_id": best_wall["entity_id"],
                "distance": round(best_distance, 6),
                "page_id": placement.get("page_id"),
                # What this opening was actually counted from, so a reviewer can trace the
                # number back to a placed symbol rather than to a pile of linework.
                "placement": {
                    "method": placement["method"],
                    "insert_handle": placement["insert_handle"],
                    "block": placement["block"],
                    "primitive_count": placement["primitive_count"],
                    "primitive_ids": placement["entity_ids"],
                },
            }
        )
    heartbeat.finish()

    openings.sort(key=lambda item: (item["type"], item["entity_id"], item["wall_id"]))
    unmatched.sort(key=lambda item: (item["type"], item["entity_id"]))
    return openings, unmatched


def detect_spatial_containment(
    rooms: Sequence[Dict[str, Any]],
    room_polygons: Dict[str, List[List[float]]],
    entities: Sequence[Dict[str, Any]],
    progress_callback: Optional[ProgressCallback] = None,
    opening_entity_ids: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """For every room, find which door/window/furniture/symbol entities it contains.

    Entity centers are indexed once; each room only queries entities whose
    center falls inside the room's own bounding box (a necessary condition
    for point-in-polygon) instead of the previous O(rooms * all_entities)
    full scan against every entity in the drawing. The exact point-in-polygon
    test still runs on that narrowed candidate set, so results are identical.

    `opening_entity_ids` restricts the door/window categories to the representative
    primitive of each *placed* symbol (see `_opening_placements`). Without it a room
    reports one door per pen stroke of every door symbol inside it, which is the same
    over-count `detect_openings` exists to avoid - and the two numbers then disagree in
    the same artifact. Furniture and symbols are unaffected.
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
            if category in {"door", "window"} and opening_entity_ids is not None \
                    and entity_id not in opening_entity_ids:
                continue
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
