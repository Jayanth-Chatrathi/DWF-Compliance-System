"""Weaviate Cloud vector store — one collection per job."""

from __future__ import annotations

import os
from typing import List

import weaviate
from weaviate.auth import AuthApiKey
from weaviate.classes.config import Configure, DataType, Property

from .chunker import Chunk


def _collection_name(job_id: str) -> str:
    # Weaviate requires PascalCase (must start with uppercase letter)
    return f"Dwf{job_id}"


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
        self._name = _collection_name(job_id)

    def create_collection(self, client: weaviate.WeaviateClient) -> None:
        """Create collection, wiping any existing one for this job first."""
        if client.collections.exists(self._name):
            client.collections.delete(self._name)
        client.collections.create(
            name=self._name,
            vectorizer_config=Configure.Vectorizer.none(),
            properties=self._PROPERTIES,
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
        agg = client.collections.get(self._name).aggregate.over_all(total_count=True)
        return agg.total_count or 0

    def delete_collection(self, client: weaviate.WeaviateClient) -> None:
        if client.collections.exists(self._name):
            client.collections.delete(self._name)
