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
    "EVIDENCE_RELEVANCE_MIN_SCORE",
    "EVIDENCE_RELEVANCE_RANK_LIMIT",
    "EVIDENCE_RELEVANCE_TEXT_CHARS",
    "EVIDENCE_RELEVANCE_TIMEOUT_S",
    "EVIDENCE_RELEVANCE_TOP_N",
    "EvidenceRelevanceOutcome",
    "evidence_relevance_drop_enabled",
    "evidence_relevance_enabled",
    "evidence_relevance_rank_limit",
    "evidence_relevance_top_n",
    "rank_context_text",
    "rank_evidence_entries",
]

EVIDENCE_RELEVANCE_RANK_LIMIT = 20
EVIDENCE_RELEVANCE_TOP_N = 10
EVIDENCE_RELEVANCE_TEXT_CHARS = 500
EVIDENCE_RELEVANCE_TIMEOUT_S = 15.0
EVIDENCE_RELEVANCE_MIN_SCORE = -0.5

_BLOCK_SPLIT_RE = re.compile(
    r"(?:^|\n|\s{1,2})(?=来源：[^\n]*\n标题：[^\n]*\n内容：)"
)


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("on", "true", "1", "yes", "enabled")


def evidence_relevance_enabled(cfg: Any = None) -> bool:
    env_value = os.getenv("EVIDENCE_RELEVANCE")
    if env_value is not None and env_value.strip():
        return env_value.strip().lower() not in ("off", "false", "0", "no", "disabled")
    value = getattr(cfg, "evidence_relevance", "on") if cfg is not None else "on"
    return str(value or "on").strip().lower() not in ("off", "false", "0", "no", "disabled")


def evidence_relevance_drop_enabled(cfg: Any = None) -> bool:
    env_value = os.getenv("EVIDENCE_RELEVANCE_DROP")
    if env_value is not None and env_value.strip():
        return _truthy(env_value)
    value = getattr(cfg, "evidence_relevance_drop", False) if cfg is not None else False
    return _truthy(value)


def _int_setting(env_name: str, default: int, cfg: Any, attr: str) -> int:
    env_value = os.getenv(env_name)
    if env_value is not None and env_value.strip():
        try:
            return max(0, int(env_value.strip()))
        except ValueError:
            return default
    value = getattr(cfg, attr, default) if cfg is not None else default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def evidence_relevance_rank_limit(cfg: Any = None) -> int:
    return _int_setting(
        "EVIDENCE_RELEVANCE_RANK_LIMIT",
        EVIDENCE_RELEVANCE_RANK_LIMIT,
        cfg,
        "evidence_relevance_rank_limit",
    )


def evidence_relevance_top_n(cfg: Any = None) -> int:
    return _int_setting(
        "EVIDENCE_RELEVANCE_TOP_N",
        EVIDENCE_RELEVANCE_TOP_N,
        cfg,
        "evidence_relevance_top_n",
    )


