"""Phase 17 spatial and topological understanding pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from entity_store.cache import EntityRegistryCache

from .graph import build_wall_graph
from .rooms import apply_vlm_hints, detect_openings, detect_room_dimensions, detect_rooms, detect_spatial_containment
from .text_anchor import detect_rooms_from_text_anchors

ProgressCallback = Callable[[str, Dict[str, Any]], None]


def build_spatial_model(
    page_semantic_path: Path,
    output_path: Path,
    debug_output_path: Path,
    entity_registry_path: Path | None = None,
    progress_callback: Optional[ProgressCallback] = None,
    vlm_hints: Optional[List[Any]] = None,
    dxf_semantic_path: Path | None = None,
) -> Dict[str, Any]:
    def _heartbeat_adapter(name: str) -> Optional[Callable[[Dict[str, Any]], None]]:
        if progress_callback is None:
            return None
        return lambda details: progress_callback(name, details)

    payload = json.loads(page_semantic_path.read_text(encoding="utf-8"))
    entities = _flatten_entities(payload, page_semantic_path, entity_registry_path=entity_registry_path)

    wall_graph = build_wall_graph(entities, progress_callback=_heartbeat_adapter("Building wall graph"))
    room_stats: Dict[str, Any] = {}
    rooms, room_polygons = detect_rooms(wall_graph, stats=room_stats)

    # ── Text-anchor fallback and labelling ────────────────────────────────────
    # Synthesise rooms from TEXT/MTEXT room labels in the DXF semantic file.
    # 1. If polygonize() produced zero rooms, we use all synthetic rooms.
    # 2. If polygonize() produced some rooms, we use synthetic rooms to LABEL
    #    the geometrically discovered rooms they fall into. Any synthetic room
    #    that does NOT fall into a geometric room is added as a new room.
    text_anchor_applied = 0
    if dxf_semantic_path and dxf_semantic_path.exists():
        import logging
        from shapely.geometry import Point, Polygon
        _LOG = logging.getLogger(__name__)
        
        synth_rooms, synth_polygons = detect_rooms_from_text_anchors(
            dxf_semantic_path,
            page_bbox=(
                payload["pages"][0].get("bounding_box")
                if isinstance(payload.get("pages"), list) and payload["pages"]
                else None
            ),
        )
        
        if synth_rooms:
            _LOG.info("text-anchor found %d synthetic rooms", len(synth_rooms))
            
            geo_shapes = {}
            for r_id, coords in room_polygons.items():
                if len(coords) >= 3:
                    geo_shapes[r_id] = Polygon(coords)
            
            added_synth = 0
            for s_room in synth_rooms:
                s_id = s_room["id"]
                cx, cy = s_room["centroid"]
                pt = Point(cx, cy)
                
                containing_geo_id = None
                for r_id, poly in geo_shapes.items():
                    if poly.contains(pt):
                        containing_geo_id = r_id
                        break
                        
                if containing_geo_id:
                    for r in rooms:
                        if r["id"] == containing_geo_id:
                            if not r.get("vlm_label"):
                                r["vlm_label"] = s_room.get("vlm_label")
                                r["vlm_label_confidence"] = s_room.get("vlm_label_confidence")
                                r["vlm_area_text"] = s_room.get("vlm_area_text")
                                r["dimension_ids"] = s_room.get("dimension_ids", [])
                                r["dimension_texts"] = s_room.get("dimension_texts", [])
                            text_anchor_applied += 1
                            break
                else:
                    rooms.append(s_room)
                    room_polygons[s_id] = synth_polygons[s_id]
                    added_synth += 1
                    text_anchor_applied += 1
            
            if added_synth > 0:
                _LOG.info("text-anchor added %d synthetic rooms and labelled %d geometric rooms", added_synth, text_anchor_applied - added_synth)
            else:
                _LOG.info("text-anchor labelled %d geometric rooms", text_anchor_applied)

    # ── VLM hint integration ──────────────────────────────────────────────────
    # Labels existing rooms or synthesises rooms when geometry AND text-anchor
    # both failed (e.g. hand-drawn, no text labels).
    vlm_hints_applied = 0
    if vlm_hints:
        rooms, room_polygons = apply_vlm_hints(rooms, room_polygons, vlm_hints, entities)
        vlm_hints_applied = len(vlm_hints)

    openings, unmatched_openings = detect_openings(
        entities,
        wall_graph.get("wall_segments", []),
        progress_callback=_heartbeat_adapter("Detecting door/window openings"),
    )
    containment = detect_spatial_containment(
        rooms,
        room_polygons,
        entities,
        progress_callback=_heartbeat_adapter("Detecting room containment"),
        # Keep a room's door/window list on the same footing as `openings`: one entry per
        # placed symbol, not one per primitive of it.
        opening_entity_ids={str(o["entity_id"]) for o in openings if o.get("entity_id")},
    )
    dimension_mappings = detect_room_dimensions(
        rooms,
        room_polygons,
        wall_graph.get("wall_segments", []),
        entities,
    )
    warnings = _classification_warnings(entities, wall_graph, rooms)

    narrow = int(room_stats.get("faces_rejected_too_narrow") or 0)
    if narrow:
        warnings.append(
            f"{narrow} of {room_stats.get('faces_total', 0)} enclosed faces were narrower than a "
            "wall and excluded as wall cavities rather than counted as rooms."
        )

    # Split by reason: "drawn but not placed as a symbol" and "placed but not near a wall" are
    # different problems, and lumping them made the one number impossible to act on.
    unplaced = [o for o in unmatched_openings if o.get("reason") == "no_placement_provenance"]
    unattributed = [o for o in unmatched_openings if o.get("reason") != "no_placement_provenance"]
    if unplaced:
        door_count = sum(1 for o in unplaced if o["type"] == "door")
        window_count = sum(1 for o in unplaced if o["type"] == "window")
        warnings.append(
            f"{len(unplaced)} door/window primitive(s) ({door_count} door(s), {window_count} "
            "window(s)) carry no block-placement provenance - they are linework drawn directly "
            "(elevation/section depiction), not placed openings, and are not counted as openings."
        )
    if unattributed:
        door_count = sum(1 for o in unattributed if o["type"] == "door")
        window_count = sum(1 for o in unattributed if o["type"] == "window")
        sample_ids = ", ".join(o["entity_id"] for o in unattributed[:10] if o["entity_id"])
        warnings.append(
            f"{len(unattributed)} placed opening(s) ({door_count} door(s), "
            f"{window_count} window(s)) were not attributed to any wall - they will not appear "
            f"in any room's containment or door/window counts. Sample entity ids: {sample_ids}."
        )

    model = {
        "source": str(page_semantic_path),
        "entity_registry": str(entity_registry_path) if entity_registry_path else payload.get("entity_registry"),
        "wall_network": {
            "nodes": wall_graph.get("nodes", []),
            "edges": wall_graph.get("edges", []),
            "networks": wall_graph.get("components", []),
        },
        "rooms": rooms,
        "openings": openings,
        "unmatched_openings": unmatched_openings,
        "spatial_containment": containment,
        # Targeted semantic relationships: a dimension only exists here when
        # it can be tied to a room boundary by its own CAD geometry.  This
        # replaces the unbounded all-entity relation graph for room analysis.
        "dimension_mappings": dimension_mappings,
        "summary": {
            "wall_node_count": len(wall_graph.get("nodes", [])),
            "wall_edge_count": len(wall_graph.get("edges", [])),
            "wall_network_count": len(wall_graph.get("components", [])),
            "room_count": len(rooms),
            "enclosed_face_count": int(room_stats.get("faces_total") or 0),
            "faces_rejected_too_narrow": narrow,
            # One per *placed* symbol - see spatial/rooms.py::_opening_placements.
            "opening_count": len(openings),
            "unmatched_opening_count": len(unattributed),
            "depiction_linework_count": len(unplaced),
            # Every symbol the drawing places, whether or not it could be tied to a wall. This is
            # the count of openings *drawn*, and the one a reader normally means by "how many
            # doors": wall attribution is a separate question that legitimately fails for the
            # door-schedule legend, which is placed on the sheet rather than in a plan.
            "placed_opening_counts": {
                kind: sum(1 for o in openings if o["type"] == kind)
                + sum(1 for o in unattributed if o["type"] == kind)
                for kind in ("door", "window")
            },
            "wall_classification_method": wall_graph.get("classification_method", "none"),
            "mapped_dimension_count": len(dimension_mappings),
            "text_anchor_rooms_applied": text_anchor_applied,
            "vlm_hints_applied": vlm_hints_applied,
        },
        "warnings": warnings,
    }

    debug = {
        "relationships": {
            "wall_graph": wall_graph,
            "room_polygons": room_polygons,
            "openings": openings,
            "unmatched_openings": unmatched_openings,
            "containment": containment,
            "dimension_mappings": dimension_mappings,
        }
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    debug_output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.write_text(json.dumps(model, indent=2), encoding="utf-8")
    debug_output_path.write_text(json.dumps(debug, indent=2), encoding="utf-8")
    return model


def _classification_warnings(
    entities: List[Dict[str, Any]],
    wall_graph: Dict[str, Any],
    rooms: List[Dict[str, Any]],
) -> List[str]:
    """Make classification failures visible instead of letting them silently produce an
    empty spatial model that reads as "this drawing legitimately has no walls/rooms"."""
    warnings: List[str] = []
    geometry_entity_count = sum(
        1
        for e in entities
        if str(e.get("primitive_type") or e.get("type") or "").upper() in {"LINE", "POLYLINE", "LWPOLYLINE", "ARC"}
    )

    if geometry_entity_count and not wall_graph.get("wall_segments"):
        warnings.append(
            f"{geometry_entity_count} LINE/POLYLINE entities present but zero were classified as "
            "walls (no matching layer name, semantic_type, or geometry fallback candidate); "
            "compliance results derived from rooms/walls will be incomplete."
        )
    elif wall_graph.get("used_geometry_fallback"):
        warnings.append(
            f"No wall-identifying layer name or semantic_type found; {len(wall_graph.get('wall_segments', []))} "
            "wall segments were inferred from geometry alone (classification_method=geometry_fallback, "
            "lower confidence) because the source drawing doesn't use recognized architectural layer naming."
        )

    if wall_graph.get("wall_segments") and not rooms:
        warnings.append(
            "Wall segments were found but no closed room polygon could be formed from them "
            "(walls don't form a closed loop) - room/corridor-based compliance rules will report NOT_APPLICABLE."
        )

    return warnings


def _flatten_entities(
    payload: Dict[str, Any],
    page_semantic_path: Path,
    entity_registry_path: Path | None = None,
) -> List[Dict[str, Any]]:
    entities: List[Dict[str, Any]] = []

    if isinstance(payload.get("pages"), list) and payload["pages"] and isinstance(payload["pages"][0], dict):
        first_page = payload["pages"][0]
        if isinstance(first_page.get("entity_ids"), list):
            registry_raw = str(payload.get("entity_registry") or "")
            registry_ref = entity_registry_path or (Path(registry_raw) if registry_raw else None)
            if registry_ref is None:
                return entities
            if not registry_ref.is_absolute() and entity_registry_path is None:
                registry_ref = page_semantic_path.parent / registry_ref
            cache = EntityRegistryCache()
            registry = cache.load(registry_ref)
            for page in payload["pages"]:
                page_id = page.get("page_id")
                for entity_id in page.get("entity_ids", []):
                    resolved = registry.get(str(entity_id))
                    if resolved is None:
                        continue
                    flat = {
                        "id": resolved.get("entity_id"),
                        "primitive_type": resolved.get("entity_type"),
                        "geometry": dict(resolved.get("geometry") or {}),
                        "properties": dict(resolved.get("properties") or {}),
                        "source": {
                            "original_layer": resolved.get("layer"),
                            **dict(resolved.get("provenance") or {}),
                        },
                        "page_id": page_id,
                    }
                    entities.append(flat)
            return entities

    if isinstance(payload.get("pages"), list):
        for page in payload["pages"]:
            page_id = page.get("page_id")
            for entity in page.get("entities", []):
                flat = dict(entity)
                flat.setdefault("page_id", page_id)
                entities.append(flat)
        return entities

    if isinstance(payload.get("entities"), list):
        for entity in payload["entities"]:
            entities.append(dict(entity))
        return entities

    return entities
