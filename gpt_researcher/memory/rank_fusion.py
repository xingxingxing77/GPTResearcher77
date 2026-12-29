# -*- coding: utf-8 -*-

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["RRF_K", "FusedCandidate", "rrf_fuse"]

RRF_K = 20


@dataclass
class FusedCandidate:
    memory_id: str
    rrf_score: float
    dense_rank: int | None
    keyword_rank: int | None


def rrf_fuse(
    dense_ranked: list[str],
    keyword_ranked: list[str],
    *,
    created_at_ts: dict[str, float] | None = None,
    k: int = RRF_K,
) -> list[FusedCandidate]:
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
