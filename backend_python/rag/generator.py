"""OpenAI-powered answer generation from retrieved chunks."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from openai import OpenAI

MODEL = "gpt-4o-mini"

_SYSTEM = (
    "You are a CAD design assistant specialising in architectural building plans. "
    "You answer questions based on extracted DXF data from DWF files. "
    "All measurements are in millimetres unless stated otherwise. "
    "Reference specific room IDs, page IDs, or entity IDs when they are relevant. "
    "If the provided context does not contain enough information to answer confidently, "
    "say so clearly rather than guessing.\n\n"
    "Context chunks are tagged with their type in brackets, e.g. [room], [project]. "
    "[project], [page], [spatial_summary], and [compliance_summary] chunks contain "
    "pre-computed totals for the entire project (e.g. total room count, total door/window "
    "count, compliance pass/fail counts). [room], [compliance], [layer_summary], and "
    "[text_labels] chunks describe individual entities and are NOT an exhaustive list - "
    "only a small sample was retrieved for this question, ranked by relevance to it. "
    "When asked for a total or count across the whole project, always quote the number "
    "already stated in the matching summary chunk. Never re-derive a project-wide total "
    "by counting or summing the individual entity chunks in context - they are a partial "
    "sample and summing them will undercount."
)


def generate(
    question: str,
    retrieved_chunks: List[Dict[str, Any]],
    history: Optional[List[Dict[str, str]]] = None,
) -> str:
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    context = "\n\n".join(
        f"[{c['chunk_type']}] {c['text']}" for c in retrieved_chunks
    )
    user_content = f"Context from the building design:\n\n{context}\n\nQuestion: {question}"

    messages: List[Dict[str, Any]] = [{"role": "system", "content": _SYSTEM}]
    for turn in (history or []):
        if turn.get("role") in ("user", "assistant"):
            messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": user_content})

    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        max_tokens=2048,
    )
    return response.choices[0].message.content or ""
