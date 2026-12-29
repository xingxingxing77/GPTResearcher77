
from __future__ import annotations

import math
import re
from typing import Any, Iterable

from .session_reuse import match_tokens

SEMANTIC_REUSE_MIN_SIMILARITY = 0.70
SEMANTIC_REUSE_MAX_GAPS = 5
SEMANTIC_REUSE_MAX_EVIDENCE = 20
SEMANTIC_REUSE_EVIDENCE_CHARS = 600
SEMANTIC_REUSE_MAX_CHUNKS = 3
SEMANTIC_REUSE_CHUNK_CHARS = 300
SEMANTIC_REUSE_TIMEOUT_S = 20.0

QUESTION_WORDS = (
    "是什么",
    "有哪些",
    "是多少",
    "什么",
    "多少",
    "怎么",
    "如何",
    "哪些",
    "哪个",
    "是否",
    "请问",
    "一下",
    "分别",
    "吗",
    "呢",
)

ABSENCE_MARKERS = (
    "没有",
    "未提供",
    "未披露",
    "未说明",
    "不涉及",
    "不讨论",
    "不说明",
    "不记录",
    "不回答",
    "无法确认",
    "无法核实",
    "暂无",
    "缺乏",
    "未包含",
    "不包括",
)


def clean_question_text(text: str) -> str:
    cleaned = str(text or "")
    for word in QUESTION_WORDS:
        cleaned = cleaned.replace(word, " ")
    return re.sub(r"[^\w\u4e00-\u9fff]+", " ", cleaned).strip()


def chunk_evidence_text(
    text: str,
    max_chunks: int = SEMANTIC_REUSE_MAX_CHUNKS,
    chunk_chars: int = SEMANTIC_REUSE_CHUNK_CHARS,
) -> list[str]:
    raw = re.sub(r"(?m)^\s*#+\s*", "", str(text or ""))
    normalized = re.sub(r"\s+", " ", raw).strip()
    if not normalized:
        return []
    sentences = [
        re.sub(r"\s+", " ", part).strip()
        for part in re.split(r"[。！？!?；;\n]+", normalized)
        if part.strip()
    ]
    if not sentences:
        sentences = [normalized]
    chunks: list[str] = []
    for sentence in sentences[:max_chunks]:
        if len(sentence) > chunk_chars:
            sentence = sentence[: max(0, chunk_chars - 1)].rstrip() + "…"
        chunks.append(sentence)
    return chunks


def _entity_tokens(text: str) -> tuple[set[str], set[str]]:
    lowered = str(text or "").lower()
    ascii_words = set(re.findall(r"[a-z0-9]{2,}", lowered))
    bigrams: set[str] = set()
    for segment in re.findall(r"[\u4e00-\u9fff]+", lowered):
        for index in range(len(segment) - 1):
            bigrams.add(segment[index : index + 2])
    return ascii_words, bigrams


def entity_overlap(query: str, evidence_text: str) -> bool:
    query_clean = clean_question_text(query)
    q_ascii, q_bigrams = _entity_tokens(query_clean)
    if not q_ascii and not q_bigrams:
        return False
    e_ascii, e_bigrams = _entity_tokens(evidence_text)
    return bool((q_ascii & e_ascii) or (q_bigrams & e_bigrams))


def chunk_is_negative(chunk: str, query: str) -> bool:
    if not any(marker in chunk for marker in ABSENCE_MARKERS):
        return False
    return bool(match_tokens(chunk) & match_tokens(query))


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    a = list(left or [])
    b = list(right or [])
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def pick_best_semantic_match(
    query: str,
    query_vector: list[float],
    candidates: list[dict[str, Any]],
    threshold: float = SEMANTIC_REUSE_MIN_SIMILARITY,
) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for candidate in candidates or []:
        evidence_text = str(
            candidate.get("entity_text") or candidate.get("text") or ""
        )
        if not entity_overlap(query, evidence_text):
            continue
        chunks = candidate.get("chunks") or []
        vectors = candidate.get("vectors") or []
        for index, (chunk, vector) in enumerate(zip(chunks, vectors)):
            if chunk_is_negative(str(chunk), query):
                continue
            score = cosine_similarity(query_vector, vector)
            if score < threshold:
                continue
            record = {
                "citation_id": candidate.get("citation_id"),
                "url": str(candidate.get("url") or ""),
                "title": str(candidate.get("title") or ""),
                "similarity": round(score, 4),
                "chunk": str(chunk)[:200],
                "chunk_index": index,
            }
            if best is None:
                best = record
                continue
            best_key = (float(best["similarity"]), -int(best["citation_id"] or 0))
            new_key = (score, -int(candidate.get("citation_id") or 0))
            if new_key > best_key:
                best = record
    return best
