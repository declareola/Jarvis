"""Semantic memory recall: embed Sir's memories + the query, rank by cosine.

Personal-scale by design: memories number in the hundreds, so each recall
embeds the current (non-expired) memory set in one batch request and ranks
locally. No vector database, no extra service to keep alive for 100 years —
FTS5 keyword search in db.py remains the always-available fallback, and
core_prompt merges both when embeddings are reachable (Ollama with a pulled
embedding model such as nomic-embed-text, or the configured gateway).
"""

from __future__ import annotations

import math
from typing import Any

import db


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def search_memories_semantic(query: str, limit: int = 4, min_score: float = 0.35) -> list[dict[str, Any]]:
    """Return the most semantically similar memories. Raises on provider failure."""
    from llm import embed_texts  # late import so tests can stub llm.embed_texts

    memories = db.list_memories()
    if not memories or not (query or "").strip():
        return []
    texts = [memory["content"] for memory in memories]
    vectors = embed_texts([query, *texts])
    query_vector, memory_vectors = vectors[0], vectors[1:]
    scored: list[tuple[float, dict[str, Any]]] = []
    for memory, vector in zip(memories, memory_vectors):
        score = _cosine(query_vector, vector)
        if score >= min_score:
            scored.append((score, memory))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [{**memory, "semantic_score": round(score, 4)} for score, memory in scored[:limit]]
