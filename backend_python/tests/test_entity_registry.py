"""Tests for Phase 16 central entity registry."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from entity_store.cache import EntityRegistryCache
from entity_store.registry import EntityRegistry


class TestEntityRegistry(unittest.TestCase):
    def _entity(self, entity_id: str, page: str, layer: str, ptype: str = "LINE"):
        return {
            "id": entity_id,
            "page_id": page,
            "primitive_type": ptype,
            "geometry": {"start": [0, 0], "end": [10, 0]},
            "properties": {"semantic_type": "wall"},
            "source": {
                "dxf_handle": f"H-{entity_id}",
                "original_layer": layer,
                "original_entity_type": ptype,
                "source_page": page,
            },
        }

    def test_register_and_lookup(self) -> None:
        registry = EntityRegistry()
        a = registry.register(self._entity("wall1", "page_001", "A-WALL"))
        b = registry.register(self._entity("door1", "page_001", "A-DOOR", ptype="POINT"))

        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("ent_"))

        by_layer = registry.lookup_by_layer("A-WALL")
        self.assertEqual(len(by_layer), 1)
        self.assertEqual(by_layer[0]["original_id"], "wall1")

        by_page = registry.lookup_by_page("page_001")
        self.assertEqual(len(by_page), 2)

        by_type = registry.lookup_by_type("POINT")
        self.assertEqual(len(by_type), 1)
        self.assertEqual(by_type[0]["original_id"], "door1")

    def test_update_delete_and_cache_load(self) -> None:
        registry = EntityRegistry()
        ent = registry.register(self._entity("wall9", "page_010", "A-WALL"))

        updated = registry.update({"entity_id": ent, "layer": "A-WALL-NEW"})
        self.assertTrue(updated)
        self.assertEqual(registry.get(ent)["layer"], "A-WALL-NEW")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "entity_registry.json"
            registry.write_json(path)

            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["entity_count"], 1)

            loaded = EntityRegistryCache().load(path)
            self.assertIsNotNone(loaded.get(ent))

        deleted = registry.delete(ent)
        self.assertTrue(deleted)
        self.assertIsNone(registry.get(ent))


if __name__ == "__main__":
    unittest.main()
