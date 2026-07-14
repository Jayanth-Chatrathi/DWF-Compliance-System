"""Compliance evaluation engine for Phase 19."""

from __future__ import annotations

import math
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from domain_profiles import resolve_domain_profile
from entity_store.cache import EntityRegistryCache

from .models import ComplianceReport, RuleDefinition, RuleEvaluation, utc_now_iso
from .rules import get_default_rules, load_rules_from_file


def evaluate_knowledge_model(
    knowledge_model: Dict[str, Any],
    source_label: str = "",
    rules: Sequence[RuleDefinition] | None = None,
    domain_profile: str = "building",
) -> ComplianceReport:
    rooms = list(_iter_rooms(knowledge_model))
    entities = _load_entity_lookup(knowledge_model, source_label)
    evaluations: List[RuleEvaluation] = []
    profile_terms = resolve_domain_profile(domain_profile)
    corridor_terms = [str(t).lower() for t in profile_terms.get("corridor_terms", [])]

    active_rules = list(rules) if rules is not None else get_default_rules(domain_profile=domain_profile)
    for rule in active_rules:
        if rule.id == "R-CORRIDOR-MIN-WIDTH":
            evaluations.extend(_evaluate_min_corridor_width(rule, rooms, entities, corridor_terms))
        elif rule.id == "R-DOOR-MIN-WIDTH":
            evaluations.extend(_evaluate_door_width(rule, rooms, entities))
        elif rule.id == "R-EMERGENCY-EXIT-PRESENCE":
            evaluations.extend(_evaluate_emergency_exit_presence(rule, rooms, entities))
        elif rule.id == "R-ACCESSIBILITY-CLEARANCE":
            evaluations.extend(_evaluate_accessibility_clearance(rule, rooms, entities))

    summary = {
        "total": len(evaluations),
        "passed": sum(1 for e in evaluations if e.status == "PASSED"),
        "failed": sum(1 for e in evaluations if e.status == "FAILED"),
        "warning": sum(1 for e in evaluations if e.status == "WARNING"),
        "not_applicable": sum(1 for e in evaluations if e.status == "NOT_APPLICABLE"),
    }

    return ComplianceReport(
        source_knowledge_model=source_label,
        generated_at=utc_now_iso(),
        summary=summary,
        evaluations=evaluations,
    )


def evaluate_knowledge_model_file(knowledge_model_path: Path, domain_profile: str = "building") -> ComplianceReport:
    payload = json.loads(knowledge_model_path.read_text(encoding="utf-8"))

    return evaluate_knowledge_model(payload, source_label=str(knowledge_model_path), domain_profile=domain_profile)


def evaluate_knowledge_model_file_with_rules(
    knowledge_model_path: Path,
    rules_path: Path,
    domain_profile: str = "building",
) -> ComplianceReport:
    payload = json.loads(knowledge_model_path.read_text(encoding="utf-8"))
    rules = load_rules_from_file(rules_path, domain_profile=domain_profile)
    return evaluate_knowledge_model(payload, source_label=str(knowledge_model_path), rules=rules, domain_profile=domain_profile)


def _iter_rooms(knowledge_model: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for page in knowledge_model.get("building", {}).get("pages", []):
        page_id = page.get("id")
        for room in page.get("rooms", []):
            room_copy = dict(room)
            room_copy.setdefault("_page_id", page_id)
            yield room_copy


def _evaluate_min_corridor_width(
    rule: Any,
    rooms: Sequence[Dict[str, Any]],
    entities: Dict[str, Dict[str, Any]],
    corridor_terms: Sequence[str],
) -> List[RuleEvaluation]:
    required = float(rule.parameters.get("required_width", 1200.0))
    matched = [r for r in rooms if _is_corridor_like(r, corridor_terms)]
    if not matched:
        return [
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status="NOT_APPLICABLE",
                entity="*",
                page_id=None,
                evidence={"reason": "no corridor-like rooms found"},
                confidence=0.7,
                provenance={},
            )
        ]

    results: List[RuleEvaluation] = []
    for room in matched:
        measured = _room_width_proxy(room, entities)
        status = "PASSED" if measured >= required else "FAILED"
        conf = 0.8 if measured > 0 else 0.55
        results.append(
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status=status,
                entity=str(room.get("id") or ""),
                page_id=room.get("_page_id"),
                evidence={"measured": round(measured, 4), "required": required},
                confidence=conf,
                provenance=dict(room.get("provenance") or {}),
            )
        )
    return results


