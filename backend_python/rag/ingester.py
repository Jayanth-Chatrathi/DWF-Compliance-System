"""Orchestrates chunking → embedding → Weaviate ingestion for a completed job."""

from __future__ import annotations

from pathlib import Path

from .chunker import JobChunker
from .embedder import CohereEmbedder
from .store import WeaviateStore, get_client


class RAGIngester:
    def __init__(self, job_id: str, job_dir: Path) -> None:
        self.job_id = job_id
        self.job_dir = job_dir

    def ingest(self) -> int:
        """Chunk, embed, and store all artifacts. Returns number of chunks inserted."""
        chunks = JobChunker(self.job_id, self.job_dir).chunk()
        if not chunks:
            return 0

        texts = [c.text for c in chunks]
        vectors = CohereEmbedder().embed(texts)

        store = WeaviateStore(self.job_id)
        with get_client() as client:
            store.create_collection(client)
            store.delete_job_chunks(client)  # clear any prior ingestion for this job_id
            count = store.insert(client, chunks, vectors)

        return count
