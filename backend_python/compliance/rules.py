"""Rule framework and default rule set for Phase 19."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

from domain_profiles import resolve_domain_profile

from .models import RuleDefinition


RULE_MIN_CORRIDOR_WIDTH = RuleDefinition(
    id="R-CORRIDOR-MIN-WIDTH",
    name="Minimum corridor width",
    description="Corridor rooms must satisfy minimum clear width.",
    parameters={"required_width": 1200.0},
)

RULE_MIN_DOOR_WIDTH = RuleDefinition(
    id="R-DOOR-MIN-WIDTH",
    name="Door width requirement",
    description="Door openings must satisfy minimum width.",
    parameters={"required_width": 900.0},
)

RULE_EMERGENCY_EXIT = RuleDefinition(
    id="R-EMERGENCY-EXIT-PRESENCE",
    name="Emergency exit presence",
    description="Required occupancy rooms should include at least one exit door.",
    parameters={
        "required_room_keywords": ["corridor", "hall", "lobby", "assembly", "room"],
        "minimum_exit_count": 1,
    },
)

RULE_ACCESSIBILITY_CLEARANCE = RuleDefinition(
    id="R-ACCESSIBILITY-CLEARANCE",
    name="Accessibility clearance",
    description="Space around doors should meet minimum clearance.",
    parameters={"required_clearance": 1500.0},
)


_THRESHOLD_TO_RULE_MAP = {
    "corridor_min_width": ("R-CORRIDOR-MIN-WIDTH", "required_width"),
    "door_min_width": ("R-DOOR-MIN-WIDTH", "required_width"),
    "accessibility_clearance": ("R-ACCESSIBILITY-CLEARANCE", "required_clearance"),
    "minimum_exit_count": ("R-EMERGENCY-EXIT-PRESENCE", "minimum_exit_count"),
    "required_room_keywords": ("R-EMERGENCY-EXIT-PRESENCE", "required_room_keywords"),
}


def get_default_rules(domain_profile: str = "building") -> List[RuleDefinition]:
    profile = resolve_domain_profile(domain_profile)
    emergency_keywords = list(profile.get("egress_keywords") or ["corridor", "hall", "lobby", "assembly", "room"])

    rules = [
        deepcopy(RULE_MIN_CORRIDOR_WIDTH),
        deepcopy(RULE_MIN_DOOR_WIDTH),
        deepcopy(RULE_EMERGENCY_EXIT),
        deepcopy(RULE_ACCESSIBILITY_CLEARANCE),
    ]
    for rule in rules:
        if rule.id == "R-EMERGENCY-EXIT-PRESENCE":
            params = dict(rule.parameters)
            params["required_room_keywords"] = emergency_keywords
            rule.parameters = params
    return rules


def load_rules_from_file(path: Path, domain_profile: str = "building") -> List[RuleDefinition]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return load_rules_from_payload(payload, domain_profile=domain_profile)


def load_rules_from_payload(payload: Dict[str, Any], domain_profile: str = "building") -> List[RuleDefinition]:
    base = get_default_rules(domain_profile=domain_profile)

    # Format A: {"rules": [{"id": ..., "name": ..., "description": ..., "parameters": {...}}]}
    rule_entries = payload.get("rules")
    if isinstance(rule_entries, list):
        return _apply_rule_entries(base, rule_entries)

    # Format B: {"thresholds": {"door_min_width": 900, ...}}
    thresholds = payload.get("thresholds")
    if isinstance(thresholds, dict):
        return _apply_thresholds(base, thresholds)

    return base


def _apply_rule_entries(base_rules: Sequence[RuleDefinition], entries: Iterable[Dict[str, Any]]) -> List[RuleDefinition]:
    by_id: Dict[str, RuleDefinition] = {rule.id: deepcopy(rule) for rule in base_rules}

    for raw in entries:
        if not isinstance(raw, dict):
            continue
        rule_id = str(raw.get("id") or "").strip()
        if not rule_id:
            continue

        existing = by_id.get(rule_id)
        if existing is None:
            by_id[rule_id] = RuleDefinition(
                id=rule_id,
                name=str(raw.get("name") or rule_id),
                description=str(raw.get("description") or "External rule"),
                parameters=dict(raw.get("parameters") or {}),
            )
            continue

        if isinstance(raw.get("name"), str) and raw.get("name"):
            existing.name = str(raw["name"])
        if isinstance(raw.get("description"), str) and raw.get("description"):
            existing.description = str(raw["description"])

        incoming_params = raw.get("parameters")
        if isinstance(incoming_params, dict):
            merged = dict(existing.parameters)
            merged.update(incoming_params)
            existing.parameters = merged

    return sorted(by_id.values(), key=lambda r: r.id)


def _apply_thresholds(base_rules: Sequence[RuleDefinition], thresholds: Dict[str, Any]) -> List[RuleDefinition]:
    by_id: Dict[str, RuleDefinition] = {rule.id: deepcopy(rule) for rule in base_rules}

    for threshold_key, raw_value in thresholds.items():
        mapping = _THRESHOLD_TO_RULE_MAP.get(str(threshold_key))
        if mapping is None:
            continue
        rule_id, parameter_key = mapping
        rule = by_id.get(rule_id)
        if rule is None:
            continue

        params = dict(rule.parameters)
        params[parameter_key] = raw_value
        rule.parameters = params

    return sorted(by_id.values(), key=lambda r: r.id)
