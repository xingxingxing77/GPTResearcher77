# -*- coding: utf-8 -*-
"""RRF 倒数排名融合（plan/17 §3.2 冻结口径）。

- k=20、两路等权；名次从 1 开始；缺席一路贡献为零；
- 融合分 = Σ 1/(k + 名次)，不使用原始稠密分与 BM25 分相加；
- 并集按编号去重；两路各取 per_path 条；
- 稳定并列规则：稠密名次 → 关键词名次 → 创建时间 → 编号。
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["RRF_K", "FusedCandidate", "rrf_fuse"]

RRF_K = 20


@dataclass
class FusedCandidate:
    memory_id: str
    rrf_score: float
    dense_rank: int | None  # 1-based；缺席为 None
    keyword_rank: int | None


def rrf_fuse(
    dense_ranked: list[str],
    keyword_ranked: list[str],
    *,
    created_at_ts: dict[str, float] | None = None,
    k: int = RRF_K,
) -> list[FusedCandidate]:
    """融合两路排名表；返回按融合分降序、并列按冻结规则的候选列表。"""
    created = created_at_ts or {}
    scores: dict[str, float] = {}
    dense_pos: dict[str, int] = {}
    keyword_pos: dict[str, int] = {}

    for rank, memory_id in enumerate(dense_ranked, start=1):
        dense_pos.setdefault(memory_id, rank)
        scores[memory_id] = scores.get(memory_id, 0.0) + 1.0 / (k + rank)
    for rank, memory_id in enumerate(keyword_ranked, start=1):
        keyword_pos.setdefault(memory_id, rank)
        scores[memory_id] = scores.get(memory_id, 0.0) + 1.0 / (k + rank)

    fused = [
        FusedCandidate(
            memory_id=memory_id,
            rrf_score=scores[memory_id],
            dense_rank=dense_pos.get(memory_id),
            keyword_rank=keyword_pos.get(memory_id),
        )
        for memory_id in scores
    ]
    fused.sort(
        key=lambda item: (
            -item.rrf_score,
            item.dense_rank if item.dense_rank is not None else 10**9,
            item.keyword_rank if item.keyword_rank is not None else 10**9,
            created.get(item.memory_id, 0.0),
            item.memory_id,
        )
    )
    return fused
