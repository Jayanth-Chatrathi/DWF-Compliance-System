"""Phase 17 spatial and topological understanding pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from entity_store.cache import EntityRegistryCache

from .graph import build_wall_graph
from .rooms import detect_openings, detect_rooms, detect_spatial_containment

ProgressCallback = Callable[[str, Dict[str, Any]], None]


def build_spatial_model(
    page_semantic_path: Path,
    output_path: Path,
    debug_output_path: Path,
    entity_registry_path: Path | None = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> Dict[str, Any]:
    def _heartbeat_adapter(name: str) -> Optional[Callable[[Dict[str, Any]], None]]:
        if progress_callback is None:
            return None
        return lambda details: progress_callback(name, details)

    payload = json.loads(page_semantic_path.read_text(encoding="utf-8"))
    entities = _flatten_entities(payload, page_semantic_path, entity_registry_path=entity_registry_path)

    wall_graph = build_wall_graph(entities, progress_callback=_heartbeat_adapter("Building wall graph"))
    rooms, room_polygons = detect_rooms(wall_graph)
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
    )
    warnings = _classification_warnings(entities, wall_graph, rooms)
    if unmatched_openings:
        door_count = sum(1 for o in unmatched_openings if o["type"] == "door")
        window_count = sum(1 for o in unmatched_openings if o["type"] == "window")
        sample_ids = ", ".join(o["entity_id"] for o in unmatched_openings[:10] if o["entity_id"])
        warnings.append(
            f"{len(unmatched_openings)} door/window entities ({door_count} door(s), "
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
        "summary": {
            "wall_node_count": len(wall_graph.get("nodes", [])),
            "wall_edge_count": len(wall_graph.get("edges", [])),
            "wall_network_count": len(wall_graph.get("components", [])),
            "room_count": len(rooms),
            "opening_count": len(openings),
            "unmatched_opening_count": len(unmatched_openings),
            "wall_classification_method": wall_graph.get("classification_method", "none"),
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
            if not registry_ref.is_absolute():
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
