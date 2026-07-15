"""Central entity registry for Phase 16."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, List

from .models import EntityRecord

LOGGER = logging.getLogger(__name__)


class EntityRegistry:
    def __init__(self) -> None:
        self._entities: Dict[str, EntityRecord] = {}
        self._layer_index: Dict[str, set[str]] = {}
        self._page_index: Dict[str, set[str]] = {}
        self._type_index: Dict[str, set[str]] = {}
        self._id_alias: Dict[str, str] = {}

    def register(self, entity: Dict[str, Any]) -> str:
        page = str(entity.get("page_id") or entity.get("source", {}).get("source_page") or "")
        original_id = str(entity.get("id") or entity.get("entity_id") or "")
        entity_type = str(entity.get("primitive_type") or entity.get("type") or "UNKNOWN")
        source = dict(entity.get("source") or {})
        layer = str(source.get("original_layer") or entity.get("layer") or "") or None
        dxf_handle = source.get("dxf_handle") or source.get("handle")
        entity_id = self._build_entity_id(
            original_id=original_id,
            page=page,
            entity_type=entity_type,
            dxf_handle=str(dxf_handle or ""),
        )
        entity_id = self._disambiguate_id_if_colliding(entity_id, original_id)

        record = EntityRecord(
            entity_id=entity_id,
            original_id=original_id,
            entity_type=entity_type,
            geometry=dict(entity.get("geometry") or {}),
            properties=dict(entity.get("properties") or {}),
            layer=layer,
            page=page or None,
            dxf_handle=str(dxf_handle) if dxf_handle is not None else None,
            provenance={
                "source_page": source.get("source_page") or page,
                "original_layer": source.get("original_layer") or layer,
                "original_entity_type": source.get("original_entity_type") or entity_type,
                "dxf_handle": dxf_handle,
            },
        )
        self._entities[entity_id] = record
        self._id_alias[original_id] = entity_id
        if page:
            self._id_alias[f"{page}:{original_id}"] = entity_id
        self._index(record)
        return entity_id

    def get(self, entity_id: str) -> Dict[str, Any] | None:
        resolved = self.resolve_entity_id(entity_id)
        if not resolved:
            return None
        record = self._entities.get(resolved)
        return record.to_dict() if record else None

    def update(self, entity: Dict[str, Any]) -> bool:
        entity_id = self.resolve_entity_id(str(entity.get("entity_id") or entity.get("id") or ""))
        if not entity_id:
            return False
        current = self._entities.get(entity_id)
        if current is None:
            return False

        self._deindex(current)
        merged = current.to_dict()
        merged.update({k: v for k, v in entity.items() if k in merged and v is not None})
        updated = EntityRecord(**merged)
        self._entities[entity_id] = updated
        self._index(updated)
        return True

    def delete(self, entity_id: str) -> bool:
        resolved = self.resolve_entity_id(entity_id)
        if not resolved:
            return False
        record = self._entities.pop(resolved, None)
        if record is None:
            return False
        self._deindex(record)
        return True

    def lookup_by_layer(self, layer: str) -> List[Dict[str, Any]]:
        ids = sorted(self._layer_index.get(str(layer).lower(), set()))
        return [self._entities[i].to_dict() for i in ids if i in self._entities]

    def lookup_by_page(self, page: str) -> List[Dict[str, Any]]:
        ids = sorted(self._page_index.get(str(page).lower(), set()))
        return [self._entities[i].to_dict() for i in ids if i in self._entities]

    def lookup_by_type(self, entity_type: str) -> List[Dict[str, Any]]:
        ids = sorted(self._type_index.get(str(entity_type).upper(), set()))
        return [self._entities[i].to_dict() for i in ids if i in self._entities]

    def resolve_entity_id(self, entity_or_alias: str) -> str | None:
        key = str(entity_or_alias or "")
        if key in self._entities:
            return key
        return self._id_alias.get(key)

    def export_payload(self) -> Dict[str, Any]:
        return {
            "entity_count": len(self._entities),
            "entities": [self._entities[eid].to_dict() for eid in sorted(self._entities)],
        }

    def write_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export_payload(), indent=2), encoding="utf-8")

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "EntityRegistry":
        registry = cls()
        for raw in payload.get("entities", []):
            if not isinstance(raw, dict):
                continue
            try:
                record = EntityRecord(**raw)
            except TypeError:
                continue
            registry._entities[record.entity_id] = record
            if record.original_id:
                registry._id_alias[record.original_id] = record.entity_id
                if record.page:
                    registry._id_alias[f"{record.page}:{record.original_id}"] = record.entity_id
            registry._index(record)
        return registry

    def _build_entity_id(self, original_id: str, page: str, entity_type: str, dxf_handle: str) -> str:
        seed = "|".join([original_id, page, entity_type, dxf_handle])
        return f"ent_{uuid.uuid5(uuid.NAMESPACE_URL, seed).hex}"

    def _disambiguate_id_if_colliding(self, entity_id: str, original_id: str) -> str:
        """Guard against silent data loss when two distinct entities hash to the
        same deterministic ID - most commonly when both are missing a real
        dxf_handle, so the ID seed collapses to the same original_id|page|type|
        string. Detects a genuine collision (same computed ID, different source
        original_id) and appends a stable suffix so both entities are kept
        instead of the second silently overwriting the first in self._entities.
        A repeat register() call for the SAME original_id (identical seed) is
        not a collision - it returns the original id unchanged.
        """
        existing = self._entities.get(entity_id)
        if existing is None or existing.original_id == original_id:
            return entity_id

        LOGGER.warning(
            "Entity ID collision detected for %s (existing original_id=%r, new original_id=%r); "
            "this usually means both entities are missing a distinguishing dxf_handle. "
            "Disambiguating with a suffix to avoid silently overwriting the existing entity.",
            entity_id,
            existing.original_id,
            original_id,
        )
        suffix = 1
        candidate = f"{entity_id}_dup{suffix}"
        while candidate in self._entities:
            suffix += 1
            candidate = f"{entity_id}_dup{suffix}"
        return candidate

    def _index(self, record: EntityRecord) -> None:
        if record.layer:
            key = record.layer.lower()
            self._layer_index.setdefault(key, set()).add(record.entity_id)
        if record.page:
            key = record.page.lower()
            self._page_index.setdefault(key, set()).add(record.entity_id)
        type_key = record.entity_type.upper()
        self._type_index.setdefault(type_key, set()).add(record.entity_id)

    def _deindex(self, record: EntityRecord) -> None:
        if record.layer:
            key = record.layer.lower()
            if key in self._layer_index:
                self._layer_index[key].discard(record.entity_id)
        if record.page:
            key = record.page.lower()
            if key in self._page_index:
                self._page_index[key].discard(record.entity_id)
        type_key = record.entity_type.upper()
        if type_key in self._type_index:
            self._type_index[type_key].discard(record.entity_id)
