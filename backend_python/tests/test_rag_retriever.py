"""Tests for rag/retriever.py -- the always-include guarantee.

Some questions cannot be answered from a ranked sample of chunks. "Does the permit prohibit
X?" is answered by the certificate chunk *not* mentioning X; "how many rooms in total" is in
one project-summary chunk that a page's worth of individually-scored room chunks will outrank.
Those chunk types are therefore fetched unconditionally rather than left to hybrid search -- so
the fetch that collects them has to actually collect all of them.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from rag.retriever import (
    _ALWAYS_INCLUDE_ENUMERATED_TYPES,
    _ALWAYS_INCLUDE_SINGLETON_TYPES,
    _ENUMERATED_FETCH_LIMIT,
    HybridRetriever,
)


def _obj(text: str, chunk_type: str):
    return SimpleNamespace(
        properties={"text": text, "chunk_type": chunk_type, "page_id": "", "entity_id": "",
                    "rule_id": "", "status": ""},
        metadata=SimpleNamespace(score=0.5),
    )


class _FakeCollection:
    """Records the calls the retriever makes and replays canned objects."""

    def __init__(self, fetch_batches):
        self._fetch_batches = list(fetch_batches)
        self.fetch_calls = []
        self.query = SimpleNamespace(hybrid=self._hybrid, fetch_objects=self._fetch_objects)

    def _hybrid(self, **kwargs):
        self.hybrid_kwargs = kwargs
        return SimpleNamespace(objects=[_obj("a ranked room chunk", "room")])

    def _fetch_objects(self, **kwargs):
        self.fetch_calls.append(kwargs)
        batch = self._fetch_batches.pop(0) if self._fetch_batches else []
        return SimpleNamespace(objects=batch)


class _FakeClient:
    def __init__(self, collection):
        self._collection = collection
        self.collections = SimpleNamespace(exists=lambda name: True, get=lambda name: collection)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _retrieve(collection):
    with mock.patch("rag.retriever.get_client", return_value=_FakeClient(collection)), \
         mock.patch("rag.retriever.CohereEmbedder") as embedder:
        embedder.return_value.embed_query.return_value = [0.0, 0.1]
        return HybridRetriever("job1").retrieve("how many rooms?")


class TestAlwaysIncludeFetch(unittest.TestCase):
    def test_fixed_size_and_growing_types_are_fetched_separately(self) -> None:
        """A drawing with many pages could otherwise fill the server's default page
        size with `page` chunks and push compliance_summary/design_summary out of the
        set that exists precisely to guarantee them."""
        collection = _FakeCollection([[], []])
        _retrieve(collection)

        self.assertEqual(len(collection.fetch_calls), 2)

    def test_every_always_included_fetch_is_bounded(self) -> None:
        """fetch_objects with no limit silently takes Weaviate's server default."""
        collection = _FakeCollection([[], []])
        _retrieve(collection)

        for call in collection.fetch_calls:
            self.assertIn("limit", call)
            self.assertGreater(call["limit"], 0)

    def test_singleton_fetch_covers_every_singleton_type(self) -> None:
        collection = _FakeCollection([[], []])
        _retrieve(collection)

        self.assertGreaterEqual(collection.fetch_calls[0]["limit"], len(_ALWAYS_INCLUDE_SINGLETON_TYPES))

    def test_enumerated_fetch_is_capped(self) -> None:
        collection = _FakeCollection([[], []])
        _retrieve(collection)

        self.assertEqual(collection.fetch_calls[1]["limit"], _ENUMERATED_FETCH_LIMIT)

    def test_unit_chunks_are_always_included(self) -> None:
        """Per-unit labelled areas are the only per-unit figures anywhere; leaving them
        to hybrid ranking made "what is SHOP-02's area" depend on question wording."""
        self.assertIn("unit", _ALWAYS_INCLUDE_ENUMERATED_TYPES)

    def test_summaries_reach_the_caller_alongside_ranked_hits(self) -> None:
        collection = _FakeCollection([
            [_obj("compliance summary text", "compliance_summary")],
            [_obj("unit SHOP-01 text", "unit")],
        ])
        chunks = _retrieve(collection)

        types = [c["chunk_type"] for c in chunks]
        self.assertIn("compliance_summary", types)
        self.assertIn("unit", types)
        self.assertIn("room", types)

    def test_duplicate_text_is_returned_once(self) -> None:
        """A chunk can be both always-included and hybrid-ranked."""
        collection = _FakeCollection([[_obj("a ranked room chunk", "room")], []])
        chunks = _retrieve(collection)

        self.assertEqual(len(chunks), 1)

    def test_results_are_scoped_to_the_job(self) -> None:
        collection = _FakeCollection([[], []])
        _retrieve(collection)

        # The collection is shared across every job (see rag/store.py).
        self.assertIn("filters", collection.hybrid_kwargs)
        for call in collection.fetch_calls:
            self.assertIn("filters", call)

    def test_missing_collection_returns_nothing(self) -> None:
        collection = _FakeCollection([[], []])
        client = _FakeClient(collection)
        client.collections = SimpleNamespace(exists=lambda name: False, get=lambda name: collection)
        with mock.patch("rag.retriever.get_client", return_value=client), \
             mock.patch("rag.retriever.CohereEmbedder") as embedder:
            embedder.return_value.embed_query.return_value = [0.0]
            self.assertEqual(HybridRetriever("job1").retrieve("q"), [])


if __name__ == "__main__":
    unittest.main()