@dataclass
class EvidenceRelevanceOutcome:

    kept: list[tuple[str, str, str]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    source: str = "off"
    seconds: float = 0.0
    error: str = ""
    top_n: int = 0
    protected: list[str] = field(default_factory=list)


def _score_text(title: str, content: str) -> str:
    text = f"{title}\n{content}".strip()
    return text[:EVIDENCE_RELEVANCE_TEXT_CHARS] or "（空）"


def _normalize_facet_groups(groups: Any) -> list[set[str]]:
    out: list[set[str]] = []
    for group in groups or ():
        if isinstance(group, str):
            cleaned = {group} if group else set()
        else:
            cleaned = {str(item) for item in group if item}
        if cleaned:
            out.append(cleaned)
    return out


async def rank_evidence_entries(
    entries: list[tuple[str, str, str]],
    query: str,
    rerank: Any | None,
    *,
    min_score: float = EVIDENCE_RELEVANCE_MIN_SCORE,
    rank_limit: int = EVIDENCE_RELEVANCE_RANK_LIMIT,
    top_n: int = EVIDENCE_RELEVANCE_TOP_N,
    timeout_seconds: float = EVIDENCE_RELEVANCE_TIMEOUT_S,
    drop_below_min_score: bool = False,
    facet_sources: Any = None,
) -> EvidenceRelevanceOutcome:
    started = perf_counter()
    ordered = list(entries)
    if not ordered:
        return EvidenceRelevanceOutcome(kept=[], source="off")

    groups = _normalize_facet_groups(facet_sources)
    protected_sources = set().union(*groups) if groups else set()

    def _fallback(reason: str) -> EvidenceRelevanceOutcome:
        return EvidenceRelevanceOutcome(
            kept=ordered,
            source="fallback",
            seconds=round(perf_counter() - started, 3),
            error=reason,
            top_n=top_n,
            protected=sorted(protected_sources),
        )

    if rerank is None:
        return _fallback("rerank_unavailable")
    if not str(query or "").strip():
        return _fallback("empty_query")

    limit = max(0, int(rank_limit))
    scored = ordered[:limit] if limit else list(ordered)
    rest = ordered[len(scored):]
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
    rank_by_index = {index: position + 1 for position, index in enumerate(order)}
    scores_rounded = {index: round(value, 3) for index, value in score_map.items()}

    if drop_below_min_score:
        top_index = order[0]
        kept: list[tuple[str, str, str]] = []
        dropped: list[dict[str, Any]] = []
        for index in order:
            source, title, _content = scored[index]
            score = scores_rounded[index]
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
            scores=scores_rounded,
            source="rerank",
            seconds=round(perf_counter() - started, 3),
            top_n=top_n,
            protected=sorted(protected_sources),
        )

    if top_n <= 0:
        kept = [scored[index] for index in order]
        kept.extend(rest)
        return EvidenceRelevanceOutcome(
            kept=kept,
            dropped=[],
            scores=scores_rounded,
            source="rerank",
            seconds=round(perf_counter() - started, 3),
            top_n=0,
            protected=sorted(protected_sources),
        )

    chosen: list[int] = list(order[:top_n])
    chosen_set = set(chosen)
    by_source: dict[str, list[int]] = {}
    for index, (source, _title, _content) in enumerate(ordered):
        by_source.setdefault(source, []).append(index)
    source_facet_count: dict[str, int] = {}
    for group in groups:
        for source in group:
            source_facet_count[source] = source_facet_count.get(source, 0) + 1

    def score_of(index: int) -> float:
        return score_map[index] if index < len(scored) else float("-inf")

    def is_sole_cover(index: int, skip: int) -> bool:
        source = ordered[index][0]
        other_sources = {
            ordered[i][0] for i in chosen_set if i != skip and i != index
        }
        for group in groups:
            if source in group and not (group & other_sources):
                return True
        return False

    for group in groups:
        if any(ordered[index][0] in group for index in chosen_set):
            continue
        candidates_idx = [index for src in group for index in by_source.get(src, [])]
        if not candidates_idx:
            continue
        best = min(candidates_idx, key=lambda index: (-score_of(index), index))
        if best in chosen_set:
            continue
        chosen.append(best)
        chosen_set.add(best)
        while len(chosen_set) > top_n:
            evictable = [
                index for index in chosen_set
                if index != best
                and source_facet_count.get(ordered[index][0], 0) <= 1
                and not is_sole_cover(index, best)
            ]
            if not evictable:
                break
            victim = max(
                evictable,
                key=lambda index: (
                    rank_by_index.get(index, 10 ** 9 + index),
                    -score_of(index),
                    index,
                ),
            )
            chosen_set.discard(victim)
            chosen = [index for index in chosen if index != victim]

    chosen_sorted = sorted(
        chosen_set,
        key=lambda index: (
            0 if index < len(scored) else 1,
            rank_by_index.get(index, index) if index < len(scored) else index,
            index,
        ),
    )
    kept = [ordered[index] for index in chosen_sorted]
    dropped: list[dict[str, Any]] = []
    for index in order:
        if index in chosen_set:
            continue
        source, title, _content = scored[index]
        dropped.append(
            {
                "rank": rank_by_index[index],
                "source": source,
                "title": title[:80],
                "score": scores_rounded[index],
                "reason": "below_top_n",
            }
        )
    for index in range(len(scored), len(ordered)):
        if index in chosen_set:
            continue
        source, title, _content = ordered[index]
        dropped.append(
            {
                "rank": None,
                "source": source,
                "title": title[:80],
                "score": None,
                "reason": "below_top_n",
            }
        )

    return EvidenceRelevanceOutcome(
        kept=kept,
        dropped=dropped,
        scores=scores_rounded,
        source="rerank",
        seconds=round(perf_counter() - started, 3),
        top_n=top_n,
        protected=sorted(protected_sources),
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
    rank_limit: int = EVIDENCE_RELEVANCE_RANK_LIMIT,
    top_n: int = EVIDENCE_RELEVANCE_TOP_N,
    timeout_seconds: float = EVIDENCE_RELEVANCE_TIMEOUT_S,
    drop_below_min_score: bool = False,
    facet_sources: Any = None,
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
        rank_limit=rank_limit,
        top_n=top_n,
        timeout_seconds=timeout_seconds,
        drop_below_min_score=drop_below_min_score,
        facet_sources=facet_sources,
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
