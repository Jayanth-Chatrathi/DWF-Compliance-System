"""Cohere embedding wrapper for RAG ingestion and query."""

from __future__ import annotations

import os
from typing import List

import cohere

MODEL = os.getenv("COHERE_EMBED_MODEL", "embed-v4.0")
_BATCH_SIZE = 96


class CohereEmbedder:
    def __init__(self) -> None:
        self._client = cohere.ClientV2(api_key=os.environ["COHERE_API_KEY"])

    def embed(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of document texts. Returns one vector per text."""
        if not texts:
            return []
        vectors: List[List[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            response = self._client.embed(
                texts=texts[start : start + _BATCH_SIZE],
                model=MODEL,
                input_type="search_document",
                embedding_types=["float"],
            )
            vectors.extend(response.embeddings.float)
        return vectors

    def embed_query(self, text: str) -> List[float]:
        """Embed a single query string."""
        response = self._client.embed(
            texts=[text],
            model=MODEL,
            input_type="search_query",
            embedding_types=["float"],
        )
        return response.embeddings.float[0]