def _evaluate_door_width(
    rule: Any,
    rooms: Sequence[Dict[str, Any]],
    entities: Dict[str, Dict[str, Any]],
) -> List[RuleEvaluation]:
    required = float(rule.parameters.get("required_width", 900.0))
    doors = []
    for room in rooms:
        for door in _room_doors(room, entities):
            doors.append((room, door))

    if not doors:
        return [
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status="NOT_APPLICABLE",
                entity="*",
                page_id=None,
                evidence={"reason": "no doors available"},
                confidence=0.9,
                provenance={},
            )
        ]

    results: List[RuleEvaluation] = []
    for room, door in doors:
        measured = _number(door.get("width"))
        if measured is None:
            results.append(
                RuleEvaluation(
                    rule_id=rule.id,
                    rule_name=rule.name,
                    status="WARNING",
                    entity=str(door.get("id") or ""),
                    page_id=room.get("_page_id"),
                    evidence={"reason": "door width unavailable", "required": required},
                    confidence=0.45,
                    provenance=dict(door.get("provenance") or {}),
                )
            )
            continue

        status = "PASSED" if measured >= required else "FAILED"
        results.append(
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status=status,
                entity=str(door.get("id") or ""),
                page_id=room.get("_page_id"),
                evidence={"measured": round(measured, 4), "required": required},
                confidence=0.92,
                provenance=dict(door.get("provenance") or {}),
            )
        )
    return results


def _evaluate_emergency_exit_presence(
    rule: Any,
    rooms: Sequence[Dict[str, Any]],
    entities: Dict[str, Dict[str, Any]],
) -> List[RuleEvaluation]:
    min_exits = int(rule.parameters.get("minimum_exit_count", 1))
    keywords = [str(k).lower() for k in rule.parameters.get("required_room_keywords", [])]

    targets = [r for r in rooms if _room_matches_keywords(r, keywords)]
    if not targets:
        targets = list(rooms)

    results: List[RuleEvaluation] = []
    for room in targets:
        exit_count = len(_room_doors(room, entities))
        status = "PASSED" if exit_count >= min_exits else "FAILED"
        results.append(
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status=status,
                entity=str(room.get("id") or ""),
                page_id=room.get("_page_id"),
                evidence={"measured": exit_count, "required": min_exits},
                confidence=0.88,
                provenance=dict(room.get("provenance") or {}),
            )
        )
    return results


def _evaluate_accessibility_clearance(
    rule: Any,
    rooms: Sequence[Dict[str, Any]],
    entities: Dict[str, Dict[str, Any]],
) -> List[RuleEvaluation]:
    required = float(rule.parameters.get("required_clearance", 1500.0))
    results: List[RuleEvaluation] = []

    any_door = False
    for room in rooms:
        obstacles = _room_obstacles(room, entities)
        for door in _room_doors(room, entities):
            any_door = True
            clearance = _door_clearance_proxy(door, obstacles)
            if clearance is None:
                results.append(
                    RuleEvaluation(
                        rule_id=rule.id,
                        rule_name=rule.name,
                        status="WARNING",
                        entity=str(door.get("id") or ""),
                        page_id=room.get("_page_id"),
                        evidence={"reason": "insufficient spatial data", "required": required},
                        confidence=0.4,
                        provenance=dict(door.get("provenance") or {}),
                    )
                )
                continue

            status = "PASSED" if clearance >= required else "FAILED"
            results.append(
                RuleEvaluation(
                    rule_id=rule.id,
                    rule_name=rule.name,
                    status=status,
                    entity=str(door.get("id") or ""),
                    page_id=room.get("_page_id"),
                    evidence={"measured": round(clearance, 4), "required": required},
                    confidence=0.75,
                    provenance=dict(door.get("provenance") or {}),
                )
            )

    if not any_door:
        return [
            RuleEvaluation(
                rule_id=rule.id,
                rule_name=rule.name,
                status="NOT_APPLICABLE",
                entity="*",
                page_id=None,
                evidence={"reason": "no doors available"},
                confidence=0.9,
                provenance={},
            )
        ]
    return results


def _is_corridor_like(room: Dict[str, Any], corridor_terms: Sequence[str]) -> bool:
    text = f"{room.get('id', '')} {room.get('name', '')}".lower()
    if not corridor_terms:
        corridor_terms = ("corridor", "hall", "passage", "lobby")
    return any(token in text for token in corridor_terms)


def _room_matches_keywords(room: Dict[str, Any], keywords: Sequence[str]) -> bool:
    if not keywords:
        return True
    text = f"{room.get('id', '')} {room.get('name', '')}".lower()
    return any(k in text for k in keywords)


def _room_width_proxy(room: Dict[str, Any], entities: Dict[str, Dict[str, Any]]) -> float:
    pts: List[Tuple[float, float]] = []
    for wall in _room_walls(room, entities):
        for key in ("start", "end"):
            pt = wall.get(key)
            if isinstance(pt, list) and len(pt) >= 2:
                pts.append((float(pt[0]), float(pt[1])))

    if not pts:
        area = _number(room.get("area")) or 0.0
        return area**0.5 if area > 0 else 0.0

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    width = min(max(xs) - min(xs), max(ys) - min(ys))
    return float(max(width, 0.0))


