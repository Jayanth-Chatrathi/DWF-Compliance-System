"""Weaviate Cloud vector store — one shared collection across all jobs, scoped by job_id.

Was one collection per job (`Dwf{job_id}`), which works on a plan with no collection-count
cap but hits a hard wall on Weaviate Cloud's free tier (limit: 1 collection per instance) -
every job after the first failed ingestion permanently blocked every job after it with a 429
USAGE_LIMIT_EXCEEDED, since nothing ever freed the slot. One shared collection, with `job_id`
already a stored property, sidesteps the limit entirely: create-if-missing instead of
delete-and-recreate, and every read/write is scoped with a job_id filter.
"""

from __future__ import annotations

import os
from typing import List

import weaviate
from weaviate.auth import AuthApiKey
from weaviate.classes.config import Configure, DataType, Property
from weaviate.classes.query import Filter

from .chunker import Chunk

_COLLECTION_NAME = "DwfChunks"


def get_client() -> weaviate.WeaviateClient:
    return weaviate.connect_to_weaviate_cloud(
        cluster_url=os.environ["WEAVIATE_URL"],
        auth_credentials=AuthApiKey(os.environ["WEAVIATE_API_KEY"]),
    )


class WeaviateStore:
    _PROPERTIES = [
        Property(name="text",       data_type=DataType.TEXT),
        Property(name="chunk_type", data_type=DataType.TEXT),
        Property(name="job_id",     data_type=DataType.TEXT),
        Property(name="page_id",    data_type=DataType.TEXT),
        Property(name="entity_id",  data_type=DataType.TEXT),
        Property(name="rule_id",    data_type=DataType.TEXT),
        Property(name="status",     data_type=DataType.TEXT),
    ]

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._name = _COLLECTION_NAME

    def create_collection(self, client: weaviate.WeaviateClient) -> None:
        """Ensure the shared collection exists, then clear this job's prior chunks
        (for idempotent re-ingestion) without touching any other job's data."""
        if not client.collections.exists(self._name):
            client.collections.create(
                name=self._name,
                vectorizer_config=Configure.Vectorizer.none(),
                properties=self._PROPERTIES,
            )
        client.collections.get(self._name).data.delete_many(
            where=Filter.by_property("job_id").equal(self.job_id)
        )

    def insert(
        self,
        client: weaviate.WeaviateClient,
        chunks: List[Chunk],
        vectors: List[List[float]],
    ) -> int:
        collection = client.collections.get(self._name)
        with collection.batch.dynamic() as batch:
            for chunk, vector in zip(chunks, vectors):
                props = {"text": chunk.text, "job_id": self.job_id}
                for k, v in chunk.metadata.items():
                    if k != "job_id":
                        props[k] = v if v is not None else ""
                batch.add_object(properties=props, vector=vector)
        return len(chunks)

    def count(self, client: weaviate.WeaviateClient) -> int:
        if not client.collections.exists(self._name):
            return 0
        agg = client.collections.get(self._name).aggregate.over_all(
            total_count=True,
            filters=Filter.by_property("job_id").equal(self.job_id),
        )
        return agg.total_count or 0

    def delete_collection(self, client: weaviate.WeaviateClient) -> None:
        """Delete this job's chunks only - the shared collection itself is never dropped."""
        if client.collections.exists(self._name):
            client.collections.get(self._name).data.delete_many(
                where=Filter.by_property("job_id").equal(self.job_id)
            )
