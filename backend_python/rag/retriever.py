"""Hybrid (BM25 + vector) retriever against a job's Weaviate collection."""

from __future__ import annotations

from typing import Any, Dict, List

from weaviate.classes.query import Filter, MetadataQuery

from .embedder import OpenAIEmbedder
from .store import COLLECTION_NAME, get_client


_RETURN_PROPERTIES = ["text", "chunk_type", "page_id", "entity_id", "rule_id", "status"]

# Chunk types that summarize a whole project or a whole page (one per job / one per
# page - always small in number). Hybrid top-k ranking is dominated by however many
# individually-scored room/entity chunks a page has, so a lone project-summary chunk
# with the cross-page total can lose out even for clearly aggregate questions like
# "how many rooms in total". Always including these keeps aggregate answers correct
# regardless of how hybrid search ranks them.
#
# "compliance" and the certificate-derived types are included too, and for the same top-k-
# starvation reason rather than because they're summaries: a job has only ~8 compliance rule
# chunks and a couple dozen certificate/condition chunks total, so the cost of always sending
# them is small, but leaving them to compete in the top-k against however many room/unit/label
# chunks a page has meant a general rule (e.g. R-PLOT-USE, "residential permitted") could win a
# slot while the specific carve-out that narrows it (R-PLOT-MEZZ-USE, "...except the mezzanine")
# lost out - answering the general case as if it were the whole truth.
_ALWAYS_INCLUDE_CHUNK_TYPES = (
    "project", "page", "spatial_summary", "compliance_summary", "design_summary",
    "compliance", "certificate_plot", "certificate_rule", "certificate_condition",
    "certificate_conditions_summary",
)


class HybridRetriever:
    def __init__(self, job_id: str, top_k: int = 8, alpha: float = 0.5) -> None:
        self.job_id = job_id
        self.top_k = top_k
        self.alpha = alpha  # 0 = pure BM25, 1 = pure vector
        self._embedder = OpenAIEmbedder()

    def retrieve(self, question: str) -> List[Dict[str, Any]]:
        query_vector = self._embedder.embed_query(question)

        with get_client() as client:
            if not client.collections.exists(COLLECTION_NAME):
                return []

            collection = client.collections.get(COLLECTION_NAME)

            # job_id filter is required here: the collection is shared across every job
            # (see rag/store.py), so without it results would mix in other jobs' chunks.
            results = collection.query.hybrid(
                query=question,
                vector=query_vector,
                alpha=self.alpha,
                limit=self.top_k,
                filters=Filter.by_property("job_id").equal(self.job_id),
                return_metadata=MetadataQuery(score=True),
                return_properties=_RETURN_PROPERTIES,
            )

            summary_results = collection.query.fetch_objects(
                filters=(
                    Filter.by_property("job_id").equal(self.job_id)
                    & Filter.by_property("chunk_type").contains_any(list(_ALWAYS_INCLUDE_CHUNK_TYPES))
                ),
                return_properties=_RETURN_PROPERTIES,
            )

        seen_text = set()
        chunks: List[Dict[str, Any]] = []
        for obj in [*summary_results.objects, *results.objects]:
            text = obj.properties.get("text", "")
            if text in seen_text:
                continue
            seen_text.add(text)
            chunks.append({
                "text":       text,
                "chunk_type": obj.properties.get("chunk_type", ""),
                "page_id":    obj.properties.get("page_id", ""),
                "entity_id":  obj.properties.get("entity_id", ""),
                "rule_id":    obj.properties.get("rule_id", ""),
                "status":     obj.properties.get("status", ""),
                "score":      obj.metadata.score if obj.metadata else 0.0,
            })
        return chunks
