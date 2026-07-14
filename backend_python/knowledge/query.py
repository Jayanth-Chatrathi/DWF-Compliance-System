"""Phase 19 query API for CAD knowledge graphs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from .graph import CADKnowledgeGraph


def find_room(graph: CADKnowledgeGraph, room_ref: str) -> Dict[str, Any] | None:
    return graph.find_room(room_ref)


def find_connected_walls(graph: CADKnowledgeGraph, wall_id: str) -> List[Dict[str, Any]]:
    return graph.find_connected_walls(wall_id)


def find_adjacent_rooms(graph: CADKnowledgeGraph, room_ref: str) -> List[Dict[str, Any]]:
    return graph.find_adjacent_rooms(room_ref)


def find_openings(graph: CADKnowledgeGraph, room_ref: str) -> List[Dict[str, Any]]:
    return graph.find_openings(room_ref)


def load_graph(path: Path) -> CADKnowledgeGraph:
    payload = path.read_text(encoding="utf-8")
    import json

    return CADKnowledgeGraph(json.loads(payload))
