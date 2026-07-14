"""Cache helpers for entity registry loading."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from .registry import EntityRegistry


class EntityRegistryCache:
    def __init__(self) -> None:
        self._cache: Dict[str, EntityRegistry] = {}

    def load(self, path: Path) -> EntityRegistry:
        key = str(path.resolve())
        if key in self._cache:
            return self._cache[key]
        payload = json.loads(path.read_text(encoding="utf-8"))
        registry = EntityRegistry.from_payload(payload)
        self._cache[key] = registry
        return registry

    def clear(self) -> None:
        self._cache.clear()
