"""Phase 20 CAD query engine.

Execution is index/graph driven:
- Entity Store indexes (type/layer/id)
- Knowledge Graph adjacency/type lookups
- Spatial index probe over candidate subsets
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Set

from entity_store.cache import EntityRegistryCache
from relations.evaluators import entity_bounds
from spatial.bounds import Bounds
from spatial.index import SpatialIndex

from knowledge.graph import CADKnowledgeGraph
from query.planner import QueryPlan, QueryPlanner


@dataclass
class QueryStats:
    used_entity_store: bool = False
    used_spatial_index: bool = False
    used_knowledge_graph: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CADQueryEngine:
    def __init__(self, entity_registry_path: Path, knowledge_graph_path: Path) -> None:
        self._cache = EntityRegistryCache()
        self._registry = self._cache.load(entity_registry_path)
        graph_payload = json.loads(knowledge_graph_path.read_text(encoding="utf-8"))
        self._graph = CADKnowledgeGraph(graph_payload)
        self._planner = QueryPlanner()

    def execute(self, query: str) -> Dict[str, Any]:
        plan = self._planner.plan(query)
        stats = QueryStats()

        if plan.intent == "find_all_doors":
            results = self._find_all_doors(stats)
        elif plan.intent == "find_connected_walls_to_room":
            results = self._find_connected_walls_to_room(str(plan.params.get("room_ref") or ""), stats)
        elif plan.intent == "find_all_dimensions":
            results = self._find_all_dimensions(stats)
        elif plan.intent == "find_rooms_without_exit":
            results = self._find_rooms_without_exit(stats)
        elif plan.intent == "find_walls_on_layer":
            results = self._find_walls_on_layer(str(plan.params.get("layer") or ""), stats)
        else:
            results = []

        return {
            "query": query,
            "plan": plan.to_dict(),
            "count": len(results),
            "results": results,
            "stats": stats.to_dict(),
        }

    def _find_all_doors(self, stats: QueryStats) -> List[Dict[str, Any]]:
        stats.used_knowledge_graph = True
        door_nodes = self._graph.nodes_by_type("Door")

        stats.used_entity_store = True
        out: List[Dict[str, Any]] = []
        for node in door_nodes:
            entity_id = str(node.get("id") or "")
            if not entity_id:
                continue
            record = self._registry.get(entity_id)
            if record:
                out.append({"id": entity_id, "source": "entity_store", "entity": record})
            else:
                out.append({"id": entity_id, "source": "knowledge_graph", "entity": node})
        return sorted(out, key=lambda item: item["id"])

    def _find_connected_walls_to_room(self, room_ref: str, stats: QueryStats) -> List[Dict[str, Any]]:
        stats.used_knowledge_graph = True
        room = self._graph.find_room(room_ref)
        if not room:
            return []

        room_id = str(room.get("id") or "")
        boundary = self._graph.neighbors(room_id, edge_type="BOUNDARY_OF", direction="in")
        wall_ids: Set[str] = {str(n.get("id")) for n in boundary if n.get("type") == "Wall"}

        expanded: Set[str] = set(wall_ids)
        for wall_id in list(wall_ids):
            for node in self._graph.find_connected_walls(wall_id):
                if node.get("type") == "Wall":
                    expanded.add(str(node.get("id")))

        wall_records = self._load_wall_records(expanded)

        envelope = self._room_envelope(wall_records)
        if envelope is None:
            return [{"id": eid, "entity": wall_records[eid]} for eid in sorted(wall_records)]

        stats.used_spatial_index = True
        idx = SpatialIndex(cell_size=256.0)
        for eid, raw in wall_records.items():
            b = entity_bounds(raw)
            if b is not None:
                idx.insert(eid, b)

        hits = set(idx.intersects(envelope))
        out = [{"id": eid, "entity": wall_records[eid]} for eid in sorted(wall_records) if eid in hits]
        return out

    def _find_all_dimensions(self, stats: QueryStats) -> List[Dict[str, Any]]:
        stats.used_entity_store = True
        indexed = self._registry.lookup_by_type("DIMENSION")
        if indexed:
            return [{"id": str(raw.get("entity_id") or ""), "entity": raw} for raw in indexed]

        stats.used_knowledge_graph = True
        return [
            {"id": str(node.get("id") or ""), "entity": node}
            for node in self._graph.nodes_by_type("Dimension")
        ]

    def _find_rooms_without_exit(self, stats: QueryStats) -> List[Dict[str, Any]]:
        stats.used_knowledge_graph = True
        out: List[Dict[str, Any]] = []
        for room in self._graph.nodes_by_type("Room"):
            room_id = str(room.get("id") or "")
            openings = self._graph.find_openings(room_id)
            has_exit = any(node.get("type") == "Door" for node in openings)
            if not has_exit:
                out.append({"id": room_id, "room": room, "opening_count": len(openings)})
        return sorted(out, key=lambda item: item["id"])

    def _find_walls_on_layer(self, layer: str, stats: QueryStats) -> List[Dict[str, Any]]:
        stats.used_entity_store = True
        layer_entities = self._registry.lookup_by_layer(layer)
        out: List[Dict[str, Any]] = []
        for raw in layer_entities:
            entity_type = str(raw.get("entity_type") or "").upper()
            if entity_type == "WALL":
                out.append({"id": str(raw.get("entity_id") or ""), "entity": raw})
        return sorted(out, key=lambda item: item["id"])

    def _load_wall_records(self, ids: Set[str]) -> Dict[str, Dict[str, Any]]:
        records: Dict[str, Dict[str, Any]] = {}
        for entity_id in ids:
            raw = self._registry.get(entity_id)
            if raw and str(raw.get("entity_type") or "").upper() == "WALL":
                records[entity_id] = raw
        return records

    @staticmethod
    def _room_envelope(walls: Dict[str, Dict[str, Any]]) -> Bounds | None:
        xs_min: List[float] = []
        ys_min: List[float] = []
        xs_max: List[float] = []
        ys_max: List[float] = []
        for raw in walls.values():
            b = entity_bounds(raw)
            if b is None:
                continue
            xs_min.append(b.min_x)
            ys_min.append(b.min_y)
            xs_max.append(b.max_x)
            ys_max.append(b.max_y)

        if not xs_min:
            return None
        return Bounds(min(xs_min), min(ys_min), max(xs_max), max(ys_max))
