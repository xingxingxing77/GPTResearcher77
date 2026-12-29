# -*- coding: utf-8 -*-
"""网页/文档证据相关度排行与最低纳入标准（2026-12-27）。

在最终证据区渲染前，对本轮检索到的网页和文档做一次重排打分：
- 输入：query 与既有上下文文本（"来源：/标题：/内容："块格式，不含背景区）；
- 打分：复用 bge-reranker-v2-m3（/rerank），候选文本取标题+正文前 500 字；
- 排序：原始分从高到低，同分保持原序（头部最相关，对应位置效应把关键材料放前）；
- 最低纳入标准：原始分低于 EVIDENCE_RELEVANCE_MIN_SCORE 的条目不注入报告证据区，
  写进台账（哪条、多少分、为什么）；至少保留 1 条最高分的，避免误清空；
- 失败回退：重排服务超时、异常或响应无效 → 原序、不剔除，保证不误删证据。

最低纳入标准依据（2026-12-27 校准，12 个固定资料袋任务，27 份 evidence 文档、
45 份 distractor 文档，标题+正文前 500 字）：
- evidence 原始分最低 -0.28（中位 4.04）；
- distractor 最低 -0.83（中位 2.11）；
- 门槛 -0.5：evidence 剔除 0/27、distractor 剔除 2/45。
回滚：环境变量 EVIDENCE_RELEVANCE=off。
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from .renderer import parse_context_blocks, split_background_context

logger = logging.getLogger("research")

__all__ = [
    "EVIDENCE_RELEVANCE_CANDIDATE_LIMIT",
    "EVIDENCE_RELEVANCE_MIN_SCORE",
    "EVIDENCE_RELEVANCE_TEXT_CHARS",
    "EVIDENCE_RELEVANCE_TIMEOUT_S",
    "EvidenceRelevanceOutcome",
    "evidence_relevance_enabled",
    "rank_context_text",
    "rank_evidence_entries",
]

# 单次重排只送前 10 条、每条只送前 500 字：实测本机 CPU 重排 3-10 秒，
# 超时 15 秒即放弃并回退原序（只记录耗时，不作能力门槛）。
EVIDENCE_RELEVANCE_CANDIDATE_LIMIT = 10
EVIDENCE_RELEVANCE_TEXT_CHARS = 500
EVIDENCE_RELEVANCE_TIMEOUT_S = 15.0
# 最低纳入标准：低于该原始分视为与本轮检索内容不相关，不注入报告证据区。
EVIDENCE_RELEVANCE_MIN_SCORE = -0.5

# 块与块之间可能是 "\n\n"（format_context_items 标准输出），也可能是
# " "（研究主流程把各子查询上下文 join 成一行时的分隔）。
_BLOCK_SPLIT_RE = re.compile(
    r"(?:^|\n|\s{1,2})(?=来源：[^\n]*\n标题：[^\n]*\n内容：)"
)


def evidence_relevance_enabled(cfg: Any = None) -> bool:
    """证据相关度排行开关：默认开启；环境变量 EVIDENCE_RELEVANCE=off 回滚。"""
    env_value = os.getenv("EVIDENCE_RELEVANCE")
    if env_value is not None and env_value.strip():
        return env_value.strip().lower() not in ("off", "false", "0", "no", "disabled")
    value = getattr(cfg, "evidence_relevance", "on") if cfg is not None else "on"
    return str(value or "on").strip().lower() not in ("off", "false", "0", "no", "disabled")


@dataclass
class EvidenceRelevanceOutcome:
    """一次证据相关度排行结果。"""

    kept: list[tuple[str, str, str]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    source: str = "off"  # rerank / fallback / off
    seconds: float = 0.0
    error: str = ""


def _score_text(title: str, content: str) -> str:
    text = f"{title}\n{content}".strip()
    return text[:EVIDENCE_RELEVANCE_TEXT_CHARS] or "（空）"


async def rank_evidence_entries(
    entries: list[tuple[str, str, str]],
    query: str,
    rerank: Any | None,
    *,
    min_score: float = EVIDENCE_RELEVANCE_MIN_SCORE,
    candidate_limit: int = EVIDENCE_RELEVANCE_CANDIDATE_LIMIT,
    timeout_seconds: float = EVIDENCE_RELEVANCE_TIMEOUT_S,
) -> EvidenceRelevanceOutcome:
    """对证据条目做一次重排、排序与最低纳入标准过滤。

    Args:
        entries: (source, title, content) 列表，按当前上下文顺序。
        query: 本次研究查询（重排的锚点）。
        rerank: 具备 async rerank(query, candidates) 的客户端；None 时回退原序。
        min_score: 最低纳入原始分；低于它且不是最高分条目的会被剔除。
        candidate_limit: 单次送重排的最大条数（只排前 N 条，其余保持原序不再细分）。
        timeout_seconds: 单次重排总时限。

    Returns:
        EvidenceRelevanceOutcome：排序/过滤后的条目、剔除台账、分数与耗时。
    """
    started = perf_counter()
    ordered = list(entries)
    if not ordered:
        return EvidenceRelevanceOutcome(kept=[], source="off")

    def _fallback(reason: str) -> EvidenceRelevanceOutcome:
        return EvidenceRelevanceOutcome(
            kept=ordered,
            source="fallback",
            seconds=round(perf_counter() - started, 3),
            error=reason,
        )

    if rerank is None:
        return _fallback("rerank_unavailable")
    if not str(query or "").strip():
        return _fallback("empty_query")

    scored = ordered[:candidate_limit]
    rest = ordered[candidate_limit:]
    candidates = [
        (str(index), _score_text(title, content))
        for index, (_source, title, content) in enumerate(scored)
    ]
    try:
        outcome = await asyncio.wait_for(
            rerank.rerank(str(query), candidates),
            timeout=timeout_seconds,
        )
        raw_scores = dict(getattr(outcome, "scores", {}) or {})
        if set(raw_scores) != {str(index) for index in range(len(scored))}:
            raise ValueError("重排分数编号不匹配")
        score_map = {index: float(raw_scores[str(index)]) for index in range(len(scored))}
    except Exception as exc:  # noqa: BLE001 —— 重排失败必须降级不误删
        logger.warning("证据相关度排行失败，已回退原序不剔除：%s", exc)
        return _fallback(f"{type(exc).__name__}: {exc}")

    # 稳定排序：分数高到低，同分保持原序（头部最相关）
    order = sorted(range(len(scored)), key=lambda i: (-score_map[i], i))

    # 至少保留最高分的 1 条，避免全部低于门槛时证据区被清空
    top_index = order[0]
    kept: list[tuple[str, str, str]] = []
    dropped: list[dict[str, Any]] = []
    rank_by_index = {index: position + 1 for position, index in enumerate(order)}
    for index in order:
        source, title, _content = scored[index]
        score = round(score_map[index], 3)
        if index != top_index and score < min_score:
            dropped.append(
                {
                    "rank": rank_by_index[index],
                    "source": source,
                    "title": title[:80],
                    "score": score,
                    "reason": "below_min_score",
                }
            )
            continue
        kept.append(scored[index])
    kept.extend(rest)

    return EvidenceRelevanceOutcome(
        kept=kept,
        dropped=dropped,
        scores={index: round(value, 3) for index, value in score_map.items()},
        source="rerank",
        seconds=round(perf_counter() - started, 3),
    )


def _parse_evidence_text(text: str) -> tuple[list[tuple[str, str, str]], bool]:
    """把证据文本切成 (source, title, content) 条目；有残余片段时返回 clean=False。

    先按“来源：/标题：/内容：”起行号做容错切分（研究主流程把多个子查询上下文
    用空格拼成一行时会漏掉空行分隔），容错切分不干净时再回退标准块解析。
    """
    parts = [part.strip("\n") for part in _BLOCK_SPLIT_RE.split(text) if part.strip()]
    entries: list[tuple[str, str, str]] = []
    clean = bool(parts)
    for part in parts:
        parsed = parse_context_blocks(part)
        if parsed is None or len(parsed) != 1:
            clean = False
            break
        entries.append(parsed[0])
    if clean and entries:
        return entries, True
    direct = parse_context_blocks(text)
    if direct is not None:
        return direct, True
    return [], False


def _format_entries(entries: list[tuple[str, str, str]]) -> str:
    return "\n".join(
        f"来源：{source}\n标题：{title}\n内容：{content}\n"
        for source, title, content in entries
    )


async def rank_context_text(
    text: str,
    query: str,
    rerank: Any | None,
    *,
    min_score: float = EVIDENCE_RELEVANCE_MIN_SCORE,
    candidate_limit: int = EVIDENCE_RELEVANCE_CANDIDATE_LIMIT,
    timeout_seconds: float = EVIDENCE_RELEVANCE_TIMEOUT_S,
) -> tuple[str, EvidenceRelevanceOutcome]:
    """对最终上下文文本里的网页/文档证据做一次相关度排行。

    背景区（<background_context>）原样保留在最前面；证据区按重排分从高到低重排，
    低于最低纳入标准且非最高分的条目剔除。文本解析不干净或重排失败时原样返回。
    """
    evidence_raw, background_inner = split_background_context(text)
    entries, clean = _parse_evidence_text(evidence_raw)
    if not entries or not clean:
        return text, EvidenceRelevanceOutcome(
            kept=[], source="fallback", error="unparseable_context"
        )

    outcome = await rank_evidence_entries(
        entries,
        query,
        rerank,
        min_score=min_score,
        candidate_limit=candidate_limit,
        timeout_seconds=timeout_seconds,
    )
    if outcome.source != "rerank":
        return text, outcome

    new_evidence = _format_entries(outcome.kept)
    if background_inner:
        new_text = (
            f"<background_context>\n{background_inner}\n</background_context>\n\n"
            f"{new_evidence}"
        )
    else:
        new_text = new_evidence
    return new_text, outcome
