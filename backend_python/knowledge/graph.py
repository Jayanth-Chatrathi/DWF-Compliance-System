"""Phase 19 CAD Knowledge Graph.

The graph is represented as typed nodes and edges and supports lightweight
traversal/query helpers for CAD spatial and semantic relationships.
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any, Deque, Dict, Iterable, List, Set

NODE_TYPES: Set[str] = {
    "Building",
    "Page",
    "Room",
    "Wall",
    "Door",
    "Window",
    "Annotation",
    "Dimension",
}

EDGE_TYPES: Set[str] = {
    "CONTAINS",
    "CONNECTED_TO",
    "HAS_OPENING",
    "ADJACENT_TO",
    "ANNOTATES",
    "BOUNDARY_OF",
    "MEASURES",
}


class CADKnowledgeGraph:
    def __init__(self, payload: Dict[str, Any] | None = None) -> None:
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._nodes_by_type: Dict[str, Set[str]] = {}
        self._edges: Dict[str, Dict[str, Any]] = {}
        self._out: Dict[str, List[str]] = {}
        self._in: Dict[str, List[str]] = {}
        self._room_aliases: Dict[str, str] = {}

        if payload:
            self._load(payload)

    def add_node(self, node_id: str, node_type: str, name: str | None = None, properties: Dict[str, Any] | None = None) -> None:
        if node_type not in NODE_TYPES:
            raise ValueError(f"Unsupported node type: {node_type}")
        node = {
            "id": str(node_id),
            "type": node_type,
            "name": name,
            "properties": dict(properties or {}),
        }
        self._nodes[str(node_id)] = node
        self._nodes_by_type.setdefault(node_type, set()).add(str(node_id))
        self._out.setdefault(str(node_id), [])
        self._in.setdefault(str(node_id), [])
        if node_type == "Room":
            self._index_room_aliases(node)

    def add_edge(self, edge_id: str, edge_type: str, source: str, target: str, properties: Dict[str, Any] | None = None) -> None:
        if edge_type not in EDGE_TYPES:
            raise ValueError(f"Unsupported edge type: {edge_type}")
        sid = str(source)
        tid = str(target)
        if sid not in self._nodes or tid not in self._nodes:
            return

        edge = {
            "id": str(edge_id),
            "type": edge_type,
            "source": sid,
            "target": tid,
            "properties": dict(properties or {}),
        }
        self._edges[str(edge_id)] = edge
        self._out.setdefault(sid, []).append(str(edge_id))
        self._in.setdefault(tid, []).append(str(edge_id))

    def get_node(self, node_id: str) -> Dict[str, Any] | None:
        return self._nodes.get(str(node_id))

    def nodes_by_type(self, node_type: str) -> List[Dict[str, Any]]:
        ids = sorted(self._nodes_by_type.get(str(node_type), set()))
        return [self._nodes[node_id] for node_id in ids if node_id in self._nodes]

    def neighbors(self, node_id: str, edge_type: str | None = None, direction: str = "out") -> List[Dict[str, Any]]:
        nid = str(node_id)
        edges = self._out.get(nid, []) if direction == "out" else self._in.get(nid, [])
        out: List[Dict[str, Any]] = []
        for eid in edges:
            edge = self._edges.get(eid)
            if not edge:
                continue
            if edge_type and edge.get("type") != edge_type:
                continue
            other_id = edge.get("target") if direction == "out" else edge.get("source")
            node = self._nodes.get(str(other_id))
            if node:
                out.append(node)
        return out

    def traverse(
        self,
        start_node_id: str,
        max_depth: int = 2,
        edge_types: Iterable[str] | None = None,
        direction: str = "out",
    ) -> Dict[str, Any]:
        start = str(start_node_id)
        if start not in self._nodes:
            return {"start": start, "nodes": [], "edges": []}

        allowed = set(edge_types or EDGE_TYPES)
        queue: Deque[tuple[str, int]] = deque([(start, 0)])
        visited: Set[str] = {start}
        traversed_edges: Set[str] = set()

        while queue:
            nid, depth = queue.popleft()
            if depth >= max_depth:
                continue
            edge_ids = self._out.get(nid, []) if direction == "out" else self._in.get(nid, [])
            for eid in edge_ids:
                edge = self._edges.get(eid)
                if not edge:
                    continue
                if edge.get("type") not in allowed:
                    continue
                traversed_edges.add(eid)
                other_id = str(edge.get("target") if direction == "out" else edge.get("source"))
                if other_id not in visited:
                    visited.add(other_id)
                    queue.append((other_id, depth + 1))

        return {
            "start": start,
            "nodes": [self._nodes[nid] for nid in sorted(visited) if nid in self._nodes],
            "edges": [self._edges[eid] for eid in sorted(traversed_edges) if eid in self._edges],
        }

    def find_room(self, room_ref: str) -> Dict[str, Any] | None:
        key = str(room_ref or "").strip().lower()
        room_id = self._room_aliases.get(key)
        if room_id:
            return self._nodes.get(room_id)
        return None

    def find_connected_walls(self, wall_id: str) -> List[Dict[str, Any]]:
        wid = str(wall_id)
        related: Dict[str, Dict[str, Any]] = {}
        for direction in ("out", "in"):
            edge_ids = self._out.get(wid, []) if direction == "out" else self._in.get(wid, [])
            for eid in edge_ids:
                edge = self._edges.get(eid)
                if not edge or edge.get("type") != "CONNECTED_TO":
                    continue
                other_id = str(edge.get("target") if direction == "out" else edge.get("source"))
                node = self._nodes.get(other_id)
                if node and node.get("type") == "Wall":
                    related[other_id] = node
        return [related[k] for k in sorted(related)]

    def find_adjacent_rooms(self, room_ref: str) -> List[Dict[str, Any]]:
        room = self.find_room(room_ref)
        if not room:
            return []

        rid = str(room.get("id"))
        out: Dict[str, Dict[str, Any]] = {}

        for direction in ("out", "in"):
            edge_ids = self._out.get(rid, []) if direction == "out" else self._in.get(rid, [])
            for eid in edge_ids:
                edge = self._edges.get(eid)
                if not edge or edge.get("type") != "ADJACENT_TO":
                    continue
                other_id = str(edge.get("target") if direction == "out" else edge.get("source"))
                node = self._nodes.get(other_id)
                if node and node.get("type") == "Room" and other_id != rid:
                    out[other_id] = node

        if out:
            return [out[k] for k in sorted(out)]

        shared_walls: Set[str] = set()
        for edge in self._edges.values():
            if edge.get("type") == "BOUNDARY_OF" and edge.get("target") == rid:
                shared_walls.add(str(edge.get("source")))

        for wall_id in shared_walls:
            for edge in self._edges.values():
                if edge.get("type") != "BOUNDARY_OF":
                    continue
                if edge.get("source") != wall_id:
                    continue
                other_room_id = str(edge.get("target"))
                if other_room_id == rid:
                    continue
                node = self._nodes.get(other_room_id)
                if node and node.get("type") == "Room":
                    out[other_room_id] = node

        return [out[k] for k in sorted(out)]

    def find_openings(self, room_ref: str) -> List[Dict[str, Any]]:
        room = self.find_room(room_ref)
        if not room:
            return []

        rid = str(room.get("id"))
        openings: Dict[str, Dict[str, Any]] = {}

        for node in self.neighbors(rid, edge_type="CONTAINS", direction="out"):
            if node.get("type") in {"Door", "Window"}:
                openings[str(node.get("id"))] = node

        for wall in self.neighbors(rid, edge_type="BOUNDARY_OF", direction="in"):
            wid = str(wall.get("id"))
            for opening in self.neighbors(wid, edge_type="HAS_OPENING", direction="out"):
                if opening.get("type") in {"Door", "Window"}:
                    openings[str(opening.get("id"))] = opening

        return [openings[k] for k in sorted(openings)]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": [self._nodes[nid] for nid in sorted(self._nodes)],
            "edges": [self._edges[eid] for eid in sorted(self._edges)],
            "stats": {
                "node_count": len(self._nodes),
                "edge_count": len(self._edges),
                "node_types": self._count_types(self._nodes.values()),
                "edge_types": self._count_types(self._edges.values()),
            },
        }

    def _load(self, payload: Dict[str, Any]) -> None:
        graph_payload = payload.get("knowledge_graph") if "knowledge_graph" in payload else payload
        for node in graph_payload.get("nodes", []):
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("id") or "")
            node_type = str(node.get("type") or "")
            if not node_id or node_type not in NODE_TYPES:
                continue
            self.add_node(node_id, node_type, node.get("name"), dict(node.get("properties") or {}))

        for edge in graph_payload.get("edges", []):
            if not isinstance(edge, dict):
                continue
            edge_id = str(edge.get("id") or "")
            edge_type = str(edge.get("type") or "")
            if not edge_id or edge_type not in EDGE_TYPES:
                continue
            self.add_edge(
                edge_id,
                edge_type,
                str(edge.get("source") or ""),
                str(edge.get("target") or ""),
                dict(edge.get("properties") or {}),
            )

    def _index_room_aliases(self, room_node: Dict[str, Any]) -> None:
        room_id = str(room_node.get("id") or "")
        if not room_id:
            return
        self._room_aliases[room_id.lower()] = room_id
        name = str(room_node.get("name") or "").strip()
        if name:
            self._room_aliases[name.lower()] = room_id

        m = re.search(r"room[_\s-]*([a-z0-9_\-]+)", room_id.lower())
        if m:
            self._room_aliases[m.group(1)] = room_id

    @staticmethod
    def _count_types(items: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for item in items:
            t = str(item.get("type") or "UNKNOWN")
            counts[t] = counts.get(t, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: kv[0]))


class BuildingKnowledgeGraph(CADKnowledgeGraph):
    """Compatibility adapter over the Phase 19 CADKnowledgeGraph."""

    def walls_defining_room(self, room_ref: str) -> List[Dict[str, Any]]:
        room = self.find_room(room_ref)
        if not room:
            return []
        rid = str(room.get("id"))
        walls = self.neighbors(rid, edge_type="BOUNDARY_OF", direction="in")
        return [{"id": str(node.get("id"))} for node in sorted(walls, key=lambda n: str(n.get("id")))]

    def doors_in_room(self, room_ref: str) -> List[Dict[str, Any]]:
        openings = self.find_openings(room_ref)
        doors = [n for n in openings if n.get("type") == "Door"]
        return [{"id": str(node.get("id"))} for node in sorted(doors, key=lambda n: str(n.get("id")))]

    def rooms_with_windows(self) -> List[Dict[str, Any]]:
        rooms: List[Dict[str, Any]] = []
        for node in self._nodes.values():
            if node.get("type") != "Room":
                continue
            room_id = str(node.get("id"))
            contains = self.neighbors(room_id, edge_type="CONTAINS", direction="out")
            if any(n.get("type") == "Window" for n in contains):
                rooms.append({"id": room_id, "name": node.get("name")})
        return sorted(rooms, key=lambda r: str(r.get("id")))

    def query(self, question: str) -> Dict[str, Any]:
        q = question.strip().lower()

        if "what walls define" in q or "walls define room" in q:
            room_ref = self._extract_room_reference(question)
            return {
                "query": question,
                "type": "walls_defining_room",
                "room": room_ref,
                "results": self.walls_defining_room(room_ref),
            }

        if "what doors exist" in q or "doors in room" in q:
            room_ref = self._extract_room_reference(question)
            return {
                "query": question,
                "type": "doors_in_room",
                "room": room_ref,
                "results": self.doors_in_room(room_ref),
            }

        if "which rooms have windows" in q:
            return {
                "query": question,
                "type": "rooms_with_windows",
                "results": self.rooms_with_windows(),
            }

        return {"query": question, "type": "unsupported", "results": []}

    def _extract_room_reference(self, question: str) -> str:
        lowered = question.lower()
        m = re.search(r"room\s+([a-z0-9_\-]+)", lowered)
        if m:
            token = m.group(1)
            room = self.find_room(token)
            if room:
                return str(room.get("id"))
            room = self.find_room(f"room_{token}")
            if room:
                return str(room.get("id"))
            return token

        room_ids = sorted(str(node_id) for node_id, node in self._nodes.items() if node.get("type") == "Room")
        return room_ids[0] if room_ids else ""
