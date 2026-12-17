"""plan/97：弱证据检出与有界查询改写的纯函数（不改报告与声明）。

输入只有查询原文、来源文本与本地嵌入向量；不含年份、指标、实体或题型词表。
"""

from __future__ import annotations

import re
from typing import Any

import json_repair

from .semantic_reuse import (
    SEMANTIC_REUSE_EVIDENCE_CHARS,
    chunk_evidence_text,
    cosine_similarity,
)

# plan/97：弱证据阈值候选 0.45–0.65，已在独立校准例上标定并锁定为 0.65
# （evidence_141/weak_threshold_pilot.json；正例 0.78–0.93、负例 0.42–0.60）。
WEAK_EVIDENCE_MAX_SIMILARITY = 0.65
WEAK_EVIDENCE_TIMEOUT_S = 20.0

LLM_REWRITE_MAX_GAPS = 3
LLM_REWRITE_MAX_CONCURRENCY = 3
LLM_REWRITE_MAX_QUERIES = 3
LLM_REWRITE_QUERY_MAX_CHARS = 200
LLM_REWRITE_TIMEOUT_S = 10.0
# plan/98：同一任务最多 3 个缺口并行改写，整段模型调用设 10 秒总时限；
# 到时限未返回的缺口放弃并保留原缺口（单缺口仍各自受 10 秒超时约束）。
LLM_REWRITE_TOTAL_TIMEOUT_S = 10.0
LLM_REWRITE_MAX_TOKENS = 65536

LLM_REWRITE_PROMPT = """请把下面这个问题改写成最多 3 条适合网页检索的短查询。
要求：
1. 可以尝试别名或同义词、换一种问法、去掉过窄的限定；
2. 只输出检索用的查询，不要回答问题，不要给出事实或结论；
3. 每条查询非空且不超过 200 个字符；
4. 只输出一个 JSON 字符串数组，不要输出解释或其他文字。"""


def source_chunks(source: Any) -> list[str]:
    """按阶段 24 同一切片方式从来源正文取前若干片（最多 3 片、每片 ≤300 字符）。"""
    raw_text = str(getattr(source, "content", "") or "").strip()
    if not raw_text:
        return []
    return chunk_evidence_text(raw_text[:SEMANTIC_REUSE_EVIDENCE_CHARS])


def max_chunk_similarity(
    query_vector: list[float],
    chunks: list[str],
    vectors: list[list[float]],
) -> tuple[float, str]:
    """查询向量与一组切片向量的最大余弦及对应切片；没有切片返回 (0.0, "")。"""
    best_score = 0.0
    best_chunk = ""
    for chunk, vector in zip(chunks or [], vectors or []):
        score = cosine_similarity(query_vector, vector)
        if score > best_score or not best_chunk:
            best_score = score
            best_chunk = str(chunk)
    return best_score, best_chunk


def parse_rewrite_queries(response: str, gap_query: str) -> list[str] | None:
    """解析改写结果：必须是 JSON 字符串列表，每条非空且 ≤200 字符。

    - 解析失败或任一条不合规返回 None（调用方放弃该缺口）。
    - 去掉空白后与缺口原文相同的查询，最多保留 3 条。
    """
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
