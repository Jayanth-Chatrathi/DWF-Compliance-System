"""Build Phase 19 CAD Knowledge Graph and compatible knowledge model."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from .graph import BuildingKnowledgeGraph, CADKnowledgeGraph
from .models import (
    BuildingKnowledgeModel,
    KnowledgePage,
    KnowledgeRoom,
)

LOGGER = logging.getLogger(__name__)


def _page_entity_count(page_raw: Dict[str, Any]) -> int:
    """Number of entities on one page of page_semantic.json.

    The producer writes the page's entities as an "entity_ids" list plus an
    "entity_counts" per-type mapping. Older/other page shapes carrying an
    "entities" list are still honoured so this doesn't regress them to 0.
    """
    for key in ("entity_ids", "entities"):
        value = page_raw.get(key)
        if isinstance(value, list):
            return len(value)
    counts = page_raw.get("entity_counts")
    if isinstance(counts, dict):
        return sum(int(v) for v in counts.values() if isinstance(v, (int, float)))
    return 0


def build_knowledge_model(
    spatial_model_path: Path,
    page_semantic_path: Path,
    output_path: Path,
    entity_registry_path: Path | None = None,
    graph_output_path: Path | None = None,
) -> Dict[str, Any]:
    spatial = json.loads(spatial_model_path.read_text(encoding="utf-8"))
    page_semantic = json.loads(page_semantic_path.read_text(encoding="utf-8"))

    registry_ref: Path | None = entity_registry_path
    if registry_ref is None:
        registry_raw = str(page_semantic.get("entity_registry") or spatial.get("entity_registry") or "")
        if registry_raw:
            registry_ref = Path(registry_raw)
    if registry_ref is not None and not registry_ref.is_absolute():
        registry_ref = page_semantic_path.parent / registry_ref

    registry_entities: Dict[str, Dict[str, Any]] = {}
    registry_load_warning: str | None = None
    if registry_ref is not None and registry_ref.exists():
        try:
            registry_payload = json.loads(registry_ref.read_text(encoding="utf-8"))
            for raw in registry_payload.get("entities", []):
                if not isinstance(raw, dict):
                    continue
                entity_id = str(raw.get("entity_id") or "")
                if entity_id:
                    registry_entities[entity_id] = raw
        except (json.JSONDecodeError, OSError, UnicodeDecodeError, TypeError, AttributeError, KeyError) as exc:
            # A failed registry load silently emptied `registry_entities` here with
            # no log and no visible warning - downstream room/door/window lookups
            # would then all miss, and compliance rules would report
            # NOT_APPLICABLE/WARNING with no indication the *real* cause was a
            # corrupt/unreadable registry file rather than missing source data.
            LOGGER.warning("Failed to load entity registry from %s: %s", registry_ref, exc)
            registry_load_warning = f"Failed to load entity registry from {registry_ref}: {exc}"
            registry_entities = {}

    pages_by_id: Dict[str, Dict[str, Any]] = {}
    for page in page_semantic.get("pages", []):
        page_id = str(page.get("page_id") or "")
        if page_id:
            pages_by_id[page_id] = page
    containment_by_room = {
        c.get("room_id"): (c.get("contains") or {}) for c in spatial.get("spatial_containment", [])
    }
    dimensions_by_room: Dict[str, List[Dict[str, Any]]] = {}
    for mapping in spatial.get("dimension_mappings", []):
        if not isinstance(mapping, dict):
            continue
        room_id = str(mapping.get("room_id") or "")
        dimension_id = str(mapping.get("dimension_id") or "")
        wall_id = str(mapping.get("wall_id") or "")
        if room_id and dimension_id and wall_id:
            dimensions_by_room.setdefault(room_id, []).append(mapping)

    openings_by_wall: Dict[str, List[Dict[str, Any]]] = {}
    for opening in spatial.get("openings", []):
        if not isinstance(opening, dict):
            continue
        wall_id = str(opening.get("wall_id") or "")
        if wall_id:
            openings_by_wall.setdefault(wall_id, []).append(opening)

    rooms_by_page: Dict[str, List[KnowledgeRoom]] = {}
    for room in spatial.get("rooms", []):
        room_id = str(room.get("id"))
        page_id = str(room.get("page_id") or "unknown_page")
        boundary_ids = [str(w) for w in room.get("boundary", [])]

        contains = containment_by_room.get(room_id, {})
        door_ids = [str(eid) for eid in contains.get("doors", [])]
        window_ids = [str(eid) for eid in contains.get("windows", [])]
        annotation_ids = [str(eid) for eid in contains.get("furniture", [])] + [str(eid) for eid in contains.get("symbols", [])]
        dimension_mappings = sorted(
            dimensions_by_room.get(room_id, []),
            key=lambda mapping: (str(mapping.get("dimension_id")), str(mapping.get("wall_id"))),
        )
        mapped_dims = {str(mapping["dimension_id"]) for mapping in dimension_mappings}
        room_dims = {str(did) for did in room.get("dimension_ids", [])}
        dimension_ids = sorted(mapped_dims | room_dims)
        # VLM-read dimension texts (directly from the drawing image) are the most
        # accurate — prefer them over CAD coordinate-proximity guesses.
        # Fall back to the text_anchor proximity result when VLM was disabled or
        # didn't supply dimension values for this room.
        vlm_dim_texts = room.get("vlm_dimension_texts") or []
        cad_dim_texts = room.get("dimension_texts", [])
        dimension_texts = vlm_dim_texts if vlm_dim_texts else cad_dim_texts

        # Reflects the room's actual weakest bordering wall (see
        # spatial/rooms.py detect_rooms()) rather than a flat constant - a
        # room bounded entirely by clean layer-matched walls is far more
        # trustworthy than one with even one geometry_fallback-guessed wall,
        # and that difference should be visible, not hidden behind "0.85"
        # for every room regardless of how it was actually detected.
        room_confidence = float(room.get("confidence", 0.85))

        # VLM-derived label takes precedence over the bare internal id as the
        # human-readable room name.  When the VLM stage was disabled or found no
        # match, vlm_label is None and the room keeps its id as its name (same
        # as before, no regression).
        vlm_label = room.get("vlm_label") or None
        vlm_label_confidence = float(room.get("vlm_label_confidence") or 0.0)
        room_name = vlm_label if vlm_label else room_id

        evidence = []
        if room.get("source") == "vlm_fallback":
            evidence.append("vlm_fallback_polygon")
        else:
            evidence.append("closed_wall_boundary_detected")
        evidence.append("phase17_room_detection")
        if room_confidence < 0.6:
            evidence.append("low_confidence_geometry_fallback_wall_in_boundary")
        if vlm_label:
            evidence.append("vlm_label_matched")

        room_model = KnowledgeRoom(
            id=room_id,
            name=room_name,
            area=float(room.get("area", 0.0)),
            centroid=[float(c) for c in room.get("centroid", [0.0, 0.0])[:2]],
            wall_ids=sorted(boundary_ids),
            door_ids=sorted(door_ids),
            window_ids=sorted(window_ids),
            annotation_ids=sorted(annotation_ids),
            dimension_ids=dimension_ids,
            dimension_texts=dimension_texts,
            vlm_label=vlm_label,
            vlm_label_confidence=vlm_label_confidence,
            provenance={
                "source_room": room_id,
                "source_page": page_id,
                "boundary_wall_ids": boundary_ids,
                "dimension_mappings": dimension_mappings,
                "vlm_label": vlm_label,
                "vlm_label_confidence": vlm_label_confidence,
                "vlm_area_text": room.get("vlm_area_text"),
            },
            confidence=room_confidence,
            evidence=evidence,
        )
        rooms_by_page.setdefault(page_id, []).append(room_model)

    pages: List[KnowledgePage] = []
    room_to_page: Dict[str, str] = {}
    room_contains: Dict[str, Dict[str, List[str]]] = {}
    room_boundaries: Dict[str, List[str]] = {}

    for page_id in sorted(rooms_by_page.keys()):
        page_raw = pages_by_id.get(page_id, {})
        page_name = page_raw.get("page_name") or page_id
        for room_model in rooms_by_page[page_id]:
            room_to_page[room_model.id] = page_id
            room_boundaries[room_model.id] = list(room_model.wall_ids)
            room_contains[room_model.id] = {
                "doors": list(room_model.door_ids),
                "windows": list(room_model.window_ids),
                "annotations": list(room_model.annotation_ids),
                "dimensions": list(room_model.dimension_ids),
            }
        page_rooms = rooms_by_page[page_id]
        # Average of this page's own room confidences - a page where every
        # room came from clean layer-matched walls should read as more
        # trustworthy than one leaning on geometry_fallback guesses. A page
        # with no detected rooms carries no such signal either way, so it
        # keeps the prior neutral default rather than being marked "low".
        page_confidence = (
            round(sum(r.confidence for r in page_rooms) / len(page_rooms), 4)
            if page_rooms
            else 0.9
        )
        pages.append(
            KnowledgePage(
                id=page_id,
                name=page_name,
                rooms=sorted(page_rooms, key=lambda r: r.id),
                provenance={
                    "source_page": page_id,
                    # page_semantic.json records a page's entities as "entity_ids"
                    # (see process_dwg._write_page_semantic); there is no "entities"
                    # key, so reading one reported every page as holding 0 entities.
                    "page_entity_count": _page_entity_count(page_raw),
                },
                confidence=page_confidence,
                evidence=["phase15b_page_segmentation", "phase15c_normalized_semantic"],
            )
        )

    building_model = BuildingKnowledgeModel(
        building={
            "id": "building_001",
            "name": page_semantic_path.stem,
            "pages": [p.to_dict() for p in pages],
            "entity_registry": str(registry_ref) if registry_ref is not None else None,
            "provenance": {
                "spatial_model": str(spatial_model_path),
                "page_semantic": str(page_semantic_path),
            },
            "confidence": 0.9,
            "evidence": ["phase19_knowledge_builder"],
        }
    )

    model_dict = building_model.to_dict()
    if registry_load_warning:
        model_dict.setdefault("warnings", []).append(registry_load_warning)

    graph = CADKnowledgeGraph()
    building_id = str(model_dict.get("building", {}).get("id") or "building_001")
    building_name = str(model_dict.get("building", {}).get("name") or "building")
    graph.add_node(building_id, "Building", building_name, {"source": str(page_semantic_path)})

    edge_counter = 0

    def _edge_id(prefix: str) -> str:
        nonlocal edge_counter
        edge_counter += 1
        return f"{prefix}_{edge_counter:06d}"

    page_ids = sorted(rooms_by_page.keys())
    for page_id in page_ids:
        page_node_id = f"page::{page_id}"
        page_raw = pages_by_id.get(page_id, {})
        graph.add_node(
            page_node_id,
            "Page",
            str(page_raw.get("page_name") or page_id),
            {
                "page_id": page_id,
                "entity_count": len(page_raw.get("entity_ids", [])),
            },
        )
        graph.add_edge(_edge_id("contains"), "CONTAINS", building_id, page_node_id)

    created_nodes: set[str] = {building_id}

    def _ensure_node(node_id: str, node_type: str, name: str | None = None, properties: Dict[str, Any] | None = None) -> None:
        if node_id in created_nodes:
            return
        graph.add_node(node_id, node_type, name=name, properties=properties)
        created_nodes.add(node_id)

    for room_id, page_id in sorted(room_to_page.items(), key=lambda kv: kv[0]):
        page_node_id = f"page::{page_id}"
        room_payload = next(
            (room for room in rooms_by_page.get(page_id, []) if room.id == room_id),
            None,
        )
        room_name = room_payload.name if room_payload else room_id
        room_node_id = room_id
        _ensure_node(
            room_node_id,
            "Room",
            room_name,
            {
                "page_id": page_id,
                "area": float(room_payload.area if room_payload else 0.0),
                "centroid": list(room_payload.centroid if room_payload else []),
            },
        )
        graph.add_edge(_edge_id("contains"), "CONTAINS", page_node_id, room_node_id)

        for wall_id in sorted(room_boundaries.get(room_id, [])):
            wall_record = registry_entities.get(wall_id, {})
            _ensure_node(
                wall_id,
                "Wall",
                str(wall_record.get("original_id") or wall_id),
                {
                    "page_id": page_id,
                    "layer": wall_record.get("layer"),
                },
            )
            graph.add_edge(_edge_id("contains"), "CONTAINS", room_node_id, wall_id)
            graph.add_edge(_edge_id("boundary"), "BOUNDARY_OF", wall_id, room_node_id)

        contains = room_contains.get(room_id, {})
        for door_id in sorted(contains.get("doors", [])):
            door_record = registry_entities.get(door_id, {})
            _ensure_node(
                door_id,
                "Door",
                str(door_record.get("original_id") or door_id),
                {
                    "page_id": page_id,
                    "layer": door_record.get("layer"),
                },
            )
            graph.add_edge(_edge_id("contains"), "CONTAINS", room_node_id, door_id)

        for window_id in sorted(contains.get("windows", [])):
            window_record = registry_entities.get(window_id, {})
            _ensure_node(
                window_id,
                "Window",
                str(window_record.get("original_id") or window_id),
                {
                    "page_id": page_id,
                    "layer": window_record.get("layer"),
                },
            )
            graph.add_edge(_edge_id("contains"), "CONTAINS", room_node_id, window_id)

        for annotation_id in sorted(contains.get("annotations", [])):
            annotation_record = registry_entities.get(annotation_id, {})
            _ensure_node(
                annotation_id,
                "Annotation",
                str(annotation_record.get("original_id") or annotation_id),
                {
                    "page_id": page_id,
                    "layer": annotation_record.get("layer"),
                },
            )
            graph.add_edge(_edge_id("contains"), "CONTAINS", room_node_id, annotation_id)
            graph.add_edge(_edge_id("annotates"), "ANNOTATES", annotation_id, room_node_id)

        for mapping in dimensions_by_room.get(room_id, []):
            dimension_id = str(mapping["dimension_id"])
            wall_id = str(mapping["wall_id"])
            dimension_record = registry_entities.get(dimension_id, {})
            _ensure_node(
                dimension_id,
                "Dimension",
                str(dimension_record.get("original_id") or dimension_id),
                {
                    "page_id": page_id,
                    "layer": dimension_record.get("layer"),
                    "measurement": mapping.get("measurement"),
                    "confidence": mapping.get("confidence"),
                },
            )
            # A dimension belongs to one particular room only when its CAD
            # reference geometry supports that claim; it is never assigned to
            # the first room merely because it shares a page with it.
            graph.add_edge(
                _edge_id("annotates"),
                "ANNOTATES",
                dimension_id,
                room_node_id,
                {"confidence": mapping.get("confidence"), "distance": mapping.get("distance")},
            )
            _ensure_node(wall_id, "Wall", wall_id, {"page_id": page_id})
            graph.add_edge(
                _edge_id("measures"),
                "MEASURES",
                dimension_id,
                wall_id,
                {"measurement": mapping.get("measurement"), "confidence": mapping.get("confidence")},
            )

    for opening in spatial.get("openings", []):
        if not isinstance(opening, dict):
            continue
        wall_id = str(opening.get("wall_id") or "")
        entity_id = str(opening.get("entity_id") or "")
        opening_type = str(opening.get("type") or "").lower()
        if not wall_id or not entity_id:
            continue
        if opening_type == "door":
            _ensure_node(entity_id, "Door", entity_id, {"page_id": opening.get("page_id")})
        elif opening_type == "window":
            _ensure_node(entity_id, "Window", entity_id, {"page_id": opening.get("page_id")})
        else:
            continue
        _ensure_node(wall_id, "Wall", wall_id, {"page_id": opening.get("page_id")})
        graph.add_edge(_edge_id("opening"), "HAS_OPENING", wall_id, entity_id, {"distance": opening.get("distance")})

    node_to_walls: Dict[str, List[str]] = {}
    for edge in spatial.get("wall_network", {}).get("edges", []):
        if not isinstance(edge, dict):
            continue
        wall_id = str(edge.get("wall_id") or "")
        if not wall_id:
            continue
        for endpoint in (str(edge.get("start_node") or ""), str(edge.get("end_node") or "")):
            if endpoint:
                node_to_walls.setdefault(endpoint, []).append(wall_id)

    connected_pairs: set[tuple[str, str]] = set()
    for walls in node_to_walls.values():
        unique = sorted(set(walls))
        for i in range(len(unique)):
            for j in range(i + 1, len(unique)):
                a = unique[i]
                b = unique[j]
                pair = (a, b) if a < b else (b, a)
                if pair in connected_pairs:
                    continue
                connected_pairs.add(pair)
                _ensure_node(a, "Wall", a, {})
                _ensure_node(b, "Wall", b, {})
                graph.add_edge(_edge_id("connect"), "CONNECTED_TO", pair[0], pair[1])

    wall_to_rooms: Dict[str, List[str]] = {}
    for room_id, walls in room_boundaries.items():
        for wall_id in walls:
            wall_to_rooms.setdefault(wall_id, []).append(room_id)

    adjacent_pairs: set[tuple[str, str]] = set()
    for wall_id, room_ids in wall_to_rooms.items():
        unique_rooms = sorted(set(room_ids))
        if len(unique_rooms) < 2:
            continue
        for i in range(len(unique_rooms)):
            for j in range(i + 1, len(unique_rooms)):
                a = unique_rooms[i]
                b = unique_rooms[j]
                pair = (a, b) if a < b else (b, a)
                if pair in adjacent_pairs:
                    continue
                adjacent_pairs.add(pair)
                graph.add_edge(_edge_id("adjacent"), "ADJACENT_TO", pair[0], pair[1], {"via_wall": wall_id})

    graph_payload = graph.to_dict()
    model_dict["knowledge_graph"] = graph_payload

    graph = BuildingKnowledgeGraph(model_dict)
    model_dict["queries"] = {
        "supported": [
            "What walls define room 101?",
            "What doors exist in this room?",
            "Which rooms have windows?",
        ],
        "examples": [
            graph.query("What walls define room 101?"),
            graph.query("What doors exist in this room?"),
            graph.query("Which rooms have windows?"),
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(model_dict, indent=2), encoding="utf-8")

    resolved_graph_path = graph_output_path or (output_path.parent / "knowledge_graph.json")
    resolved_graph_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_graph_path.write_text(json.dumps(graph_payload, indent=2), encoding="utf-8")

    return model_dict


def build_knowledge_graph(
    spatial_model_path: Path,
    page_semantic_path: Path,
    output_path: Path,
    entity_registry_path: Path | None = None,
) -> Dict[str, Any]:
    temp_model_path = output_path.parent / "building_knowledge_model.json"
    model = build_knowledge_model(
        spatial_model_path=spatial_model_path,
        page_semantic_path=page_semantic_path,
        output_path=temp_model_path,
        entity_registry_path=entity_registry_path,
        graph_output_path=output_path,
    )
    return dict(model.get("knowledge_graph") or {})

