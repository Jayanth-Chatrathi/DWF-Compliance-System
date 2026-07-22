"""Hybrid (BM25 + vector) retriever against a job's Weaviate collection."""

from __future__ import annotations

from typing import Any, Dict, List

from weaviate.classes.query import Filter, MetadataQuery

from .embedder import OpenAIEmbedder
from .store import _COLLECTION_NAME, get_client


class HybridRetriever:
    def __init__(self, job_id: str, top_k: int = 8, alpha: float = 0.5) -> None:
        self.job_id = job_id
        self.top_k = top_k
        self.alpha = alpha  # 0 = pure BM25, 1 = pure vector
        self._embedder = OpenAIEmbedder()

    def retrieve(self, question: str) -> List[Dict[str, Any]]:
        query_vector = self._embedder.embed_query(question)

        with get_client() as client:
            if not client.collections.exists(_COLLECTION_NAME):
                return []

            # job_id filter is required here: the collection is shared across every job
            # (see rag/store.py), so without it results would mix in other jobs' chunks.
            results = client.collections.get(_COLLECTION_NAME).query.hybrid(
                query=question,
                vector=query_vector,
                alpha=self.alpha,
                limit=self.top_k,
                filters=Filter.by_property("job_id").equal(self.job_id),
                return_metadata=MetadataQuery(score=True),
                return_properties=[
                    "text", "chunk_type", "page_id",
                    "entity_id", "rule_id", "status",
                ],
            )

        return [
            {
                "text":       obj.properties.get("text", ""),
                "chunk_type": obj.properties.get("chunk_type", ""),
                "page_id":    obj.properties.get("page_id", ""),
                "entity_id":  obj.properties.get("entity_id", ""),
                "rule_id":    obj.properties.get("rule_id", ""),
                "status":     obj.properties.get("status", ""),
                "score":      obj.metadata.score if obj.metadata else 0.0,
            }
            for obj in results.objects
        ]
