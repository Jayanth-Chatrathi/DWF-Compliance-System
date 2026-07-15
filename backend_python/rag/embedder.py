"""OpenAI embedding wrapper for RAG ingestion and query."""

from __future__ import annotations

import os
from typing import List

from openai import OpenAI

MODEL = "text-embedding-3-small"


class OpenAIEmbedder:
    def __init__(self) -> None:
        self._client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    def embed(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of document texts. Returns one vector per text."""
        if not texts:
            return []
        response = self._client.embeddings.create(input=texts, model=MODEL)
        return [item.embedding for item in response.data]

    def embed_query(self, text: str) -> List[float]:
        """Embed a single query string."""
        response = self._client.embeddings.create(input=[text], model=MODEL)
        return response.data[0].embedding
