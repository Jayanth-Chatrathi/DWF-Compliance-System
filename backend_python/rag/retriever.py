"""Hybrid (BM25 + vector) retriever against a job's Weaviate collection."""

from __future__ import annotations

from typing import Any, Dict, List

from weaviate.classes.query import Filter, MetadataQuery

from .embedder import CohereEmbedder
from .store import COLLECTION_NAME, get_client


_RETURN_PROPERTIES = ["text", "chunk_type", "page_id", "entity_id", "rule_id", "status"]

# Chunk types that summarize a whole project or a whole page (one per job / one per
# page - always small in number). Hybrid top-k ranking is dominated by however many
# individually-scored room/entity chunks a page has, so a lone project-summary chunk
# with the cross-page total can lose out even for clearly aggregate questions like
# "how many rooms in total". Always including these keeps aggregate answers correct
# regardless of how hybrid search ranks them.
# Exactly one chunk of each of these per job, so the whole group is a handful of chunks and
# fetching all of them is always affordable.
_ALWAYS_INCLUDE_SINGLETON_TYPES = (
    "project", "spatial_summary", "compliance_summary", "design_summary",
    # The planning certificate. One per job, and the only chunk that can answer "does the permit
    # require/prohibit X?" - including when the answer is that it says nothing on the subject,
    # which is not a question hybrid search can rank a chunk for.
    "rules_summary",
    # One per job, and it governs how every other number in context should be read - a length is
    # meaningless without it. Cheap to always carry and wrong to leave to ranking.
    "units_summary",
)

# Included for the same reason, but there is one chunk *per page / per document / per unit*, so
# how many exist grows with the drawing. They are fetched separately and capped: sharing one
# unbounded fetch with the singletons meant a many-page drawing could fill the server's default
# page size with `page` chunks and silently push `compliance_summary` / `design_summary` out of
# the very set that exists to guarantee them.
_ALWAYS_INCLUDE_ENUMERATED_TYPES = (
    "page",
    # The drawing's complete label inventory (one per document, ~4 KB): "does this building have
    # a swimming pool?" is answered by the inventory *not* containing one, and no ranking over a
    # sample of labels can establish that.
    "text_labels",
    # Per-unit labelled areas. Short (one line each) and the only per-unit figures anywhere, so
    # leaving them to hybrid ranking meant "what is SHOP-02's area" depended on the wording of
    # the question rather than on the data being present.
    "unit",
)

_ALWAYS_INCLUDE_CHUNK_TYPES = _ALWAYS_INCLUDE_SINGLETON_TYPES + _ALWAYS_INCLUDE_ENUMERATED_TYPES

# Generous enough for a large multi-page set with a full unit schedule, bounded so a pathological
# drawing cannot flood the generator's context.
_ENUMERATED_FETCH_LIMIT = 80


class HybridRetriever:
    def __init__(self, job_id: str, top_k: int = 8, alpha: float = 0.5) -> None:
        self.job_id = job_id
        self.top_k = top_k
        self.alpha = alpha  # 0 = pure BM25, 1 = pure vector
        self._embedder = CohereEmbedder()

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

            job_filter = Filter.by_property("job_id").equal(self.job_id)
            # Two fetches, not one: an unlimited fetch_objects silently takes Weaviate's server
            # default page size, so the guarantee these types are meant to provide only held for
            # as many chunks as that default happened to allow. Fetching the fixed-size group on
            # its own is what actually guarantees it.
            summary_results = collection.query.fetch_objects(
                filters=(
                    job_filter
                    & Filter.by_property("chunk_type").contains_any(list(_ALWAYS_INCLUDE_SINGLETON_TYPES))
                ),
                limit=len(_ALWAYS_INCLUDE_SINGLETON_TYPES),
                return_properties=_RETURN_PROPERTIES,
            )
            enumerated_results = collection.query.fetch_objects(
                filters=(
                    job_filter
                    & Filter.by_property("chunk_type").contains_any(list(_ALWAYS_INCLUDE_ENUMERATED_TYPES))
                ),
                limit=_ENUMERATED_FETCH_LIMIT,
                return_properties=_RETURN_PROPERTIES,
            )

        seen_text = set()
        chunks: List[Dict[str, Any]] = []
        for obj in [*summary_results.objects, *enumerated_results.objects, *results.objects]:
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
