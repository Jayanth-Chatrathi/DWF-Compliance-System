"""Shared domain vocabulary profiles for classification and compliance."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict


_DOMAIN_PROFILES: Dict[str, Dict[str, Any]] = {
    "building": {
        "room_label_terms": [
            "room",
            "office",
            "corridor",
            "lobby",
            "hall",
            "toilet",
            "bathroom",
            "kitchen",
            "store",
            "bedroom",
            "living",
            "dining",
            "garage",
            "stair",
            "lift",
            "shaft",
            "plant",
            "wc",
        ],
        "corridor_terms": ["corridor", "hall", "passage", "lobby"],
        "egress_keywords": ["corridor", "hall", "lobby", "assembly", "room"],
    },
    "industrial": {
        "room_label_terms": [
            "unit",
            "bay",
            "zone",
            "cell",
            "line",
            "reactor",
            "tank",
            "pump",
            "compressor",
            "boiler",
            "substation",
            "switchgear",
            "control",
            "workshop",
            "fabrication",
            "process",
        ],
        "corridor_terms": ["aisle", "service", "access", "egress", "bay"],
        "egress_keywords": ["aisle", "service", "egress", "access", "bay", "zone"],
    },
}


def resolve_domain_profile(domain_profile: str | None) -> Dict[str, Any]:
    profile = str(domain_profile or "building").strip().lower()
    payload = _DOMAIN_PROFILES.get(profile) or _DOMAIN_PROFILES["building"]
    return deepcopy(payload)