def _door_clearance_proxy(door: Dict[str, Any], obstacles: Sequence[Dict[str, Any]]) -> float | None:
    door_pos = door.get("position")
    if not (isinstance(door_pos, list) and len(door_pos) >= 2):
        return None
    if not obstacles:
        return 99999.0

    dxy = (float(door_pos[0]), float(door_pos[1]))
    distances: List[float] = []
    for obs in obstacles:
        pos = obs.get("position")
        if isinstance(pos, list) and len(pos) >= 2:
            distances.append(math.hypot(dxy[0] - float(pos[0]), dxy[1] - float(pos[1])))

    if not distances:
        return None
    return min(distances)


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _load_entity_lookup(knowledge_model: Dict[str, Any], source_label: str) -> Dict[str, Dict[str, Any]]:
    entities: Dict[str, Dict[str, Any]] = {}
    registry_path = knowledge_model.get("building", {}).get("entity_registry")
    if not isinstance(registry_path, str) or not registry_path.strip():
        return entities

    ref = Path(registry_path)
    if not ref.is_absolute() and source_label:
        source_path = Path(source_label)
        if source_path.exists():
            ref = source_path.parent / ref

    if not ref.exists():
        return entities

    registry = EntityRegistryCache().load(ref)
    payload = registry.export_payload()
    for raw in payload.get("entities", []):
        if isinstance(raw, dict):
            entities[str(raw.get("entity_id", ""))] = raw
    return entities


def _room_walls(room: Dict[str, Any], entities: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    if isinstance(room.get("walls"), list):
        return [w for w in room["walls"] if isinstance(w, dict)]

    result: List[Dict[str, Any]] = []
    for wall_id in room.get("wall_ids", []):
        raw = entities.get(str(wall_id))
        if raw is None:
            continue
        geo = dict(raw.get("geometry") or {})
        result.append({
            "id": raw.get("entity_id"),
            "start": geo.get("start"),
            "end": geo.get("end"),
            "provenance": dict(raw.get("provenance") or {}),
        })
    return result


def _room_doors(room: Dict[str, Any], entities: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    if isinstance(room.get("doors"), list):
        return [d for d in room["doors"] if isinstance(d, dict)]

    result: List[Dict[str, Any]] = []
    for door_id in room.get("door_ids", []):
        raw = entities.get(str(door_id))
        if raw is None:
            continue
        geo = dict(raw.get("geometry") or {})
        result.append(
            {
                "id": raw.get("entity_id"),
                "width": _derive_width_from_geometry(geo),
                "position": _derive_position_from_geometry(geo),
                "provenance": dict(raw.get("provenance") or {}),
            }
        )
    return result


def _room_obstacles(room: Dict[str, Any], entities: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    if isinstance(room.get("annotations"), list):
        return [a for a in room["annotations"] if isinstance(a, dict)]

    result: List[Dict[str, Any]] = []
    for annotation_id in room.get("annotation_ids", []):
        raw = entities.get(str(annotation_id))
        if raw is None:
            continue
        props = dict(raw.get("properties") or {})
        annotation_type = str(props.get("semantic_type") or props.get("category") or "symbol").lower()
        if annotation_type not in {"furniture", "symbol"}:
            continue
        result.append(
            {
                "id": raw.get("entity_id"),
                "annotation_type": annotation_type,
                "position": _derive_position_from_geometry(dict(raw.get("geometry") or {})),
            }
        )
    return result


def _derive_position_from_geometry(geometry: Dict[str, Any]) -> List[float]:
    if isinstance(geometry.get("centroid"), list) and len(geometry["centroid"]) >= 2:
        return [float(geometry["centroid"][0]), float(geometry["centroid"][1])]
    for key in ("insert", "center", "position"):
        value = geometry.get(key)
        if isinstance(value, list) and len(value) >= 2:
            return [float(value[0]), float(value[1])]
    if isinstance(geometry.get("start"), list) and isinstance(geometry.get("end"), list):
        start = geometry["start"]
        end = geometry["end"]
        if len(start) >= 2 and len(end) >= 2:
            return [
                (float(start[0]) + float(end[0])) / 2.0,
                (float(start[1]) + float(end[1])) / 2.0,
            ]
    return []


def _derive_width_from_geometry(geometry: Dict[str, Any]) -> float | None:
    if isinstance(geometry.get("width"), (int, float)):
        return float(geometry["width"])
    if isinstance(geometry.get("radius"), (int, float)):
        return float(geometry["radius"]) * 2.0
    if isinstance(geometry.get("start"), list) and isinstance(geometry.get("end"), list):
        start = geometry["start"]
        end = geometry["end"]
        if len(start) >= 2 and len(end) >= 2:
            dx = float(end[0]) - float(start[0])
            dy = float(end[1]) - float(start[1])
            return (dx * dx + dy * dy) ** 0.5
    points = geometry.get("vertices") or geometry.get("points") or []
    valid = [p for p in points if isinstance(p, list) and len(p) >= 2]
    if len(valid) >= 2:
        min_x = min(float(p[0]) for p in valid)
        max_x = max(float(p[0]) for p in valid)
        min_y = min(float(p[1]) for p in valid)
        max_y = max(float(p[1]) for p in valid)
        return min(max_x - min_x, max_y - min_y)
    return None
