"""Phase 20 query planner for CAD query engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List


@dataclass(frozen=True)
class QueryPlan:
    intent: str
    params: Dict[str, Any]
    data_sources: List[str]
    steps: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "params": dict(self.params),
            "data_sources": list(self.data_sources),
            "steps": list(self.steps),
        }


class QueryPlanner:
    _ROOM_REF_RE = re.compile(r"room\s+([a-z0-9_\-]+)", re.IGNORECASE)
    _LAYER_RE = re.compile(r"layer\s+([a-z0-9_\-]+)", re.IGNORECASE)

    def plan(self, query: str) -> QueryPlan:
        text = (query or "").strip()
        lowered = text.lower()

        if "find all doors" in lowered:
            return QueryPlan(
                intent="find_all_doors",
                params={},
                data_sources=["knowledge_graph", "entity_store"],
                steps=[
                    "Fetch Door nodes from knowledge graph type index",
                    "Hydrate node metadata from entity store by id",
                ],
            )

        if "find all walls connected to room" in lowered:
            room_ref = self._extract_room_ref(text)
            return QueryPlan(
                intent="find_connected_walls_to_room",
                params={"room_ref": room_ref},
                data_sources=["knowledge_graph", "entity_store", "spatial_index"],
                steps=[
                    "Resolve room node from knowledge graph aliases",
                    "Get boundary walls and one-hop CONNECTED_TO walls",
                    "Build local spatial index over candidate wall bounds",
                    "Spatially filter candidates by room envelope",
                ],
            )

        if "find all dimensions" in lowered:
            return QueryPlan(
                intent="find_all_dimensions",
                params={},
                data_sources=["entity_store", "knowledge_graph"],
                steps=[
                    "Lookup DIMENSION entities via entity store type index",
                    "Fallback to Dimension nodes in knowledge graph",
                ],
            )

        if "find every room without an exit" in lowered:
            return QueryPlan(
                intent="find_rooms_without_exit",
                params={},
                data_sources=["knowledge_graph"],
                steps=[
                    "Fetch Room nodes from knowledge graph type index",
                    "Find openings for each room and keep rooms without Door exits",
                ],
            )

        if "find every wall on layer" in lowered:
            layer = self._extract_layer(text)
            return QueryPlan(
                intent="find_walls_on_layer",
                params={"layer": layer},
                data_sources=["entity_store"],
                steps=[
                    "Lookup entities by layer using entity store layer index",
                    "Filter layer result to WALL entities",
                ],
            )

        return QueryPlan(
            intent="unsupported",
            params={},
            data_sources=[],
            steps=["No matching query template"],
        )

    def _extract_room_ref(self, text: str) -> str:
        m = self._ROOM_REF_RE.search(text)
        if m:
            token = str(m.group(1)).strip()
            if token.lower().startswith("room"):
                return token
            return f"room_{token}"
        return ""

    def _extract_layer(self, text: str) -> str:
        m = self._LAYER_RE.search(text)
        if m:
            return str(m.group(1)).strip()
        return ""
