# -*- coding: utf-8 -*-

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
    "evidence_relevance_drop_enabled",
    "evidence_relevance_enabled",
    "rank_context_text",
    "rank_evidence_entries",
]

EVIDENCE_RELEVANCE_CANDIDATE_LIMIT = 10
EVIDENCE_RELEVANCE_TEXT_CHARS = 500
EVIDENCE_RELEVANCE_TIMEOUT_S = 15.0
EVIDENCE_RELEVANCE_MIN_SCORE = -0.5

_BLOCK_SPLIT_RE = re.compile(
    r"(?:^|\n|\s{1,2})(?=来源：[^\n]*\n标题：[^\n]*\n内容：)"
)


def evidence_relevance_enabled(cfg: Any = None) -> bool:
    env_value = os.getenv("EVIDENCE_RELEVANCE")
    if env_value is not None and env_value.strip():
        return env_value.strip().lower() not in ("off", "false", "0", "no", "disabled")
    value = getattr(cfg, "evidence_relevance", "on") if cfg is not None else "on"
    return str(value or "on").strip().lower() not in ("off", "false", "0", "no", "disabled")


def evidence_relevance_drop_enabled(cfg: Any = None) -> bool:
    env_value = os.getenv("EVIDENCE_RELEVANCE_DROP")
    if env_value is not None and env_value.strip():
        return env_value.strip().lower() in ("on", "true", "1", "yes", "enabled")
    value = getattr(cfg, "evidence_relevance_drop", False) if cfg is not None else False
    return str(value).strip().lower() in ("on", "true", "1", "yes", "enabled")


@dataclass
class EvidenceRelevanceOutcome:

    kept: list[tuple[str, str, str]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    source: str = "off"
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
    drop_below_min_score: bool = False,
) -> EvidenceRelevanceOutcome:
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
    except Exception as exc:  # noqa: BLE001
        logger.warning("证据相关度排行失败，已回退原序不剔除：%s", exc)
        return _fallback(f"{type(exc).__name__}: {exc}")

    order = sorted(range(len(scored)), key=lambda i: (-score_map[i], i))

    top_index = order[0]
    kept: list[tuple[str, str, str]] = []
    dropped: list[dict[str, Any]] = []
    rank_by_index = {index: position + 1 for position, index in enumerate(order)}
    for index in order:
        source, title, _content = scored[index]
        score = round(score_map[index], 3)
        if drop_below_min_score and index != top_index and score < min_score:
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
    drop_below_min_score: bool = False,
) -> tuple[str, EvidenceRelevanceOutcome]:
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
        drop_below_min_score=drop_below_min_score,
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
