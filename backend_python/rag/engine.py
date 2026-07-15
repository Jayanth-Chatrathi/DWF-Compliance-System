"""Public surface for querying a job's RAG index."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from .generator import MODEL, generate
from .retriever import HybridRetriever


class RAGEngine:
    def __init__(self, job_id: str, job_dir: Path) -> None:
        self.job_id = job_id
        self.job_dir = job_dir
        self._retriever = HybridRetriever(job_id)

    def query(
        self,
        question: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        chunks = self._retriever.retrieve(question)
        answer = generate(question, chunks, history)
        sources = [
            {
                "chunk_type":   c["chunk_type"],
                "entity_id":    c["entity_id"] or None,
                "page_id":      c["page_id"] or None,
                "rule_id":      c["rule_id"] or None,
                "text_snippet": c["text"][:200],
                "score":        round(float(c.get("score") or 0), 4),
            }
            for c in chunks
        ]
        return {"answer": answer, "sources": sources, "model": MODEL}
