
from __future__ import annotations

import re
from typing import Any

import json_repair

from .semantic_reuse import (
    SEMANTIC_REUSE_EVIDENCE_CHARS,
    chunk_evidence_text,
    cosine_similarity,
)

WEAK_EVIDENCE_MAX_SIMILARITY = 0.65
WEAK_EVIDENCE_TIMEOUT_S = 20.0

LLM_REWRITE_MAX_GAPS = 3
LLM_REWRITE_MAX_CONCURRENCY = 3
LLM_REWRITE_MAX_QUERIES = 3
LLM_REWRITE_QUERY_MAX_CHARS = 200
LLM_REWRITE_TIMEOUT_S = 10.0
LLM_REWRITE_TOTAL_TIMEOUT_S = 10.0
LLM_REWRITE_MAX_TOKENS = 65536

LLM_REWRITE_PROMPT = """请把下面这个问题改写成最多 3 条适合网页检索的短查询。
要求：
1. 可以尝试别名或同义词、换一种问法、去掉过窄的限定；
2. 只输出检索用的查询，不要回答问题，不要给出事实或结论；
3. 每条查询非空且不超过 200 个字符；
4. 只输出一个 JSON 字符串数组，不要输出解释或其他文字。"""


def source_chunks(source: Any) -> list[str]:
    raw_text = str(getattr(source, "content", "") or "").strip()
    if not raw_text:
        return []
    return chunk_evidence_text(raw_text[:SEMANTIC_REUSE_EVIDENCE_CHARS])


def max_chunk_similarity(
    query_vector: list[float],
    chunks: list[str],
    vectors: list[list[float]],
) -> tuple[float, str]:
    best_score = 0.0
    best_chunk = ""
    for chunk, vector in zip(chunks or [], vectors or []):
        score = cosine_similarity(query_vector, vector)
        if score > best_score or not best_chunk:
            best_score = score
            best_chunk = str(chunk)
    return best_score, best_chunk


def parse_rewrite_queries(response: str, gap_query: str) -> list[str] | None:
    text = str(response or "").strip()
    if not text:
        return None
    payload: Any = None
    try:
        payload = json_repair.loads(text)
    except Exception:
        payload = None
    if not isinstance(payload, list):
        match = re.search(r"\[[\s\S]*\]", text)
        if match:
            try:
                payload = json_repair.loads(match.group(0))
            except Exception:
                payload = None
    if not isinstance(payload, list):
        return None
    original = str(gap_query or "").strip()
    queries: list[str] = []
    seen: set[str] = {original}
    for item in payload:
        if not isinstance(item, str):
            return None
        query = item.strip()
        if not query or len(query) > LLM_REWRITE_QUERY_MAX_CHARS:
            return None
        if query in seen:
            continue
        seen.add(query)
        queries.append(query)
        if len(queries) >= LLM_REWRITE_MAX_QUERIES:
            break
    return queries
